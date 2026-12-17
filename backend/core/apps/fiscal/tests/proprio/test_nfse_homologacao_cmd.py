"""Comando ``nfse_homologacao``: NFS-e de teste pelo mesmo caminho da produção."""
from io import StringIO

import pytest
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.fiscal.models import FiscalDocument
from apps.fiscal.proprio.nfse_nacional import NfseNacionalEmissor, RespostaEmissor
from apps.fiscal.tests.proprio.test_provedor import CHAVE, _autorizada, _fixa_2026


@pytest.fixture(autouse=True)
def _data_fixa(monkeypatch):
    _fixa_2026(monkeypatch)
    # Sem rede: lista de retenção vazia (e sem cache entre testes).
    cache.clear()
    monkeypatch.setattr(NfseNacionalEmissor, "consultar_retencoes", lambda s, m, c: [])


TOMADOR = "11222333000181"


def _outro_emissor(fiscal_config, cnpj: str = TOMADOR):
    """Outra empresa ativa do grupo: a Receita recusa prestador igual ao tomador (E0202)."""
    from apps.fiscal.models import FiscalConfigModel

    return FiscalConfigModel.objects.create(
        cnpj=cnpj, razao_social=f"Grupo {cnpj}", inscricao_municipal="654321",
        regime_tributario=1, environment="homologacao", serie_rps="1",
        endereco=fiscal_config.endereco, is_active=True,
    )


@pytest.fixture
def config_propria(fiscal_config, certificado_ativo):
    _outro_emissor(fiscal_config)
    return fiscal_config


def _cnpj_tomador() -> str:
    return FiscalDocument.objects.get().payload_enviado["cnpj_tomador"]


@pytest.fixture
def cancelamentos(monkeypatch) -> list[tuple[str, str]]:
    chamadas: list[tuple[str, str]] = []

    def _cancela(self, ref, justificativa):
        chamadas.append((ref, justificativa))
        return RespostaEmissor(status_code=200, data={"status": "cancelado"}, duration_ms=1)

    monkeypatch.setattr(NfseNacionalEmissor, "cancel_nfse", _cancela)
    return chamadas


def _roda(tenant, *extra: str, **opcoes: str) -> str:
    out = StringIO()
    call_command(
        "nfse_homologacao", cnpj="12345678000195", schema=tenant.schema_name,
        stdout=out, **{e: True for e in extra}, **opcoes,
    )
    return out.getvalue()


@pytest.mark.django_db
def test_aborta_em_producao(tenant, config_propria):
    config_propria.environment = "producao"
    config_propria.save(update_fields=["environment"])
    with pytest.raises(CommandError, match="^Só roda em homologação.$"):
        _roda(tenant)


@pytest.mark.django_db
def test_aborta_sem_outro_emissor_para_tomador(tenant, fiscal_config, certificado_ativo):
    with pytest.raises(CommandError, match="Informe --tomador-cnpj de outro emissor do grupo"):
        _roda(tenant)
    assert FiscalDocument.objects.count() == 0


@pytest.mark.django_db
def test_tomador_cnpj_escolhe_o_emissor(tenant, config_propria, monkeypatch):
    _outro_emissor(config_propria, "60701190000104")
    monkeypatch.setattr(NfseNacionalEmissor, "emit_nfse", lambda self, ref, p: _autorizada())
    _roda(tenant, tomador_cnpj="60701190000104")
    assert _cnpj_tomador() == "60701190000104"


@pytest.mark.django_db
def test_aborta_sem_config(tenant):
    with pytest.raises(CommandError, match="12345678000195"):
        _roda(tenant)


@pytest.mark.django_db
def test_emite_e_imprime_chave_sem_segredos(tenant, config_propria, monkeypatch):
    monkeypatch.setattr(NfseNacionalEmissor, "emit_nfse", lambda self, ref, p: _autorizada())
    saida = _roda(tenant)
    assert CHAVE in saida
    assert "fiscal-proprio/x.xml" in saida
    assert "authorized" in saida
    assert "senha" not in saida.lower()
    assert "PRIVATE KEY" not in saida
    doc = FiscalDocument.objects.get()
    assert str(doc.total_value) == "1.00"
    assert _cnpj_tomador() == TOMADOR  # outro emissor do grupo, nunca o próprio prestador


