"""Leitura pura (sem banco) dos documentos recebidos da Receita.

NF-e (Distribuição DF-e do Ambiente Nacional) e NFS-e (ADN) viram dataclasses.
O XML é de terceiros: lxml sem entidades e sem rede (XXE).
"""
import base64
import gzip
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Literal

from lxml import etree

_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
_CHAVE_NFE = re.compile(r"\d{44}")
# TSChaveNFSe 1.02: o trecho de 4 posições antes do DV pode ter letras.
_CHAVE_NFSE = re.compile(r"[0-9]{9}[0-9A-Z]{14}[0-9]{22}[0-9A-Z]{4}[0-9]")
_SITUACAO_RES = {"1": "autorizada", "2": "denegada", "3": "cancelada"}
_TIPO_POR_SCHEMA = (
    ("resNFe", "resNFe"),
    ("procNFe", "procNFe"),
    ("resEvento", "resEvento"),
    ("procEventoNFe", "procEvento"),
)


class DocumentoIlegivel(ValueError):
    """XML malformado ou sem o elemento raiz esperado."""


@dataclass
class ItemCompra:
    """Item de uma NF-e de compra, com o ICMS-ST guardado para a venda."""

    numero_item: int
    codigo: str = ""
    descricao: str = ""
    ncm: str = ""
    cest: str = ""
    cfop: str = ""
    unidade: str = ""
    quantidade: Decimal = Decimal("0")
    valor_unitario: Decimal = Decimal("0")
    valor_total: Decimal = Decimal("0")
    orig: str = ""
    cst_icms: str = ""
    csosn: str = ""
    v_bc_st: Decimal = Decimal("0")
    p_mva_st: Decimal = Decimal("0")
    p_icms_st: Decimal = Decimal("0")
    v_icms_st: Decimal = Decimal("0")
    v_bc_st_ret: Decimal = Decimal("0")
    p_st: Decimal = Decimal("0")
    v_icms_substituto: Decimal = Decimal("0")
    v_icms_st_ret: Decimal = Decimal("0")
    v_bc_fcp_st_ret: Decimal = Decimal("0")
    p_fcp_st_ret: Decimal = Decimal("0")
    v_fcp_st_ret: Decimal = Decimal("0")


@dataclass
class Duplicata:
    """Parcela do grupo de cobrança da NF-e (``cobr/dup``)."""

    numero: str
    vencimento: date | None
    valor: Decimal


@dataclass
class DadosNFe:
    """NF-e recebida: resumo (resNFe) ou completa (procNFe)."""

    chave: str
    completo: bool
    emitente_cnpj: str = ""
    emitente_nome: str = ""
    emitente_ie: str = ""
    destinatario_cnpj: str = ""
    numero: str = ""
    serie: str = ""
    data_emissao: datetime | None = None
    data_autorizacao: datetime | None = None
    valor_total: Decimal = Decimal("0")
    tipo_operacao: str = ""
    situacao: str = ""
    itens: list[ItemCompra] = field(default_factory=list)
    duplicatas: list[Duplicata] = field(default_factory=list)
    sem_pagamento: bool = False  # devolução (finNFe=4) ou tPag=90: bonificação, remessa...


@dataclass
class DadosEvento:
    """Evento de NF-e (resEvento ou procEventoNFe)."""

    chave: str
    tp_evento: str
    n_seq: int
    descricao: str
    dh_evento: datetime | None
    protocolo: str
    cnpj_autor: str


@dataclass
class DadosNFSe:
    """NFS-e recebida do ADN."""

    chave: str
    numero: str
    prestador_cnpj: str
    prestador_nome: str
    tomador_cnpj: str
    data_emissao: datetime | None
    valor_total: Decimal
    valor_liquido: Decimal = Decimal("0")
    # Só usados na nota em que o grupo é prestador
    tomador_nome: str = ""
    autorizada_em: datetime | None = None
    serie_dps: str = ""
    numero_dps: str = ""
    chave_substituida: str = ""
    descricao: str = ""
    valor_iss: Decimal = Decimal("0")
    iss_retido: bool = False


@dataclass
class DadosEventoNFSe:
    """Evento de NFS-e (cancelamento, substituição ou outro)."""

    chave: str
    tipo: Literal["cancelamento", "substituicao", "outro"]
    dh_evento: datetime | None
    codigo: str = ""


def ler_doc_zip(schema: str, conteudo_b64: str) -> tuple[str, bytes]:
    """Descompacta o docZip (GZip+Base64) e classifica pelo atributo schema."""
    try:
        xml = gzip.decompress(base64.b64decode(conteudo_b64))
    except (ValueError, OSError, EOFError) as exc:
        raise DocumentoIlegivel("docZip inválido") from exc
    tipo = next((t for pre, t in _TIPO_POR_SCHEMA if schema.startswith(pre + "_")), "desconhecido")
    return tipo, xml


