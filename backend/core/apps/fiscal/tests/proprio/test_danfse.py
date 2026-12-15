"""Testes do DANFSe próprio (PDF gerado a partir do XML autorizado da NFS-e)."""
import os

import nfelib
import pytest
from django.core.files.storage import default_storage

from django.template.loader import render_to_string

from apps.fiscal.proprio.danfse import _brl, _contexto_danfse, gerar_danfse_pdf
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


def test_contexto_campos_da_amostra():
    ctx = _contexto_danfse(_xml_amostra())
    assert ctx["prestador"]["nome"] == "EMPRESA PRESTADORA DE TESTE LTDA"
    assert ctx["prestador"]["documento"] == "00.000.000/0000-00"
    assert ctx["tomador"]["nome"] == "EMPRESA TOMADORA DE TESTE LTDA"
    assert ctx["codigo_servico"] == "010101"
    assert ctx["descricao"] == "Desenvolvimento de sistema sob encomenda"
    assert ctx["emissao"] == "10/03/2026 10:00:05"
    assert ctx["ambiente"] == "Homologação"


def test_sem_tomador_nao_herda_endereco_do_prestador():
    xml = _xml_amostra().decode()
    ini = xml.index("<toma>")
    fim = xml.index("</toma>") + len("</toma>")
    ctx = _contexto_danfse((xml[:ini] + xml[fim:]).encode())
    assert not ctx["tomador"]
    html = render_to_string("fiscal/danfse.html", ctx)
    assert "Tomador não identificado" in html
    assert html.count("RUA DE TESTE") == 1  # só o prestador


def test_descricao_com_html_sai_escapada():
    xml = _xml_amostra().decode().replace(
        "Desenvolvimento de sistema sob encomenda", "&lt;b&gt;x&lt;/b&gt;"
    )
    html = render_to_string("fiscal/danfse.html", _contexto_danfse(xml.encode()))
    assert "&lt;b&gt;x&lt;/b&gt;" in html
    assert "<b>x</b>" not in html


def test_brl_casos_de_borda():
    assert _brl("0") == "R$ 0,00"
    assert _brl("-1234.5") == "R$ -1.234,50"
    assert _brl("") == ""
    assert _brl(None) == ""  # type: ignore[arg-type]
    assert _brl("NaN") == ""
    assert _brl("Infinity") == ""
