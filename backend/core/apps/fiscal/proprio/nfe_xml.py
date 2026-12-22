"""XML da NF-e (55) e NFC-e (65) 4.00 a partir do dicionário flat dos builders.

Monta a ``NFe``, assina o ``infNFe`` (XMLDSig RSA-SHA1, C14N inclusiva) e embrulha no
``enviNFe`` (``indSinc=1``), validado no XSD oficial antes de qualquer envio à SEFAZ-AM.
"""
import copy
import hashlib
import logging
import secrets
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from zoneinfo import ZoneInfo

from django.conf import settings
from lxml import etree

from apps.fiscal.exceptions import FiscalValidationError
from apps.fiscal.proprio.assinatura import NS_NFE, assinar
from apps.fiscal.proprio.certificado import CertificadoCarregado
from apps.fiscal.proprio.nfse_nacional import _mascarar
from apps.fiscal.proprio.sefaz_am import XSD_ENVI_NFE, XSD_PROC_NFE
from apps.fiscal.proprio.sefaz_soap import validar_xsd

logger = logging.getLogger(__name__)

C_UF_AM = "13"
C_MUN_MANAUS = "1302603"
VER_PROC = "paddock-erp"
NOME_HOMOLOGACAO = "NF-E EMITIDA EM AMBIENTE DE HOMOLOGACAO - SEM VALOR FISCAL"
PRODUTO_HOMOLOGACAO = "NOTA FISCAL EMITIDA EM AMBIENTE DE HOMOLOGACAO - SEM VALOR FISCAL"
# Consulta da NFC-e (QR Code e urlChave) do portal da SEFAZ-AM, tabela de URLs por UF do ENCAT.
# a confirmar na homologação real (cStat 395/464 = URL errada)
URL_QRCODE_NFCE = {
    "homologacao": "https://sistemas.sefaz.am.gov.br/nfceweb-hom/consultarNFCe.jsp",
    "producao": "https://sistemas.sefaz.am.gov.br/nfceweb/consultarNFCe.jsp",
}
URL_CHAVE_NFCE = {
    "homologacao": "www.sefaz.am.gov.br/nfce/consulta",
    "producao": "www.sefaz.am.gov.br/nfce/consulta",
}
_MANAUS = ZoneInfo("America/Manaus")
_PRESENCA_SEM_INTERMEDIADOR = {"1", "2", "3", "4", "9"}
_PAG_CARTAO = {"03", "04", "17"}  # cartão e PIX exigem o grupo card (YA04-10, rejeição 391)
_ICMS_TOT = (
    "vBC", "vICMS", "vICMSDeson", "vFCP", "vBCST", "vST", "vFCPST", "vFCPSTRet", "vProd",
    "vFrete", "vSeg", "vDesc", "vII", "vIPI", "vIPIDevol", "vPIS", "vCOFINS", "vOutro",
)

# IBS/CBS (NT 2025.002-RTC) por ano de emissão: (CST, cClassTrib, pIBSUF, pIBSMun, pCBS).
# 2026 é o ano de teste (CBS 0,9%, IBS 0,1%, sem recolhimento). CST 000 / cClassTrib 000001
# (tributação integral) até o contador definir os códigos de venda de peças por regime.
# shortcut: só 2026. Em 2027 mudam as alíquotas e o PIS/COFINS deixa de existir (logo, de ser
# descontado da base); cadastrar 2027 com o contador antes de emitir no ano novo.
_IBSCBS_POR_ANO: dict[int, tuple[str, str, Decimal, Decimal, Decimal]] = {
    2026: ("000", "000001", Decimal("0.10"), Decimal("0.00"), Decimal("0.90")),
}


class NfeXmlInvalido(FiscalValidationError):
    """XML da NF-e/NFC-e recusado antes do envio; a mensagem já está pronta para o usuário."""


@dataclass(frozen=True)
class DadosEmissao:
    """Numeração e contexto de uma emissão (gravados antes do primeiro envio)."""

    modelo: str  # "55" (NF-e) ou "65" (NFC-e)
    serie: str
    numero: int
    chave: str
    cnf: str
    ambiente: str  # "homologacao" ou "producao"
    emissao: datetime
    tp_emis: str = "1"


