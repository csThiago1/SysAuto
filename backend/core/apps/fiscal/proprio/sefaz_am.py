"""Endereços, cadeia TLS e chamadas à SEFAZ-AM para NF-e (55) e NFC-e (65)."""
import logging
import os
import tempfile
from pathlib import Path

import certifi
import requests
from lxml import etree

from apps.fiscal.proprio.sefaz_soap import chamar_soap

logger = logging.getLogger(__name__)

_AQUI = Path(__file__).parent
_NFE_XSD = _AQUI / "esquemas" / "nfe_v4_00"
XSD_ENVI_NFE = _NFE_XSD / "enviNFe_v4.00.xsd"
XSD_PROC_NFE = _NFE_XSD / "procNFe_v4.00.xsd"
XSD_CONS_SIT = _NFE_XSD / "consSitNFe_v4.00.xsd"
XSD_INUT = _NFE_XSD / "inutNFe_v4.00.xsd"
XSD_CONS_STATUS = _NFE_XSD / "consStatServ_v4.00.xsd"
XSD_ENV_CANC = _AQUI / "esquemas" / "nfe_canc_v1_00" / "envEventoCancNFe_v1.00.xsd"
XSD_ENV_CCE = _AQUI / "esquemas" / "nfe_cce_v1_00" / "envCCe_v1.00.xsd"
# PEM: AC Raiz Brasileira v10 e ISRG Root YR assinada pela X1 (AN de produção usa
# Let's Encrypt YR2 e não manda a ponte até a X1, que é a raiz que o certifi conhece)
_CADEIA = sorted((_AQUI / "cadeia").glob("*.crt"))

_BASE = "http://www.portalfiscal.inf.br/nfe/wsdl/"
URLS: dict[tuple[str, str], str] = {
    ("55", "homologacao"): "https://homnfe.sefaz.am.gov.br/services2/services",
    ("55", "producao"): "https://nfe.sefaz.am.gov.br/services2/services",
    ("65", "homologacao"): "https://homnfce.sefaz.am.gov.br/nfce-services/services",
    # shortcut: URL presumida; confirmar na primeira emissão real de NFC-e.
    ("65", "producao"): "https://nfce.sefaz.am.gov.br/nfce-services/services",
}
# nome -> (caminho do serviço, namespace WSDL, ação SOAP)
SERVICOS: dict[str, tuple[str, str, str]] = {
    "autorizacao": ("NfeAutorizacao4", _BASE + "NFeAutorizacao4", "nfeAutorizacaoLote"),
    "ret_autorizacao": ("NfeRetAutorizacao4", _BASE + "NFeRetAutorizacao4", "nfeRetAutorizacaoLote"),
    "consulta": ("NfeConsulta4", _BASE + "NFeConsultaProtocolo4", "nfeConsultaNF"),
    "status": ("NfeStatusServico4", _BASE + "NFeStatusServico4", "nfeStatusServicoNF"),
    "evento": ("RecepcaoEvento4", _BASE + "NFeRecepcaoEvento4", "nfeRecepcaoEvento"),
    "inutilizacao": ("NfeInutilizacao4", _BASE + "NFeInutilizacao4", "nfeInutilizacaoNF"),
}


def url(modelo: str, ambiente: str, servico: str) -> str:
    """URL do serviço ``servico`` (chave de ``SERVICOS``) para o modelo e ambiente."""
    return f"{URLS[(modelo, ambiente)]}/{SERVICOS[servico][0]}"


_BUNDLE = Path(tempfile.gettempdir()) / f"paddock-cadeia-v2-{os.getpid()}.pem"


def cadeia_ca() -> str:
    """Caminho de um bundle ``certifi`` + certificados de ``cadeia/``; refeito se o tmp o apagou."""
    if not _BUNDLE.exists():
        from cryptography import x509
        from cryptography.hazmat.primitives import serialization

        pems = [
            x509.load_pem_x509_certificate(c.read_bytes()).public_bytes(
                serialization.Encoding.PEM
            )
            for c in _CADEIA
        ]
        parcial = _BUNDLE.with_suffix(".tmp")
        parcial.write_bytes(Path(certifi.where()).read_bytes() + b"\n" + b"".join(pems))
        parcial.replace(_BUNDLE)  # atômico: outro worker nunca lê bundle pela metade
    return str(_BUNDLE)


def chamar_sefaz_am(
    sessao: requests.Session, modelo: str, ambiente: str, servico: str, xml: bytes
) -> etree._Element:
    """Chama ``servico`` na SEFAZ-AM com verificação TLS pela cadeia ICP-Brasil.

    Raises:
        FalhaTransporte: ver ``chamar_soap``.
    """
    _, ns, acao = SERVICOS[servico]
    return chamar_soap(
        sessao, url(modelo, ambiente, servico), acao, ns, xml,
        envolver_em=None, verify=cadeia_ca(),
    )


def status_servico(config, modelo: str, sessao: requests.Session | None = None) -> tuple[str, str]:  # noqa: ANN001
    """Consulta o status do serviço; devolve ``(cStat, xMotivo)``.

    Args:
        config: ``FiscalConfigModel`` do emissor (ambiente e certificado).
        modelo: ``"55"`` ou ``"65"``.
        sessao: Sessão HTTP pronta (testes); sem ela abre mTLS com o A1 do emissor.
    """
    ambiente = config.environment
    tp_amb = "1" if ambiente == "producao" else "2"
    pedido = (
        f'<consStatServ xmlns="http://www.portalfiscal.inf.br/nfe" versao="4.00">'
        f"<tpAmb>{tp_amb}</tpAmb><cUF>13</cUF><xServ>STATUS</xServ></consStatServ>"
    ).encode()

    def enviar(s: requests.Session) -> tuple[str, str]:
        ret = chamar_sefaz_am(s, modelo, ambiente, "status", pedido)
        ns = {"n": "http://www.portalfiscal.inf.br/nfe"}
        return (ret.findtext("n:cStat", "", ns), ret.findtext("n:xMotivo", "", ns))

    if sessao is not None:
        return enviar(sessao)
    from apps.fiscal.proprio.certificado import certificado_do_emissor
    from apps.fiscal.proprio.mtls import SessaoMtls

    with SessaoMtls(certificado_do_emissor(config)) as mtls:
        return enviar(mtls.session)