def _raiz(xml: bytes, *nomes: str) -> etree._Element:
    try:
        raiz = etree.fromstring(xml, _PARSER)
    except (etree.XMLSyntaxError, ValueError) as exc:
        raise DocumentoIlegivel("XML malformado") from exc
    if etree.QName(raiz).localname not in nomes:
        raise DocumentoIlegivel("elemento raiz inesperado")
    return raiz


def _no(node: etree._Element | None, caminho: str) -> etree._Element | None:
    """Primeiro elemento do caminho 'a/b/c' (por nome local, ignora namespace)."""
    for nome in caminho.split("/"):
        if node is None:
            return None
        node = next((c for c in node if isinstance(c.tag, str) and etree.QName(c).localname == nome), None)
    return node


def _t(node: etree._Element | None, caminho: str) -> str:
    n = _no(node, caminho)
    return (n.text or "").strip() if n is not None else ""


def _d(node: etree._Element | None, caminho: str) -> Decimal:
    try:
        return Decimal(_t(node, caminho) or "0")
    except InvalidOperation:
        return Decimal("0")


def _dt(node: etree._Element | None, caminho: str) -> datetime | None:
    v = _t(node, caminho)
    try:
        return datetime.fromisoformat(v) if v else None
    except ValueError:
        return None


def _item(det: etree._Element) -> ItemCompra:
    prod = _no(det, "prod")
    icms = _no(det, "imposto/ICMS")
    g = next((c for c in icms if isinstance(c.tag, str)), None) if icms is not None else None
    return ItemCompra(
        numero_item=int(det.get("nItem", "0")),
        codigo=_t(prod, "cProd"), descricao=_t(prod, "xProd"), ncm=_t(prod, "NCM"),
        cest=_t(prod, "CEST"), cfop=_t(prod, "CFOP"), unidade=_t(prod, "uCom"),
        quantidade=_d(prod, "qCom"), valor_unitario=_d(prod, "vUnCom"),
        valor_total=_d(prod, "vProd"),
        orig=_t(g, "orig"), cst_icms=_t(g, "CST"), csosn=_t(g, "CSOSN"),
        v_bc_st=_d(g, "vBCST"), p_mva_st=_d(g, "pMVAST"), p_icms_st=_d(g, "pICMSST"),
        v_icms_st=_d(g, "vICMSST"), v_bc_st_ret=_d(g, "vBCSTRet"), p_st=_d(g, "pST"),
        v_icms_substituto=_d(g, "vICMSSubstituto"), v_icms_st_ret=_d(g, "vICMSSTRet"),
        v_bc_fcp_st_ret=_d(g, "vBCFCPSTRet"), p_fcp_st_ret=_d(g, "pFCPSTRet"),
        v_fcp_st_ret=_d(g, "vFCPSTRet"),
    )


def _chave_ok(chave: str, padrao: re.Pattern[str]) -> str:
    if not padrao.fullmatch(chave):
        raise DocumentoIlegivel("chave de acesso inválida")
    return chave


def ler_res_nfe(xml: bytes) -> DadosNFe:
    """Lê o resumo resNFe da distribuição."""
    r = _raiz(xml, "resNFe")
    _chave_ok(_t(r, "chNFe"), _CHAVE_NFE)
    return DadosNFe(
        chave=_t(r, "chNFe"), completo=False, emitente_cnpj=_t(r, "CNPJ") or _t(r, "CPF"),
        emitente_nome=_t(r, "xNome"), emitente_ie=_t(r, "IE"), data_emissao=_dt(r, "dhEmi"),
        data_autorizacao=_dt(r, "dhRecbto"), valor_total=_d(r, "vNF"),
        tipo_operacao=_t(r, "tpNF"), situacao=_SITUACAO_RES.get(_t(r, "cSitNFe"), ""),
    )


def _duplicata(dup: etree._Element) -> Duplicata:
    try:
        vencimento = date.fromisoformat(_t(dup, "dVenc")[:10])
    except ValueError:
        vencimento = None
    return Duplicata(numero=_t(dup, "nDup"), vencimento=vencimento, valor=_d(dup, "vDup"))