def gerar_chave(
    cuf: str,
    emissao: datetime,
    cnpj: str,
    modelo: str,
    serie: str,
    numero: int,
    tp_emis: str,
    cnf: str,
) -> str:
    """Chave de acesso de 44 posições com o DV (módulo 11, pesos 2..9; resto 0 ou 1 → 0).

    Raises:
        ValueError: Se as partes não somarem 43 posições.
    """
    aamm = f"{_em_manaus(emissao):%y%m}"
    base = f"{cuf}{aamm}{cnpj}{modelo}{int(serie):03d}{numero:09d}{tp_emis}{cnf}"
    if len(base) != 43:
        raise ValueError("Dados inválidos para a chave de acesso.")
    # ord - 48 vale para dígito e para o CNPJ alfanumérico
    soma = sum((ord(c) - 48) * (2 + i % 8) for i, c in enumerate(reversed(base)))
    resto = soma % 11
    return base + str(0 if resto < 2 else 11 - resto)


def _em_manaus(emissao: datetime) -> datetime:
    """Data de emissão em America/Manaus; AAMM da chave e dhEmi têm de bater (rejeição 502)."""
    if emissao.tzinfo is None:
        raise ValueError("Data de emissão sem fuso horário.")
    return emissao.astimezone(_MANAUS)


def novo_cnf(numero: int) -> str:
    """Código numérico aleatório de 8 dígitos, diferente do ``nNF`` e sem sequência óbvia."""
    proibidos = {str(numero).zfill(8), "12345678", "87654321"}
    while True:
        cnf = f"{secrets.randbelow(10**8):08d}"
        if cnf not in proibidos and len(set(cnf)) > 1:
            return cnf


def qrcode_nfce(
    chave: str, ambiente: str, url_qrcode: str, csc_id: str = "", csc: str = ""
) -> str:
    """URL do QR Code da NFC-e on-line.

    Versão 3 (NT 2025.001, sem CSC) por padrão; versão 2 com hash quando ``csc_id`` e
    ``csc`` vierem (se a UF recusar a v3 com cStat 407).
    """
    tp_amb = "1" if ambiente == "producao" else "2"
    if not (csc_id and csc):
        return f"{url_qrcode}?p={chave}|3|{tp_amb}"
    base = f"{chave}|2|{tp_amb}|{int(csc_id)}"  # idCSC sem zeros à esquerda
    return f"{url_qrcode}?p={base}|{hashlib.sha1((base + csc).encode()).hexdigest().upper()}"


def _el(pai: etree._Element, nome: str, texto: str | None = None, **attrs: str):
    el = etree.SubElement(pai, f"{{{NS_NFE}}}{nome}", **attrs)
    if texto is not None:
        el.text = texto
    return el


def _filhos(pai: etree._Element, pares: list[tuple[str, str | None]]) -> None:
    """Cria os filhos na ordem do leiaute, pulando os opcionais vazios (``None``)."""
    for nome, valor in pares:
        if valor is not None:
            _el(pai, nome, valor)


def _d(valor: Any) -> Decimal:
    return Decimal(str(valor or 0))


def _v(valor: Any) -> str:
    return str(_d(valor).quantize(Decimal("0.01"), ROUND_HALF_UP))


def _var(valor: Any, maximo: int) -> str:
    """Decimal com 2 a ``maximo`` casas (qCom, vUnCom), sem perder precisão do builder."""
    d = _d(valor)
    casas = min(maximo, max(2, -d.normalize().as_tuple().exponent))
    return str(d.quantize(Decimal(1).scaleb(-casas), ROUND_HALF_UP))


def _txt(valor: Any, maximo: int) -> str:
    """Texto do XML: sem controle/quebra (padrão TString do XSD), espaços simples, sem sobra."""
    limpo = "".join(c if c.isprintable() else " " for c in str(valor or ""))
    return " ".join(limpo.split())[:maximo].rstrip()


def _digitos(valor: Any) -> str:
    return "".join(c for c in str(valor or "") if c.isdigit())


