"""DANFSe próprio no modelo oficial (NT SE/CGNFS-e nº 008), com a logo da DS Car.

O ADN suspendeu a API do DANFSe; o emissor gera o PDF a partir do XML autorizado com a
biblioteca ``brazilfiscalreport`` (LGPL-3.0, usada sem modificação). A NT não prevê espaço
para a logo do emitente: ela entra no cabeçalho, entre a logo da NFS-e e o título, sem
mover nenhum campo. CPF/CNPJ aparecem no PDF (é o documento fiscal), mas nunca vão para log.
"""
import base64
import logging
from functools import lru_cache
from io import BytesIO
from typing import TYPE_CHECKING, Literal

from brazilfiscalreport.danfse import Danfse, DanfseConfig
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from PIL import Image

from apps.documents.pdf_logo import get_logo_black_base64

if TYPE_CHECKING:
    from apps.fiscal.models import FiscalDocument

logger = logging.getLogger(__name__)

Situacao = Literal["autorizada", "cancelada", "substituida"]
ALTURA_LOGO_MM = 8


@lru_cache(maxsize=1)
def logo_dscar_png() -> bytes:
    """Logo preta da DS Car (fundo branco), sem as bordas transparentes; ``b""`` se faltar."""
    uri = get_logo_black_base64()
    if not uri:
        return b""
    img = Image.open(BytesIO(base64.b64decode(uri.split(",", 1)[1])))
    buf = BytesIO()
    img.crop(img.getbbox()).save(buf, format="PNG")
    return buf.getvalue()


class _DanfseDsCar(Danfse):
    """DANFSe da biblioteca com a logo da DS Car no espaço livre do cabeçalho."""

    def _draw_header(self) -> None:
        super()._draw_header()
        logo = logo_dscar_png()
        if logo:
            # Coluna 2 do cabeçalho: depois da logo da NFS-e, antes do título centralizado.
            self.image(BytesIO(logo), x=self._col(1), y=self.t_margin + 2.8, h=ALTURA_LOGO_MM)


def gerar_danfse_pdf(
    xml: bytes, *, situacao: Situacao = "autorizada", logo: bool = True
) -> bytes:
    """Gera o PDF do DANFSe a partir do XML autorizado da NFS-e.

    Homologação ("NFS-e SEM VALIDADE JURÍDICA") vem do tpAmb do XML.

    Args:
        xml: XML da NFS-e (elemento ``NFSe``) como devolvido pela Sefin.
        situacao: põe a marca d'água CANCELADA ou SUBSTITUÍDA quando for o caso.
        logo: ``False`` usa o modelo da biblioteca, sem a logo da DS Car (nota de terceiro).

    Returns:
        Bytes do PDF (A4, uma página).

    Raises:
        Exception: XML ilegível ou falha do renderizador; quem chama decide o que fazer.
    """
    config = DanfseConfig(
        watermark_cancelled=situacao == "cancelada",
        watermark_replaced=situacao == "substituida",
    )
    modelo = _DanfseDsCar if logo else Danfse
    return bytes(modelo(xml, config=config).output())


def regravar_danfse(doc: "FiscalDocument", situacao: Situacao) -> None:
    """Regera o PDF guardado da NFS-e com a marca d'água da situação, no mesmo caminho.

    Atualiza ``doc.caminho_pdf`` sem salvar. Nunca levanta: o cancelamento ou a
    substituição já valem na Receita, então falha de leitura ou de armazenamento só vai
    para o log.
    """
    if not doc.caminho_xml:
        logger.warning("NFS-e sem XML guardado; DANFSe %s não regerado", situacao)
        return
    caminho = doc.caminho_pdf or f"{doc.caminho_xml.removesuffix('.xml')}.pdf"
    try:
        with default_storage.open(doc.caminho_xml) as f:
            pdf = gerar_danfse_pdf(f.read(), situacao=situacao)
        if default_storage.exists(caminho):
            default_storage.delete(caminho)
            doc.caminho_pdf = ""  # se o save falhar, não aponta para arquivo apagado
        doc.caminho_pdf = default_storage.save(caminho, ContentFile(pdf))
    except Exception as exc:  # noqa: BLE001 - PDF não pode desfazer evento já registrado
        logger.warning("Falha ao regerar o DANFSe %s: %s", situacao, type(exc).__name__)
