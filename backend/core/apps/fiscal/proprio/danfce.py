"""DANFC-e (NFC-e modelo 65) no modelo oficial, com a logo da DS Car no topo do cupom."""
from brazilfiscalreport.danfce import Danfce, DanfceConfig

from apps.fiscal.proprio.danfse import logo_dscar_png


def gerar_danfce_pdf(xml: bytes, cancelada: bool = False, *, logo: bool = True) -> bytes:
    """Gera o PDF do DANFC-e (bobina de 80 mm) a partir do ``nfeProc`` da NFC-e.

    O QR Code vem do ``infNFeSupl`` do próprio XML.

    Args:
        xml: XML autorizado (``nfeProc``) da NFC-e.
        cancelada: põe a marca d'água CANCELADA.
        logo: ``False`` omite a logo da DS Car.

    Returns:
        Bytes do PDF.
    """
    config = DanfceConfig(
        logo=(logo_dscar_png() or None) if logo else None, watermark_cancelled=cancelada
    )
    return bytes(Danfce(xml, config=config).output())