def _ide(inf, payload: dict, dados: DadosEmissao, tp_amb: str, nfce: bool) -> None:
    ind_pres = str(payload.get("presenca_comprador") or "1")
    _filhos(_el(inf, "ide"), [
        ("cUF", C_UF_AM),
        ("cNF", dados.cnf),
        ("natOp", _txt(payload.get("natureza_operacao"), 60)),
        ("mod", dados.modelo),
        ("serie", str(int(dados.serie))),
        ("nNF", str(dados.numero)),
        ("dhEmi", _em_manaus(dados.emissao).replace(microsecond=0).isoformat()),
        ("tpNF", str(payload.get("tipo_documento") or "1")),
        ("idDest", str(payload.get("local_destino") or "1")),
        ("cMunFG", C_MUN_MANAUS),
        ("tpImp", "4" if nfce else "1"),
        ("tpEmis", dados.tp_emis),
        ("cDV", dados.chave[-1]),
        ("tpAmb", tp_amb),
        ("finNFe", str(payload.get("finalidade_emissao") or "1")),
        ("indFinal", str(payload.get("consumidor_final") or "1")),
        ("indPres", ind_pres),
        ("indIntermed", "0" if ind_pres in _PRESENCA_SEM_INTERMEDIADOR else None),
        ("procEmi", "0"),
        ("verProc", VER_PROC),
    ])


def _emit(inf, config) -> None:  # noqa: ANN001
    emit = _el(inf, "emit")
    _filhos(emit, [
        ("CNPJ", config.cnpj),
        ("xNome", _txt(config.razao_social, 60)),  # razão social exata do cadastro
        ("xFant", _txt(config.nome_fantasia, 60) or None),
    ])
    _filhos(_el(emit, "enderEmit"), [
        ("xLgr", _txt(config.nfe_logradouro, 60)),
        ("nro", _txt(config.nfe_numero, 60) or "S/N"),
        ("xBairro", _txt(config.nfe_bairro, 60)),
        ("cMun", C_MUN_MANAUS),
        ("xMun", _txt(config.nfe_municipio, 60) or "Manaus"),
        ("UF", "AM"),
        ("CEP", _digitos(config.nfe_cep)),
        ("cPais", "1058"),
        ("xPais", "BRASIL"),
    ])
    _filhos(emit, [
        ("IE", _digitos(config.inscricao_estadual)),
        ("CRT", str(config.regime_tributario)),
    ])


def _dest(inf, payload: dict, hom: bool, nfce: bool) -> None:
    cpf = _digitos(payload.get("cpf_destinatario"))
    cnpj = _digitos(payload.get("cnpj_destinatario"))
    if not (cpf or cnpj):
        if nfce:
            return  # NFC-e sem identificação do consumidor
        raise NfeXmlInvalido("NF-e sem CPF/CNPJ do destinatário.")
    dest = _el(inf, "dest")
    nome = NOME_HOMOLOGACAO if hom else _txt(payload.get("nome_destinatario"), 60)
    _filhos(dest, [("CPF" if cpf else "CNPJ", cpf or cnpj), ("xNome", nome or None)])
    if payload.get("logradouro_destinatario"):
        cmun = _digitos(payload.get("codigo_municipio_destinatario"))
        if not cmun:
            raise NfeXmlInvalido("Endereço do destinatário sem código IBGE do município.")
        _filhos(_el(dest, "enderDest"), [
            ("xLgr", _txt(payload["logradouro_destinatario"], 60)),
            ("nro", _txt(payload.get("numero_destinatario"), 60) or "S/N"),
            ("xCpl", _txt(payload.get("complemento_destinatario"), 60) or None),
            ("xBairro", _txt(payload.get("bairro_destinatario"), 60)),
            ("cMun", cmun),
            ("xMun", _txt(payload.get("municipio_destinatario"), 60)),
            ("UF", _txt(payload.get("uf_destinatario"), 2)),
            ("CEP", _digitos(payload.get("cep_destinatario")) or None),
            ("cPais", "1058"),
            ("xPais", "BRASIL"),
        ])
    ind_ie = str(payload.get("indicador_inscricao_estadual_destinatario") or "9")
    ie = _txt(payload.get("inscricao_estadual_destinatario"), 14)
    if ind_ie == "1" and ie.upper() == "ISENTO":
        ind_ie, ie = "2", ""  # contribuinte isento de IE: indIEDest 2, sem a tag IE
    _filhos(dest, [
        ("indIEDest", ind_ie),
        ("IE", _digitos(ie) or None),
        ("email", _txt(payload.get("email_destinatario"), 60) or None),
    ])


