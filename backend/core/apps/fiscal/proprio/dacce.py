"""DACC-e (carta de correção) da NF-e própria, com a logo e os dados do emitente."""
from brazilfiscalreport.dacce import DaCCe
from lxml import etree

from apps.fiscal.proprio.assinatura import NS_NFE
from apps.fiscal.proprio.danfse import logo_dscar_png


def _emitente(xml_nfe: bytes) -> dict[str, str]:
    """Nome e endereço do emitente, lidos do XML da NF-e (o evento só traz o CNPJ)."""
    emit = etree.fromstring(xml_nfe).find(f".//{{{NS_NFE}}}emit")
    if emit is None:
        return {}

    def t(caminho: str) -> str:
        return emit.findtext(caminho, namespaces={"n": NS_NFE}) or ""

    return {
        "nome": t("n:xNome"), "ie": t("n:IE"),
        "end": f"{t('n:enderEmit/n:xLgr')}, {t('n:enderEmit/n:nro')}",
        "bairro": t("n:enderEmit/n:xBairro"), "cep": t("n:enderEmit/n:CEP"),
        "cidade": t("n:enderEmit/n:xMun"), "uf": t("n:enderEmit/n:UF"),
        "fone": t("n:enderEmit/n:fone"),
    }


def gerar_dacce_pdf(xml_nfe: bytes, xml_evento: bytes, *, logo: bool = True) -> bytes:
    """Gera o PDF da carta de correção.

    Args:
        xml_nfe: XML da NF-e corrigida (de onde saem nome e endereço do emitente).
        xml_evento: ``procEventoNFe`` do evento 110110 (com o ``retEvento``).
        logo: ``False`` omite a logo da DS Car.

    Returns:
        Bytes do PDF (A4).
    """
    imagem = (logo_dscar_png() or None) if logo else None
    return bytes(DaCCe(xml_evento, emitente=_emitente(xml_nfe), image=imagem).output())
