"""Comando ``nfse_homologacao``: NFS-e de teste pelo mesmo caminho da produção."""
from io import StringIO

import pytest
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.fiscal.clients.focus_nfe_client import FocusResponse
from apps.fiscal.models import FiscalDocument
from apps.fiscal.proprio.nfse_nacional import NfseNacionalEmissor
from apps.fiscal.tests.proprio.test_provedor import CHAVE, _autorizada, _fixa_2026


@pytest.fixture(autouse=True)
def _data_fixa(monkeypatch):
    _fixa_2026(monkeypatch)
    # Sem rede: lista de retenção vazia (e sem cache entre testes).
    cache.clear()
    monkeypatch.setattr(NfseNacionalEmissor, "consultar_retencoes", lambda s, m, c: set())


@pytest.fixture
def config_propria(fiscal_config, certificado_ativo):
    fiscal_config.provedor_nfse = "proprio"
    fiscal_config.save(update_fields=["provedor_nfse"])
    return fiscal_config


@pytest.fixture
def cancelamentos(monkeypatch) -> list[tuple[str, str]]:
    chamadas: list[tuple[str, str]] = []

    def _cancela(self, ref, justificativa):
        chamadas.append((ref, justificativa))
        return FocusResponse(status_code=200, data={"status": "cancelado"}, duration_ms=1)

    monkeypatch.setattr(NfseNacionalEmissor, "cancel_nfse", _cancela)
    return chamadas


def _roda(tenant, *extra: str) -> str:
    out = StringIO()
    call_command(
        "nfse_homologacao", cnpj="12345678000195", schema=tenant.schema_name,
        stdout=out, **{e: True for e in extra},
    )
    return out.getvalue()


@pytest.mark.django_db
def test_aborta_em_producao(tenant, config_propria):
    config_propria.environment = "producao"
    config_propria.save(update_fields=["environment"])
    with pytest.raises(CommandError, match="^Só roda em homologação.$"):
        _roda(tenant)


@pytest.mark.django_db
def test_aborta_se_focus(tenant, fiscal_config):
    with pytest.raises(CommandError, match="admin"):
        _roda(tenant)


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
    assert doc.provedor == "proprio"
    assert str(doc.total_value) == "1.00"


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
        lambda self, ref, p: FocusResponse(
            status_code=400, data={"erros": [{"codigo": "E1", "mensagem": "dados ruins"}]},
            duration_ms=1,
        ),
    )
    with pytest.raises(CommandError, match="dados ruins"):
        _roda(tenant, "cancelar")
    assert cancelamentos == []


def test_tomador_com_cnpj_mascarado_nao_duplica_pessoa(tenant, config_propria, monkeypatch):
    from apps.persons.models import Person, PersonDocument

    pessoa = Person.objects.create(person_kind="PJ", full_name="Emissor")
    PersonDocument.objects.create(
        person=pessoa, doc_type="CNPJ", value="12.345.678/0001-95", is_primary=True
    )
    monkeypatch.setattr(NfseNacionalEmissor, "emit_nfse", lambda self, ref, p: _autorizada())
    _roda(tenant)
    assert PersonDocument.objects.filter(doc_type="CNPJ").count() == 1