def ler_proc_nfe(xml: bytes) -> DadosNFe:
    """Lê a NF-e completa (nfeProc/procNFe 4.00)."""
    r = _raiz(xml, "nfeProc")
    inf = _no(r, "NFe/infNFe")
    if inf is None:
        raise DocumentoIlegivel("NFe/infNFe ausente")
    prot = _no(r, "protNFe/infProt")
    dest = _no(inf, "dest")
    cobr = _no(inf, "cobr")
    return DadosNFe(
        chave=_chave_ok(_t(prot, "chNFe") or (inf.get("Id") or "")[3:], _CHAVE_NFE),
        completo=True,
        emitente_cnpj=_t(inf, "emit/CNPJ") or _t(inf, "emit/CPF"),
        emitente_nome=_t(inf, "emit/xNome"), emitente_ie=_t(inf, "emit/IE"),
        destinatario_cnpj=_t(dest, "CNPJ") or _t(dest, "CPF"),
        numero=_t(inf, "ide/nNF"), serie=_t(inf, "ide/serie"),
        data_emissao=_dt(inf, "ide/dhEmi"), data_autorizacao=_dt(prot, "dhRecbto"),
        valor_total=_d(inf, "total/ICMSTot/vNF"), tipo_operacao=_t(inf, "ide/tpNF"),
        situacao="autorizada",
        itens=[_item(d) for d in inf if isinstance(d.tag, str) and etree.QName(d).localname == "det"],
        duplicatas=[
            _duplicata(d) for d in (cobr if cobr is not None else [])
            if isinstance(d.tag, str) and etree.QName(d).localname == "dup"
        ],
        sem_pagamento=_t(inf, "ide/finNFe") == "4" or _t(inf, "pag/detPag/tPag") == "90",
    )


def ler_evento_nfe(xml: bytes) -> DadosEvento:
    """Lê um evento de NF-e (resEvento ou procEventoNFe)."""
    r = _raiz(xml, "resEvento", "procEventoNFe")
    if etree.QName(r).localname == "resEvento":
        inf, desc, prot = r, _t(r, "xEvento"), _t(r, "nProt")
    else:
        inf = _no(r, "evento/infEvento")
        desc, prot = _t(inf, "detEvento/descEvento"), _t(r, "retEvento/infEvento/nProt")
    return DadosEvento(
        chave=_t(inf, "chNFe"), tp_evento=_t(inf, "tpEvento"),
        n_seq=int(_t(inf, "nSeqEvento") or 0), descricao=desc,
        dh_evento=_dt(inf, "dhEvento"), protocolo=prot,
        cnpj_autor=_t(inf, "CNPJ") or _t(inf, "CPF"),
    )


def ler_nfse(xml: bytes) -> DadosNFSe:
    """Lê uma NFS-e 1.02 (prestador em emit, tomador dentro do DPS)."""
    r = _raiz(xml, "NFSe")
    inf = _no(r, "infNFSe")
    if inf is None:
        raise DocumentoIlegivel("infNFSe ausente")
    dps = _no(inf, "DPS/infDPS")
    return DadosNFSe(
        chave=_chave_ok((inf.get("Id") or "")[3:], _CHAVE_NFSE), numero=_t(inf, "nNFSe"),
        prestador_cnpj=_t(inf, "emit/CNPJ"), prestador_nome=_t(inf, "emit/xNome"),
        tomador_cnpj=_t(dps, "toma/CNPJ"), data_emissao=_dt(dps, "dhEmi") or _dt(inf, "dhProc"),
        valor_total=_d(dps, "valores/vServPrest/vServ") or _d(inf, "valores/vLiq"),
        valor_liquido=_d(inf, "valores/vLiq"),
        tomador_nome=_t(dps, "toma/xNome"), autorizada_em=_dt(inf, "dhProc"),
        serie_dps=_t(dps, "serie"), numero_dps=_t(dps, "nDPS"),
        chave_substituida=_t(dps, "subst/chSubstda"),
        descricao=_t(dps, "serv/cServ/xDescServ"),
        valor_iss=_d(inf, "valores/vISSQN"),
        iss_retido=_t(dps, "valores/trib/tribMun/tpRetISSQN") in ("2", "3"),
    )


_TIPO_EVENTO_NFSE: dict[str, Literal["cancelamento", "substituicao"]] = {
    "101101": "cancelamento",
    "105104": "cancelamento",  # deferido por análise fiscal
    "305101": "cancelamento",  # de ofício
    "105102": "substituicao",
}


def ler_evento_nfse(xml: bytes) -> DadosEventoNFSe:
    """Lê um evento de NFS-e: cancelamento (pedido, deferido ou de ofício) ou substituição."""
    r = _raiz(xml, "evento")
    ped = _no(r, "infEvento/pedRegEvento/infPedReg")
    if ped is None:
        raise DocumentoIlegivel("infPedReg ausente")
    nomes = (etree.QName(c).localname for c in ped if isinstance(c.tag, str))
    codigo = next((n[1:] for n in nomes if n[:1] == "e" and n[1:].isdigit()), "")
    return DadosEventoNFSe(
        chave=_t(ped, "chNFSe"), tipo=_TIPO_EVENTO_NFSE.get(codigo, "outro"),
        dh_evento=_dt(ped, "dhEvento"), codigo=codigo,
    )