def _ibscbs(imposto, v_bc: Decimal, regra: tuple, tot: defaultdict) -> None:
    """Grupo IBSCBS do item; soma os valores em ``tot`` para o ``IBSCBSTot``."""
    cst, c_class, p_uf, p_mun, p_cbs = regra
    v_uf, v_mun, v_cbs = (_d(_v(v_bc * p / 100)) for p in (p_uf, p_mun, p_cbs))
    grupo = _el(imposto, "IBSCBS")
    _filhos(grupo, [("CST", cst), ("cClassTrib", c_class)])
    g = _el(grupo, "gIBSCBS")
    _el(g, "vBC", _v(v_bc))
    _filhos(_el(g, "gIBSUF"), [("pIBSUF", _v(p_uf)), ("vIBSUF", _v(v_uf))])
    _filhos(_el(g, "gIBSMun"), [("pIBSMun", _v(p_mun)), ("vIBSMun", _v(v_mun))])
    _el(g, "vIBS", _v(v_uf + v_mun))
    _filhos(_el(g, "gCBS"), [("pCBS", _v(p_cbs)), ("vCBS", _v(v_cbs))])
    tot["ibscbs_vBC"] += v_bc
    tot["vIBSUF"] += v_uf
    tot["vIBSMun"] += v_mun
    tot["vCBS"] += v_cbs


def _ibscbs_tot(total, tot: defaultdict) -> None:
    g = _el(total, "IBSCBSTot")
    _el(g, "vBCIBSCBS", _v(tot["ibscbs_vBC"]))
    g_ibs = _el(g, "gIBS")
    for esfera in ("UF", "Mun"):
        _filhos(_el(g_ibs, f"gIBS{esfera}"), [
            ("vDif", "0.00"), ("vDevTrib", "0.00"), (f"vIBS{esfera}", _v(tot[f"vIBS{esfera}"])),
        ])
    _filhos(g_ibs, [
        ("vIBS", _v(tot["vIBSUF"] + tot["vIBSMun"])), ("vCredPres", "0.00"),
        ("vCredPresCondSus", "0.00"),
    ])
    _filhos(_el(g, "gCBS"), [
        ("vDif", "0.00"), ("vDevTrib", "0.00"), ("vCBS", _v(tot["vCBS"])),
        ("vCredPres", "0.00"), ("vCredPresCondSus", "0.00"),
    ])


def _resp_tec(config) -> list[tuple[str, str]]:  # noqa: ANN001
    """Campos do ``infRespTec``; recusa sem contato, e-mail ou telefone configurados."""
    campos = [
        ("CNPJ", _digitos(settings.FISCAL_RESP_TEC_CNPJ or config.cnpj)),
        ("xContato", _txt(settings.FISCAL_RESP_TEC_CONTATO, 60)),
        ("email", _txt(settings.FISCAL_RESP_TEC_EMAIL, 60)),
        ("fone", _digitos(settings.FISCAL_RESP_TEC_FONE)),
    ]
    if not all(v for _, v in campos):
        raise NfeXmlInvalido(
            "Responsável técnico da NF-e não configurado (FISCAL_RESP_TEC_CONTATO, _EMAIL, _FONE)."
        )
    return campos


