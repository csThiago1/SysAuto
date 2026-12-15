"""Testes do DANFSe próprio (PDF gerado a partir do XML autorizado da NFS-e)."""
import os

import nfelib
import pytest
from django.core.files.storage import default_storage

from apps.fiscal.proprio import danfse
from apps.fiscal.proprio.danfse import _contexto_danfse, gerar_danfse_pdf
from apps.fiscal.proprio.nfse_nacional import NfseNacionalEmissor
from apps.fiscal.tests.proprio.test_nfse_nacional import (
    FakeResp,
    FakeSession,
    _b64gz,
    storage_memoria,  # noqa: F401
)

AMOSTRA = os.path.join(
    os.path.dirname(nfelib.__file__), "nfse", "samples", "v1_0", "nfse-ibscbs.xml"
)
CHAVE_AMOSTRA = "42024042200000000000000000000000000126031234567892"


def _xml_amostra() -> bytes:
    with open(AMOSTRA, "rb") as f:
        return f.read()


def test_danfse_gera_pdf():
    assert gerar_danfse_pdf(_xml_amostra()).startswith(b"%PDF")


def test_danfse_mostra_chave_e_valor():
    ctx = _contexto_danfse(_xml_amostra())
    assert CHAVE_AMOSTRA in ctx["chave_acesso"].replace(" ", "")
    assert ctx["chave_acesso"].split(" ")[0] == CHAVE_AMOSTRA[:4]
    assert ctx["valor_servico"] == "R$ 1.000,00"
    assert ctx["valor_iss"] == "R$ 20,00"
    assert ctx["aliquota"] == "2,00%"
    assert ctx["valor_liquido"] == "R$ 1.000,00"
    assert ctx["numero"] == "1"
    assert ctx["link_consulta"] == "https://www.nfse.gov.br/consultapublica"


@pytest.mark.django_db
def test_emissor_guarda_pdf_na_autorizacao(
    fiscal_config, certificado_ativo, payload_particular, storage_memoria  # noqa: F811
):
    resp_ok = FakeResp(
        201,
        {
            "idDps": "x",
            "chaveAcesso": CHAVE_AMOSTRA,
            "nfseXmlGZipB64": _b64gz(_xml_amostra().decode()),
        },
    )
    sessao = FakeSession({("POST", "/nfse"): resp_ok})
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.emit_nfse("ref-1", payload_particular)
    caminho = resp.data["caminho_pdf"]
    assert caminho == f"fiscal-proprio/{fiscal_config.cnpj}/nfse/{CHAVE_AMOSTRA}.pdf"
    with default_storage.open(caminho) as f:
        assert f.read().startswith(b"%PDF")


@pytest.mark.django_db
def test_falha_no_pdf_nao_derruba_autorizacao(
    fiscal_config, certificado_ativo, payload_particular, storage_memoria, monkeypatch  # noqa
):
    def quebra(_xml: bytes) -> bytes:
        raise RuntimeError("weasyprint")

    monkeypatch.setattr("apps.fiscal.proprio.nfse_nacional.gerar_danfse_pdf", quebra)
    resp_ok = FakeResp(
        201,
        {"idDps": "x", "chaveAcesso": CHAVE_AMOSTRA,
         "nfseXmlGZipB64": _b64gz(_xml_amostra().decode())},
    )
    sessao = FakeSession({("POST", "/nfse"): resp_ok})
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.emit_nfse("ref-1", payload_particular)
    assert resp.data["status"] == "autorizado"
    assert not resp.data["caminho_pdf"]
    assert danfse  # módulo importável
