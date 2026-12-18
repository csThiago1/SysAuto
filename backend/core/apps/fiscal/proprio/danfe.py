"""DANFE (NF-e modelo 55) no modelo oficial, com a logo da DS Car no quadro do emitente.

Ainda não ligado à emissão: a NF-e própria é o próximo plano.
"""
from brazilfiscalreport.danfe import Danfe, DanfeConfig

from apps.fiscal.proprio.danfse import logo_dscar_png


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