def _dets(inf, payload: dict, simples: bool, prod_hom: bool, regra_ibscbs: tuple) -> defaultdict:
    """Monta os ``det`` e devolve os totais somados dos itens."""
    tot: defaultdict = defaultdict(Decimal)
    for i, item in enumerate(payload["items"], start=1):
        det = _el(inf, "det", nItem=str(i))
        v_prod, v_desc = _d(item["valor_bruto"]), _d(item.get("valor_desconto"))
        _filhos(_el(det, "prod"), [
            ("cProd", _txt(item.get("codigo_produto") or i, 60)),
            ("cEAN", "SEM GTIN"),
            ("xProd", PRODUTO_HOMOLOGACAO if prod_hom and i == 1
             else _txt(item["descricao"], 120)),
            ("NCM", item["codigo_ncm"]),
            ("CFOP", item["cfop"]),
            ("uCom", _txt(item["unidade_comercial"], 6)),
            ("qCom", _var(item["quantidade_comercial"], 4)),
            ("vUnCom", _var(item["valor_unitario_comercial"], 10)),
            ("vProd", _v(v_prod)),
            ("cEANTrib", "SEM GTIN"),
            ("uTrib", _txt(item["unidade_tributavel"], 6)),
            ("qTrib", _var(item["quantidade_tributavel"], 4)),
            ("vUnTrib", _var(item["valor_unitario_tributavel"], 10)),
            ("vDesc", _v(v_desc) if v_desc else None),
            ("indTot", "1"),
        ])
        tot["vProd"] += v_prod
        tot["vDesc"] += v_desc
        imposto = _el(det, "imposto")
        icms = _el(imposto, "ICMS")
        v_bc_ibscbs = v_prod - v_desc  # 2026: sem ICMS, PIS e COFINS destacados (LC 214)
        if simples:
            _filhos(_el(icms, "ICMSSN102"), [
                ("orig", item["icms_origem"]), ("CSOSN", item["icms_situacao_tributaria"]),
            ])
        else:
            v_bc, v_icms = _d(item["icms_base_calculo"]), _d(item["icms_valor"])
            _filhos(_el(icms, "ICMS00"), [
                ("orig", item["icms_origem"]),
                ("CST", item["icms_situacao_tributaria"]),
                ("modBC", item["icms_modalidade_base_calculo"]),
                ("vBC", _v(v_bc)),
                ("pICMS", _v(item["icms_aliquota"])),
                ("vICMS", _v(v_icms)),
            ])
            tot["vBC"] += v_bc
            tot["vICMS"] += v_icms
            v_bc_ibscbs -= v_icms
        for tributo in ("PIS", "COFINS"):
            k = tributo.lower()
            cst = item[f"{k}_situacao_tributaria"]
            grupo = _el(imposto, tributo)
            if cst in ("01", "02"):
                valor = _d(item[f"{k}_valor"])
                _filhos(_el(grupo, f"{tributo}Aliq"), [
                    ("CST", cst),
                    ("vBC", _v(item[f"{k}_base_calculo"])),
                    (f"p{tributo}", _v(item[f"{k}_aliquota_porcentual"])),
                    (f"v{tributo}", _v(valor)),
                ])
                tot[f"v{tributo}"] += valor
                v_bc_ibscbs -= valor
            else:
                _el(_el(grupo, f"{tributo}NT"), "CST", cst)
        # PIS/COFINS sobre o bruto podem passar do líquido em desconto alto: base nunca negativa
        _ibscbs(imposto, max(v_bc_ibscbs, Decimal(0)), regra_ibscbs, tot)
    return tot


def montar_nfe(payload: dict, dados: DadosEmissao, config) -> bytes:  # noqa: ANN001
    """Monta a ``NFe`` (sem assinatura) a partir do dicionário do ``NFeBuilder``/``NfceBuilder``.

    Args:
        payload: Dicionário flat do builder.
        dados: Modelo, série, número, chave, cNF, ambiente e data de emissão.
        config: ``FiscalConfigModel`` do emissor (razão social, IE, endereço, CRT, CSC).

    Returns:
        XML UTF-8 sem declaração; na NFC-e já traz o ``infNFeSupl`` (QR Code).

    Raises:
        NfeXmlInvalido: Destinatário incompleto, ano sem regra de IBS/CBS ou sem
            responsável técnico configurado.
    """
    nfce = dados.modelo == "65"
    hom = dados.ambiente != "producao"
    ano = _em_manaus(dados.emissao).year
    if ano not in _IBSCBS_POR_ANO:
        raise NfeXmlInvalido(f"Regras de IBS/CBS de {ano} ainda não cadastradas no emissor.")
    resp_tec = _resp_tec(config)
    raiz = etree.Element(f"{{{NS_NFE}}}NFe", nsmap={None: NS_NFE})
    inf = _el(raiz, "infNFe", versao="4.00", Id=f"NFe{dados.chave}")
    _ide(inf, payload, dados, "2" if hom else "1", nfce)
    _emit(inf, config)
    _dest(inf, payload, hom, nfce)
    tot = _dets(
        inf, payload, str(config.regime_tributario) == "1", nfce and hom, _IBSCBS_POR_ANO[ano]
    )
    v_nf = tot["vProd"] - tot["vDesc"]
    total = _el(inf, "total")
    icms_tot = _el(total, "ICMSTot")
    _filhos(icms_tot, [(nome, _v(tot[nome])) for nome in _ICMS_TOT] + [("vNF", _v(v_nf))])
    _ibscbs_tot(total, tot)
    _el(_el(inf, "transp"), "modFrete", str(payload.get("modalidade_frete") or "9"))
    # shortcut: um detPag só, vPag = vNF (os builders geram uma forma); várias -> somar aqui
    t_pag = str(payload["formas_pagamento"][0]["forma_pagamento"])
    det_pag = _el(_el(inf, "pag"), "detPag")
    _filhos(det_pag, [
        ("indPag", "0" if nfce else None),
        ("tPag", t_pag),
        ("xPag", "Outros" if t_pag == "99" else None),
        ("vPag", _v(v_nf)),
    ])
    if t_pag in _PAG_CARTAO:
        _el(_el(det_pag, "card"), "tpIntegra", "2")  # 2 = pagamento não integrado ao sistema
    if payload.get("informacoes_adicionais_contribuinte"):
        inf_cpl = _txt(payload["informacoes_adicionais_contribuinte"], 5000)
        _el(_el(inf, "infAdic"), "infCpl", inf_cpl)
    _filhos(_el(inf, "infRespTec"), resp_tec)
    if nfce:
        supl = _el(raiz, "infNFeSupl")
        # sem CSC no cadastro → QR Code v3; com CSC → v2 (UF que ainda recusa a v3)
        _el(supl, "qrCode", qrcode_nfce(
            dados.chave, dados.ambiente, URL_QRCODE_NFCE[dados.ambiente],
            config.csc_id, config.csc,
        ))
        _el(supl, "urlChave", URL_CHAVE_NFCE[dados.ambiente])
    return etree.tostring(raiz, encoding="UTF-8", xml_declaration=False)


