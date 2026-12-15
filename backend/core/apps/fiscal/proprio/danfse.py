"""DANFSe próprio: PDF da NFS-e nacional gerado pelo ERP a partir do XML autorizado.

Lê o XML com ``lxml`` (tolerante a variações do leiaute) e renderiza o template
``fiscal/danfse.html`` com WeasyPrint. CPF/CNPJ aparecem no PDF (é o documento fiscal),
mas nunca vão para log.
"""
import logging
import re
from decimal import Decimal, InvalidOperation
from io import BytesIO
from typing import Any

from django.template.loader import render_to_string
from lxml import etree

logger = logging.getLogger(__name__)

LINK_CONSULTA = "https://www.nfse.gov.br/consultapublica"


def _raiz(xml: bytes) -> Any:
    return etree.fromstring(xml, etree.XMLParser(resolve_entities=False, no_network=True))


def _txt(no: Any, caminho: str) -> str:
    """Primeiro texto do XPath (por nome local, sem namespace), sem espaços nas pontas."""
    achados = no.xpath(caminho)
    if not achados:
        return ""
    valor = achados[0]
    return (valor if isinstance(valor, str) else (valor.text or "")).strip()


def _p(nome: str) -> str:
    return f"*[local-name()='{nome}']"


def _brl(valor: str) -> str:
    """Formata '1234.5' como 'R$ 1.234,50'; vazio se não for número."""
    try:
        n = Decimal(valor)
    except (InvalidOperation, ValueError, TypeError):
        return ""
    if not n.is_finite():
        return ""
    inteiro = f"{n:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {inteiro}"


def _percentual(valor: str) -> str:
    try:
        n = Decimal(valor)
    except (InvalidOperation, ValueError):
        return ""
    return f"{n:.2f}".replace(".", ",") + "%"


def _documento(digitos: str) -> str:
    """Máscara de CPF (11) ou CNPJ (14); devolve como veio nos demais casos."""
    d = re.sub(r"\D", "", digitos)
    if len(d) == 11:
        return f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}"
    if len(d) == 14:
        return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"
    return digitos


def _data(iso: str) -> str:
    """'2026-03-10T10:00:05-03:00' -> '10/03/2026 10:00:05'."""
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}:\d{2}:\d{2}))?", iso)
    if not m:
        return iso
    base = f"{m[3]}/{m[2]}/{m[1]}"
    return f"{base} {m[4]}" if m[4] else base


def _endereco(no: Any) -> str:
    partes = [
        _txt(no, f".//{_p('xLgr')}"),
        _txt(no, f".//{_p('nro')}"),
        _txt(no, f".//{_p('xBairro')}"),
        _txt(no, f".//{_p('UF')}"),
    ]
    cep = _txt(no, f".//{_p('CEP')}")
    texto = ", ".join(p for p in partes if p)
    return f"{texto} - CEP {cep}" if cep else texto


def _parte(no: Any) -> dict[str, str]:
    """Dados de prestador/tomador: documento, nome, endereço, IM."""
    doc = _txt(no, f"{_p('CNPJ')}") or _txt(no, f"{_p('CPF')}")
    return {
        "documento": _documento(doc),
        "nome": _txt(no, f"{_p('xNome')}"),
        "im": _txt(no, f"{_p('IM')}"),
        "endereco": _endereco(no),
        "email": _txt(no, f"{_p('email')}"),
        "telefone": _txt(no, f"{_p('fone')}"),
    }


def _contexto_danfse(nfse_xml: bytes) -> dict[str, Any]:
    """Extrai do XML da NFS-e os campos exibidos no DANFSe, já formatados em pt-BR."""
    raiz = _raiz(nfse_xml)
    inf = raiz.xpath(f"//{_p('infNFSe')}")
    inf = inf[0] if inf else raiz
    ident = _txt(inf, "@Id")
    chave = ident[3:] if ident.startswith("NFS") else ident
    dps = f".//{_p('infDPS')}"
    emit = inf.xpath(f"{_p('emit')}")
    quem = emit or inf.xpath(f".//{_p('prest')}")
    prestador = _parte(quem[0] if quem else inf)
    toma = inf.xpath(f".//{_p('toma')}")
    tomador = _parte(toma[0]) if toma else {}
    vals = inf.xpath(f"{_p('valores')}")
    vals = vals[0] if vals else inf
    valor_servico = _txt(inf, f".//{_p('vServPrest')}/{_p('vServ')}")
    return {
        "numero": _txt(inf, f"{_p('nNFSe')}"),
        "chave_acesso": " ".join(chave[i:i + 4] for i in range(0, len(chave), 4)),
        "emissao": _data(_txt(inf, f"{_p('dhProc')}")),
        "competencia": _data(_txt(inf, f"{dps}/{_p('dCompet')}")),
        "ambiente": "Homologação" if _txt(inf, f"{_p('ambGer')}") == "2" else "Produção",
        "local_prestacao": _txt(inf, f"{_p('xLocPrestacao')}"),
        "prestador": prestador,
        "tomador": tomador,
        "codigo_servico": _txt(inf, f".//{_p('cServ')}/{_p('cTribNac')}"),
        "descricao_codigo": _txt(inf, f"{_p('xTribNac')}"),
        "descricao": _txt(inf, f".//{_p('cServ')}/{_p('xDescServ')}"),
        "valor_servico": _brl(valor_servico),
        "aliquota": _percentual(_txt(vals, f"{_p('pAliqAplic')}")),
        "valor_iss": _brl(_txt(vals, f"{_p('vISSQN')}")),
        "valor_liquido": _brl(_txt(vals, f"{_p('vLiq')}")),
        "link_consulta": LINK_CONSULTA,
    }


def gerar_danfse_pdf(nfse_xml: bytes) -> bytes:
    """Gera o PDF do DANFSe a partir do XML autorizado da NFS-e.

    Args:
        nfse_xml: XML da NFS-e (elemento ``NFSe``) como devolvido pela Sefin.

    Returns:
        Bytes do PDF (A4).

    Raises:
        Exception: XML ilegível ou falha do WeasyPrint; quem chama decide o que fazer.
    """
    from weasyprint import HTML

    html = render_to_string("fiscal/danfse.html", _contexto_danfse(nfse_xml))
    buf = BytesIO()
    HTML(string=html, base_url=None).write_pdf(buf)
    return buf.getvalue()
