"""Comando ``manifesto_homologacao``: sincroniza e manifesta em homologação, sem rede."""
from io import StringIO
from types import SimpleNamespace

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.fiscal.models import NotaRecebida
from apps.fiscal.proprio.distribuicao_nfe import ResultadoSincronizacao
from apps.fiscal.proprio.manifestacao import ResultadoManifestacao

CNPJ = "12345678000195"
CHAVE = "1" * 44


def _roda(tenant, **opcoes) -> str:
    out = StringIO()
    call_command(
        "manifesto_homologacao", cnpj=CNPJ, schema=tenant.schema_name, stdout=out, **opcoes
    )
    return out.getvalue()


def _res(servico: str, novos: int, cstat: str) -> ResultadoSincronizacao:
    return ResultadoSincronizacao(CNPJ, servico, novos, cstat, "ok", None, False)


@pytest.fixture
def sessao_falsa(monkeypatch):
    sessao = SimpleNamespace(session=object(), close=lambda: None)
    monkeypatch.setattr("apps.fiscal.proprio.certificado.certificado_do_emissor", lambda c: None)
    monkeypatch.setattr("apps.fiscal.proprio.mtls.SessaoMtls", lambda cert: sessao)
    return sessao


@pytest.mark.django_db
def test_recusa_producao(tenant, fiscal_config):
    fiscal_config.environment = "producao"
    fiscal_config.save(update_fields=["environment"])
    with pytest.raises(CommandError, match="^Só roda em homologação.$"):
        _roda(tenant)


@pytest.mark.django_db
def test_imprime_servicos_e_totais(tenant, fiscal_config, monkeypatch):
    NotaRecebida.objects.create(
        tipo="nfe", ambiente="homologacao", empresa_cnpj=CNPJ, chave=CHAVE
    )
    monkeypatch.setattr(
        "apps.fiscal.proprio.manifesto.sincronizar_empresas",
        lambda cnpj=None: [_res("nfe", 2, "138"), _res("nfse", 1, "")],
    )
    saida = _roda(tenant)
    assert "nfe: novos=2 cStat=138" in saida
    assert "nfse: novos=1" in saida
    assert "nfe / sem: 1" in saida


@pytest.mark.django_db
def test_so_nfse_nao_chama_nfe(tenant, fiscal_config, sessao_falsa, monkeypatch):
    def _proibido(*a, **k):
        raise AssertionError("não deveria sincronizar a NF-e")

    monkeypatch.setattr("apps.fiscal.proprio.manifesto.sincronizar_empresas", _proibido)
    monkeypatch.setattr(
        "apps.fiscal.proprio.distribuicao_nfse.sincronizar_nfse",
        lambda config, session=None: _res("nfse", 3, ""),
    )
    assert "nfse: novos=3" in _roda(tenant, so_nfse=True)


@pytest.mark.django_db
def test_ciencia_chave_cria_nota_e_imprime_cstat(
    tenant, fiscal_config, sessao_falsa, monkeypatch
):
    chamadas = []

    def _manifestar(config, notas, evento, *, usuario, justificativa="", session=None):
        chamadas.append((evento, [n.chave for n in notas], usuario))
        return [ResultadoManifestacao(notas[0].chave, evento, False, "236", "Chave invalida", "")]

    monkeypatch.setattr("apps.fiscal.proprio.manifestacao.manifestar", _manifestar)
    saida = _roda(tenant, ciencia_chave=CHAVE)
    nota = NotaRecebida.objects.get(chave=CHAVE)
    assert (nota.tipo, nota.ambiente, nota.empresa_cnpj) == ("nfe", "homologacao", CNPJ)
    assert chamadas == [("ciencia", [CHAVE], None)]
    assert "cStat=236" in saida and "Chave invalida" in saida


@pytest.mark.django_db
def test_ciencia_chave_invalida(tenant, fiscal_config):
    with pytest.raises(CommandError, match="44 dígitos"):
        _roda(tenant, ciencia_chave="123")


@pytest.mark.django_db
def test_ciencia_de_nota_ja_manifestada_vira_command_error(
    tenant, fiscal_config, sessao_falsa
):
    NotaRecebida.objects.create(
        tipo="nfe", ambiente="homologacao", empresa_cnpj=CNPJ, chave=CHAVE,
        situacao="autorizada", manifestacao="ciencia",
    )
    with pytest.raises(CommandError, match="já tem manifestação"):
        _roda(tenant, ciencia_chave=CHAVE)