def assinar_nfe(xml: bytes, cert: CertificadoCarregado) -> bytes:
    """Assina o ``infNFe`` (RSA-SHA1, C14N inclusiva); a Signature fica por último na ``NFe``."""
    inf = etree.fromstring(xml).find(f"{{{NS_NFE}}}infNFe")
    if inf is None:
        raise ValueError("XML sem infNFe.")
    return assinar(xml, inf.get("Id"), cert, "sha1", "inclusiva")


def lote_envi(nfe_assinada: bytes, id_lote: str) -> bytes:
    """Embrulha a NFe assinada no ``enviNFe`` síncrono e valida no XSD oficial.

    A NFe entra byte a byte (sem reserializar), para não mexer no que foi assinado.

    Raises:
        NfeXmlInvalido: O XSD recusou o lote (nada deve ser enviado).
    """
    corpo = nfe_assinada.split(b"?>", 1)[1] if nfe_assinada.startswith(b"<?xml") else nfe_assinada
    lote = (
        f'<enviNFe xmlns="{NS_NFE}" versao="4.00">'
        f"<idLote>{id_lote}</idLote><indSinc>1</indSinc>"
    ).encode() + corpo + b"</enviNFe>"
    erros = validar_xsd(lote, XSD_ENVI_NFE)
    if erros:
        logger.error("XSD recusou a NF-e (%d erro(s))", len(erros))
        raise NfeXmlInvalido(f"NF-e inválida: {_mascarar(erros[0])}")
    return lote


def montar_nfe_proc(nfe_assinada: bytes, prot_nfe: "etree._Element | bytes") -> bytes:
    """Monta o ``nfeProc`` (NFe assinada + ``protNFe``) que é o XML autorizado da nota.

    A NFe entra byte a byte (sem reserializar), para não quebrar a assinatura.

    Args:
        nfe_assinada: ``NFe`` assinada.
        prot_nfe: elemento ``protNFe`` (ou seus bytes) devolvido pela SEFAZ.

    Returns:
        XML UTF-8 do ``nfeProc`` versão 4.00, já validado no XSD.

    Raises:
        NfeXmlInvalido: o XSD recusou o resultado (não guardar).
    """
    corpo = nfe_assinada.split(b"?>", 1)[1] if nfe_assinada.startswith(b"<?xml") else nfe_assinada
    if isinstance(prot_nfe, bytes):
        prot_nfe = etree.fromstring(prot_nfe)
    # cópia sem os namespaces herdados do envelope SOAP (soap12 etc.): fiel ao protNFe da SEFAZ
    prot_nfe = copy.deepcopy(prot_nfe)
    etree.cleanup_namespaces(prot_nfe, top_nsmap={None: NS_NFE})
    prot = etree.tostring(prot_nfe, encoding="UTF-8")
    proc = (
        f'<nfeProc versao="4.00" xmlns="{NS_NFE}">'.encode() + corpo.strip() + prot.strip()
        + b"</nfeProc>"
    )
    erros = validar_xsd(proc, XSD_PROC_NFE)
    if erros:
        logger.error("XSD recusou o nfeProc (%d erro(s))", len(erros))
        raise NfeXmlInvalido(f"nfeProc inválido: {_mascarar(erros[0])}")
    return proc
