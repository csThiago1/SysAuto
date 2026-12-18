"""DANFE (NF-e modelo 55) no modelo oficial, com a logo da DS Car no quadro do emitente."""
import logging
from typing import TYPE_CHECKING, Literal

from brazilfiscalreport.danfe import Danfe, DanfeConfig
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage

from apps.fiscal.proprio.danfce import gerar_danfce_pdf
from apps.fiscal.proprio.danfse import logo_dscar_png

if TYPE_CHECKING:
    from apps.fiscal.models import FiscalDocument

logger = logging.getLogger(__name__)


def gerar_danfe_pdf(xml: bytes, *, cancelada: bool = False, logo: bool = True) -> bytes:
    """Gera o PDF do DANFE a partir do XML da NF-e (``nfeProc`` ou ``NFe``).

    Args:
        xml: XML da NF-e.
        cancelada: põe a marca d'água CANCELADA.
        logo: ``False`` omite a logo da DS Car (nota de outro emitente).

    Returns:
        Bytes do PDF (A4).
    """
    config = DanfeConfig(logo=(logo_dscar_png() or None) if logo else None, watermark_cancelled=cancelada)
    return bytes(Danfe(xml, config=config).output())


def regravar_danfe(doc: "FiscalDocument", situacao: Literal["cancelada"]) -> None:
    """Regera o PDF guardado (DANFE ou DANFC-e) com a marca CANCELADA, no mesmo caminho.

    Atualiza ``doc.caminho_pdf`` sem salvar. Nunca levanta: o cancelamento já vale na
    SEFAZ, então falha de leitura ou de armazenamento só vai para o log.
    """
    if not doc.caminho_xml:
        logger.warning("Nota sem XML guardado; PDF %s não regerado", situacao)
        return
    caminho = doc.caminho_pdf or f"{doc.caminho_xml.removesuffix('.xml')}.pdf"
    gerar = gerar_danfce_pdf if doc.document_type == "nfce" else gerar_danfe_pdf
    try:
        with default_storage.open(doc.caminho_xml) as f:
            pdf = gerar(f.read(), cancelada=situacao == "cancelada")
        if default_storage.exists(caminho):
            default_storage.delete(caminho)
            doc.caminho_pdf = ""  # se o save falhar, não aponta para arquivo apagado
        doc.caminho_pdf = default_storage.save(caminho, ContentFile(pdf))
    except Exception as exc:  # noqa: BLE001 - PDF não pode desfazer evento já registrado
        logger.warning("Falha ao regerar o PDF %s: %s", situacao, type(exc).__name__)