@pytest.mark.django_db
def test_cancelar_so_se_autorizada(tenant, config_propria, monkeypatch, cancelamentos):
    monkeypatch.setattr(NfseNacionalEmissor, "emit_nfse", lambda self, ref, p: _autorizada())
    saida = _roda(tenant, "cancelar")
    assert len(cancelamentos) == 1
    assert len(cancelamentos[0][1]) >= 15
    assert FiscalDocument.objects.get().status == "cancelled"
    assert "cancelled" in saida


@pytest.mark.django_db
def test_cancelar_nao_cancela_rejeitada(tenant, config_propria, monkeypatch, cancelamentos):
    monkeypatch.setattr(
        NfseNacionalEmissor,
        "emit_nfse",
        lambda self, ref, p: RespostaEmissor(
            status_code=400, data={"erros": [{"codigo": "E1", "mensagem": "dados ruins"}]},
            duration_ms=1,
        ),
    )
    with pytest.raises(CommandError, match="dados ruins"):
        _roda(tenant, "cancelar")
    assert cancelamentos == []


def test_tomador_com_cnpj_mascarado_nao_duplica_pessoa(tenant, config_propria, monkeypatch):
    from apps.persons.models import Person, PersonDocument

    pessoa = Person.objects.create(person_kind="PJ", full_name="Outra empresa")
    PersonDocument.objects.create(
        person=pessoa, doc_type="CNPJ", value="11.222.333/0001-81", is_primary=True
    )
    monkeypatch.setattr(NfseNacionalEmissor, "emit_nfse", lambda self, ref, p: _autorizada())
    _roda(tenant)
    assert PersonDocument.objects.filter(doc_type="CNPJ").count() == 1


@pytest.mark.django_db
def test_tomador_cnpj_com_mascara_escolhe_o_emissor(tenant, config_propria, monkeypatch):
    _outro_emissor(config_propria, "60701190000104")
    monkeypatch.setattr(NfseNacionalEmissor, "emit_nfse", lambda self, ref, p: _autorizada())
    _roda(tenant, tomador_cnpj="60.701.190/0001-04")
    assert _cnpj_tomador() == "60701190000104"


CHAVE_SUBST = "13026032" + "3" * 42


def _emite_original_e_substituta(monkeypatch) -> list[dict]:
    enviados: list[dict] = []

    def _emit(self, ref, payload):
        enviados.append(payload)
        resp = _autorizada()
        if len(enviados) == 2:
            resp.data = {**resp.data, "chave_nfse": CHAVE_SUBST, "numero_nfse": "78"}
        return resp

    monkeypatch.setattr(NfseNacionalEmissor, "emit_nfse", _emit)
    return enviados


@pytest.mark.django_db
def test_substituir_emite_substituta_da_original(tenant, config_propria, monkeypatch):
    enviados = _emite_original_e_substituta(monkeypatch)
    saida = _roda(tenant, "substituir")
    assert len(enviados) == 2
    assert enviados[1]["chave_nfse_substituida"] == CHAVE
    assert enviados[1]["codigo_justificativa_substituicao"] == "99"
    assert enviados[1]["descricao_servico"] == "NFS-E DE TESTE SUBSTITUTA EM HOMOLOGACAO"
    assert enviados[1]["cnpj_tomador"] == enviados[0]["cnpj_tomador"]
    original = FiscalDocument.objects.get(key=CHAVE)
    substituta = FiscalDocument.objects.get(key=CHAVE_SUBST)
    assert original.substituida_por == substituta
    assert substituta.status == "authorized"
    assert CHAVE_SUBST in saida
    assert "Original: status=authorized" in saida


@pytest.mark.django_db
def test_substituir_e_cancelar_cancela_a_substituta(
    tenant, config_propria, monkeypatch, cancelamentos
):
    _emite_original_e_substituta(monkeypatch)
    _roda(tenant, "substituir", "cancelar")
    substituta = FiscalDocument.objects.get(key=CHAVE_SUBST)
    assert [ref for ref, _ in cancelamentos] == [substituta.ref]
    assert FiscalDocument.objects.get(key=CHAVE_SUBST).status == "cancelled"
    assert FiscalDocument.objects.get(key=CHAVE).status == "authorized"
