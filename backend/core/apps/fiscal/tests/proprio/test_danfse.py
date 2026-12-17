"""Testes do DANFSe/DANFE no modelo oficial (brazilfiscalreport) com a logo da DS Car."""
import re
import zlib
from io import BytesIO
from pathlib import Path

import pytest
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from lxml import etree
from PIL import Image

from apps.fiscal.models import FiscalDocument
from apps.fiscal.proprio.danfe import gerar_danfe_pdf
from apps.fiscal.proprio.danfse import gerar_danfse_pdf, logo_dscar_png, regravar_danfse
from apps.fiscal.proprio.nfse_nacional import NfseNacionalEmissor, RespostaEmissor
from apps.fiscal.services.fiscal_service import FiscalService
from apps.fiscal.tests.proprio.test_nfse_nacional import (
    FakeResp,
    FakeSession,
    _b64gz,
    _StorageQuebrado,
    storage_memoria,  # noqa: F401
)

FIXTURES = Path(__file__).parent / "fixtures"
# NFS-e no formato do NFSe_v1.02.xsd (chave com o trecho alfanumérico da 1.02), tpAmb=2.
AMOSTRA = FIXTURES / "nfse_v1_02_amostra.xml"
AMOSTRA_NFE = FIXTURES / "nfe_proc_amostra.xml"  # amostra do nfelib (v4.00)
CHAVE_AMOSTRA = "420240422000000000000000000000000001260300007K2Q93"
_XSD_NFSE = (
    Path(__file__).resolve().parents[2] / "proprio" / "esquemas" / "v1_02" / "NFSe_v1.02.xsd"
)


def _xml_amostra() -> bytes:
    return AMOSTRA.read_bytes()


def _texto(pdf: bytes) -> str:
    """Conteúdo descompactado das streams do PDF (fontes core em cp1252)."""
    partes = []
    for stream in re.findall(rb"stream\r?\n(.*?)\r?\nendstream", pdf, re.DOTALL):
        try:
            partes.append(zlib.decompress(stream).decode("cp1252", "replace"))
        except zlib.error:
            partes.append(stream.decode("cp1252", "replace"))
    return "".join(partes)


def _tem_logo_dscar(pdf: bytes) -> bool:
    largura = Image.open(BytesIO(logo_dscar_png())).width
    return f"/Width {largura}".encode() in pdf


def test_amostra_segue_o_xsd_da_nfse_1_02():
    xsd = etree.XMLSchema(etree.parse(str(_XSD_NFSE)))
    assert xsd.validate(etree.fromstring(_xml_amostra())), xsd.error_log


def test_danfse_uma_pagina_com_logo_e_homologacao():
    pdf = gerar_danfse_pdf(_xml_amostra())
    assert pdf.startswith(b"%PDF")
    assert len(re.findall(rb"/Type /Page\b", pdf)) == 1
    assert _tem_logo_dscar(pdf)
    texto = _texto(pdf)
    assert "SEM VALIDADE JURÍDICA" in texto
    assert "CANCELADA" not in texto and "SUBSTITUÍDA" not in texto


@pytest.mark.parametrize(
    ("situacao", "marca"), [("cancelada", "CANCELADA"), ("substituida", "SUBSTITUÍDA")]
)
def test_danfse_marca_dagua_da_situacao(situacao, marca):
    pdf = gerar_danfse_pdf(_xml_amostra(), situacao=situacao)
    assert marca in _texto(pdf)
    assert len(re.findall(rb"/Type /Page\b", pdf)) == 1


def test_danfe_com_logo():
    pdf = gerar_danfe_pdf(AMOSTRA_NFE.read_bytes())
    assert pdf.startswith(b"%PDF")
    assert _tem_logo_dscar(pdf)
    assert "CANCELADA" in _texto(gerar_danfe_pdf(AMOSTRA_NFE.read_bytes(), cancelada=True))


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
    def quebra(_xml: bytes, **_kw: object) -> bytes:
        raise RuntimeError("pdf")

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


# ── PDF da situação: cancelada e substituída ──────────────────────────────────


def _doc_guardado(fiscal_config) -> FiscalDocument:
    base = f"fiscal-proprio/{fiscal_config.cnpj}/nfse/{CHAVE_AMOSTRA}"
    xml = default_storage.save(f"{base}.xml", ContentFile(_xml_amostra()))
    pdf = default_storage.save(f"{base}.pdf", ContentFile(gerar_danfse_pdf(_xml_amostra())))
    return FiscalDocument.objects.create(
        document_type="nfse", status="authorized", ref="ref-pdf", config=fiscal_config,
        key=CHAVE_AMOSTRA, manual_reason="teste", caminho_xml=xml, caminho_pdf=pdf,
    )


class _EmissorCancela:
    def __enter__(self) -> "_EmissorCancela":
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def cancel_nfse(self, ref: str, justificativa: str) -> RespostaEmissor:
        return RespostaEmissor(status_code=200, data={"status": "cancelado"}, duration_ms=1)


@pytest.mark.django_db
def test_cancelamento_regrava_pdf_com_cancelada(
    fiscal_config, storage_memoria, monkeypatch  # noqa: F811
):
    doc = _doc_guardado(fiscal_config)
    caminho = doc.caminho_pdf
    monkeypatch.setattr(
        FiscalService, "_make_nfse_client", classmethod(lambda cls, c: _EmissorCancela())
    )
    FiscalService.cancel(doc, "Cancelamento de teste com justificativa")
    doc.refresh_from_db()
    assert doc.status == "cancelled"
    assert doc.caminho_pdf == caminho  # mesmo caminho, sobrescrito
    with default_storage.open(caminho) as f:
        assert "CANCELADA" in _texto(f.read())


@pytest.mark.django_db
def test_cancelamento_segue_com_storage_fora_do_ar(
    fiscal_config, storage_memoria, monkeypatch  # noqa: F811
):
    doc = _doc_guardado(fiscal_config)
    caminho = doc.caminho_pdf
    monkeypatch.setattr("apps.fiscal.proprio.danfse.default_storage", _StorageQuebrado())
    monkeypatch.setattr(
        FiscalService, "_make_nfse_client", classmethod(lambda cls, c: _EmissorCancela())
    )
    FiscalService.cancel(doc, "Cancelamento de teste com justificativa")
    doc.refresh_from_db()
    assert doc.status == "cancelled"
    assert doc.caminho_pdf == caminho


@pytest.mark.django_db
def test_regrava_pdf_da_substituida(fiscal_config, storage_memoria):  # noqa: F811
    doc = _doc_guardado(fiscal_config)
    regravar_danfse(doc, "substituida")
    with default_storage.open(doc.caminho_pdf) as f:
        assert "SUBSTITUÍDA" in _texto(f.read())
