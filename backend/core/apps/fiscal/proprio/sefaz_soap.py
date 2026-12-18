"""Transporte SOAP 1.2 para os serviços nacionais da NF-e e validação XSD."""
import logging
from functools import lru_cache
from pathlib import Path

import requests
from lxml import etree

logger = logging.getLogger(__name__)

_ESQUEMAS = Path(__file__).parent / "esquemas"
XSD_DIST = _ESQUEMAS / "nfe_dist_v1_01" / "distDFeInt_v1.01.xsd"
XSD_ENV_EVENTO = _ESQUEMAS / "nfe_mde_v1_00" / "envConfRecebto_v1.00.xsd"

SOAP12 = "http://www.w3.org/2003/05/soap-envelope"
TIMEOUT = (10, 60)  # (conexão, leitura) em segundos
_PARSER_SEGURO = dict(resolve_entities=False, no_network=True)


class FalhaTransporte(Exception):
    """Falha ao falar com a SEFAZ; a mensagem já está pronta para o usuário."""


@lru_cache(maxsize=None)
def _schema(caminho: Path) -> etree.XMLSchema:
    return etree.XMLSchema(etree.parse(str(caminho), etree.XMLParser(**_PARSER_SEGURO)))


def validar_xsd(xml: bytes, xsd: Path) -> list[str]:
    """Valida o XML no XSD; devolve a lista de erros (vazia = válido)."""
    try:
        doc = etree.fromstring(xml, etree.XMLParser(**_PARSER_SEGURO))
    except etree.XMLSyntaxError:
        return ["XML malformado."]
    esquema = _schema(xsd)
    esquema.validate(doc)
    return [e.message for e in esquema.error_log]


def chamar_soap(
    session: requests.Session,
    url: str,
    acao: str,
    wsdl_ns: str,
    corpo: bytes,
    *,
    envolver_em: str | None,
    verify: str | bool = True,
) -> etree._Element:
    """Envia ``corpo`` num envelope SOAP 1.2 e devolve o ``ret…`` da SEFAZ.

    Args:
        session: Sessão (com mTLS) usada no POST.
        url: Endpoint do serviço.
        acao: Nome da operação (vai no ``action`` do Content-Type).
        wsdl_ns: Namespace do WSDL (sem barra final).
        corpo: XML de dados (``distDFeInt``, ``envEvento``…), em bytes.
        envolver_em: Elemento extra em volta do ``nfeDadosMsg`` (DF-e:
            ``nfeDistDFeInteresse``); ``None`` para RecepcaoEvento4.
        verify: Bundle de CAs (caminho) ou ``True``; nunca ``False``.

    Raises:
        FalhaTransporte: timeout, conexão, HTTP diferente de 200, SOAP Fault ou
            retorno ilegível.
    """
    dados = corpo.decode("utf-8")
    if dados.startswith("<?xml"):
        dados = dados.split("?>", 1)[1]
    msg = f'<nfeDadosMsg xmlns="{wsdl_ns}">{dados}</nfeDadosMsg>'
    if envolver_em:
        msg = f'<{envolver_em} xmlns="{wsdl_ns}">{msg}</{envolver_em}>'
    envelope = (
        f'<?xml version="1.0" encoding="utf-8"?><soap12:Envelope xmlns:soap12="{SOAP12}">'
        f"<soap12:Body>{msg}</soap12:Body></soap12:Envelope>"
    )
    headers = {"Content-Type": f'application/soap+xml; charset=utf-8; action="{wsdl_ns}/{acao}"'}
    try:
        extra = {} if verify is True else {"verify": verify}
        r = session.post(
            url, data=envelope.encode("utf-8"), headers=headers, timeout=TIMEOUT, **extra
        )
    except requests.Timeout:
        raise FalhaTransporte("A SEFAZ não respondeu a tempo; tente de novo.") from None
    except requests.RequestException:
        raise FalhaTransporte("Não foi possível conectar à SEFAZ; tente de novo.") from None
    if r.status_code != 200:
        logger.warning("SEFAZ devolveu HTTP %s em %s", r.status_code, acao)
        raise FalhaTransporte(f"A SEFAZ devolveu HTTP {r.status_code}; tente de novo.")
    try:
        raiz = etree.fromstring(r.content, etree.XMLParser(**_PARSER_SEGURO))
    except etree.XMLSyntaxError:
        raise FalhaTransporte("Resposta ilegível da SEFAZ.") from None
    if raiz.xpath("//*[local-name()='Fault']"):
        raise FalhaTransporte("A SEFAZ recusou a requisição (SOAP Fault).")
    filhos = raiz.xpath(
        "(//*[local-name()='Body']//*[contains(local-name(), 'Result') "
        "or local-name()='nfeResultMsg'])[1]/*[1]"
    )
    if not filhos:
        raise FalhaTransporte("Resposta ilegível da SEFAZ.")
    return filhos[0]
