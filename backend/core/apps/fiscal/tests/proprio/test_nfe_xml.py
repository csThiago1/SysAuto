"""Testes do XML da NF-e (55) e NFC-e (65) 4.00 montado a partir do dicionário dos builders."""
import base64
import hashlib
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from lxml import etree

from apps.fiscal.proprio.certificado import carregar_pfx
from apps.fiscal.proprio.nfe_xml import (
    URL_QRCODE_NFCE,
    DadosEmissao,
    assinar_nfe,
    gerar_chave,
    lote_envi,
    montar_nfe,
    novo_cnf,
    qrcode_nfce,
)
from apps.fiscal.proprio.sefaz_am import XSD_ENVI_NFE
from apps.fiscal.proprio.sefaz_soap import validar_xsd
from apps.fiscal.services.nfce_builder import NfceBuilder, NfceItem
from apps.fiscal.services.nfe_builder import NFeBuilder, NFeItem

NS = {"n": "http://www.portalfiscal.inf.br/nfe", "ds": "http://www.w3.org/2000/09/xmldsig#"}
EMISSAO = datetime(2026, 12, 18, 10, 30, 15, 123456, tzinfo=ZoneInfo("America/Manaus"))
NOME_HOM = "NF-E EMITIDA EM AMBIENTE DE HOMOLOGACAO - SEM VALOR FISCAL"
PROD_HOM = "NOTA FISCAL EMITIDA EM AMBIENTE DE HOMOLOGACAO - SEM VALOR FISCAL"


@pytest.fixture
def config_nfe(fiscal_config):
    """Emissor do Simples com endereço e IE para NF-e."""
    fiscal_config.inscricao_estadual = "042126762"
    fiscal_config.nfe_logradouro = "Av. Djalma Batista"
    fiscal_config.nfe_numero = "1661"
    fiscal_config.nfe_bairro = "Chapada"
    fiscal_config.nfe_municipio = "Manaus"
    fiscal_config.nfe_uf = "AM"
    fiscal_config.nfe_cep = "69050010"
    fiscal_config.save()
    fiscal_config.refresh_from_db()  # defaults do model (ex.: aliquota_pis="0.65") viram Decimal
    return fiscal_config


def _pessoa(
    uf: str = "AM", cidade: str = "Manaus", ibge: str = "1302603",
    doc: tuple[str, str] = ("CPF", "12345678909"), ie: str = "",
):
    from apps.persons.models import Person, PersonAddress, PersonDocument, PersonRole

    kind = "PF" if doc[0] == "CPF" else "PJ"
    pessoa = Person.objects.create(person_kind=kind, full_name="Cliente NF-e Proprio")
    PersonRole.objects.create(person=pessoa, role="CLIENT")
    PersonDocument.objects.create(person=pessoa, doc_type=doc[0], value=doc[1], is_primary=True)
    if ie:
        PersonDocument.objects.create(person=pessoa, doc_type="IE", value=ie)
    PersonAddress.objects.create(
        person=pessoa, street="Rua Teste", number="10", neighborhood="Centro", city=cidade,
        state=uf, zip_code="69050010", municipio_ibge=ibge, is_primary=True,
    )
    return pessoa


def _item(desc: str, qtd: str, preco: str, desconto: str = "0") -> NFeItem:
    return NFeItem(
        codigo_produto=desc[:3].upper(), descricao=desc, ncm="87089990", unidade="UN",
        quantidade=Decimal(qtd), valor_unitario=Decimal(preco), valor_desconto=Decimal(desconto),
    )


def _payload_nfe(config, pessoa, itens: list[NFeItem]) -> dict:
    tax = NFeBuilder.tax_config_from_fiscal_config(config)
    return NFeBuilder.build(itens, config, pessoa, tax, "ref-teste")


def _dados(
    modelo: str, config, numero: int = 1, ambiente: str = "homologacao", emissao=EMISSAO
) -> DadosEmissao:
    serie = config.serie_nfe if modelo == "55" else config.serie_nfce
    cnf = novo_cnf(numero)
    chave = gerar_chave("13", emissao, config.cnpj, modelo, serie, numero, "1", cnf)
    return DadosEmissao(modelo, serie, numero, chave, cnf, ambiente, emissao)


def _assinado(xml: bytes, pfx_teste) -> bytes:
    return assinar_nfe(xml, carregar_pfx(*pfx_teste))


def _lote_valido(xml: bytes, pfx_teste) -> etree._Element:
    lote = lote_envi(_assinado(xml, pfx_teste), "000000000000001")
    assert validar_xsd(lote, XSD_ENVI_NFE) == []
    return etree.fromstring(lote)


def test_chave_e_dv() -> None:
    # Exemplo da NT 2025.001 (RS): soma ponderada 560, resto 10 -> DV 11 - 10 = 1.
    assert gerar_chave(
        "43", datetime(2015, 1, 20, tzinfo=ZoneInfo("America/Sao_Paulo")), "08287693000157",
        "65", "101", 97, "1", "00000125",
    ) == "43150108287693000157651010000000971000001251"
    # Soma 473 = 43 x 11, resto 0 -> DV 0.
    assert gerar_chave(
        "13", EMISSAO, "12345678000195", "55", "2", 1, "1", "00000103"
    ) == "13261212345678000195550020000000011000001030"
    for numero in (1, 12345678):
        cnf = novo_cnf(numero)
        assert len(cnf) == 8 and cnf.isdigit() and cnf != str(numero).zfill(8)


@pytest.mark.django_db
def test_nfe_simples_valida_no_xsd(config_nfe, pfx_teste) -> None:
    payload = _payload_nfe(
        config_nfe, _pessoa(), [_item("Parachoque", "1", "150.00"), _item("Farol", "2", "75.50")]
    )
    dados = _dados("55", config_nfe)
    lote = _lote_valido(montar_nfe(payload, dados, config_nfe), pfx_teste)
    assert lote.findtext("n:indSinc", namespaces=NS) == "1"
    inf = lote.find("n:NFe/n:infNFe", NS)
    assert inf.get("Id") == f"NFe{dados.chave}" and inf.get("versao") == "4.00"
    assert inf.findtext("n:ide/n:mod", namespaces=NS) == "55"
    assert inf.findtext("n:ide/n:tpImp", namespaces=NS) == "1"
    assert inf.findtext("n:ide/n:idDest", namespaces=NS) == "1"
    assert inf.findtext("n:ide/n:cDV", namespaces=NS) == dados.chave[-1]
    assert inf.findtext("n:ide/n:dhEmi", namespaces=NS) == "2026-12-18T10:30:15-04:00"
    assert inf.findtext("n:emit/n:xNome", namespaces=NS) == config_nfe.razao_social
    assert inf.findtext("n:emit/n:IE", namespaces=NS) == "042126762"
    assert inf.findtext("n:emit/n:CRT", namespaces=NS) == "1"
    assert inf.findtext("n:dest/n:CPF", namespaces=NS) == "12345678909"
    assert inf.findtext("n:dest/n:indIEDest", namespaces=NS) == "9"
    dets = inf.findall("n:det", NS)
    assert len(dets) == 2
    for det in dets:
        assert det.findtext("n:prod/n:CFOP", namespaces=NS) == "5102"
        icms = det.find("n:imposto/n:ICMS/n:ICMSSN102", NS)
        assert icms.findtext("n:CSOSN", namespaces=NS) == "102"
        assert det.findtext("n:imposto/n:PIS/n:PISNT/n:CST", namespaces=NS) == "07"
        assert det.findtext("n:imposto/n:COFINS/n:COFINSNT/n:CST", namespaces=NS) == "07"
    tot = inf.find("n:total/n:ICMSTot", NS)
    assert tot.findtext("n:vProd", namespaces=NS) == "301.00"
    assert tot.findtext("n:vICMS", namespaces=NS) == "0.00"
    assert tot.findtext("n:vNF", namespaces=NS) == "301.00"


@pytest.mark.django_db
def test_nfe_normal_totais(config_nfe, pfx_teste) -> None:
    config_nfe.regime_tributario = 3
    config_nfe.save()
    payload = _payload_nfe(
        config_nfe, _pessoa(),
        [_item("Parachoque", "2", "100.00", "10.00"), _item("Farol", "1", "50.00")],
    )
    lote = _lote_valido(montar_nfe(payload, _dados("55", config_nfe), config_nfe), pfx_teste)
    inf = lote.find("n:NFe/n:infNFe", NS)
    assert inf.findtext("n:emit/n:CRT", namespaces=NS) == "3"
    dets = inf.findall("n:det", NS)
    assert dets[0].findtext("n:prod/n:vProd", namespaces=NS) == "200.00"
    assert dets[0].findtext("n:prod/n:vDesc", namespaces=NS) == "10.00"
    assert dets[1].find("n:prod/n:vDesc", NS) is None
    icms0 = dets[0].find("n:imposto/n:ICMS/n:ICMS00", NS)
    assert icms0.findtext("n:CST", namespaces=NS) == "00"
    assert icms0.findtext("n:vBC", namespaces=NS) == "190.00"
    assert icms0.findtext("n:vICMS", namespaces=NS) == "22.80"
    assert dets[0].findtext("n:imposto/n:PIS/n:PISAliq/n:CST", namespaces=NS) == "01"
    assert dets[0].findtext("n:imposto/n:COFINS/n:COFINSAliq/n:CST", namespaces=NS) == "01"
    tot = inf.find("n:total/n:ICMSTot", NS)
    assert tot.findtext("n:vProd", namespaces=NS) == "250.00"
    assert tot.findtext("n:vDesc", namespaces=NS) == "10.00"
    assert tot.findtext("n:vNF", namespaces=NS) == "240.00"
    assert tot.findtext("n:vBC", namespaces=NS) == "240.00"
    assert tot.findtext("n:vICMS", namespaces=NS) == "28.80"  # 22.80 + 6.00
    assert tot.findtext("n:vPIS", namespaces=NS) == "1.63"  # 1.30 + 0.33
    assert tot.findtext("n:vCOFINS", namespaces=NS) == "7.50"  # 6.00 + 1.50
    assert inf.findtext("n:pag/n:detPag/n:vPag", namespaces=NS) == "240.00"


@pytest.mark.django_db
def test_dest_fora_do_estado(config_nfe, pfx_teste) -> None:
    payload = _payload_nfe(
        config_nfe, _pessoa("SP", "São Paulo", "3550308"), [_item("Farol", "1", "50.00")]
    )
    lote = _lote_valido(montar_nfe(payload, _dados("55", config_nfe), config_nfe), pfx_teste)
    inf = lote.find("n:NFe/n:infNFe", NS)
    assert inf.findtext("n:ide/n:idDest", namespaces=NS) == "2"
    assert inf.findtext("n:det/n:prod/n:CFOP", namespaces=NS) == "6102"
    assert inf.findtext("n:dest/n:enderDest/n:UF", namespaces=NS) == "SP"
    assert inf.findtext("n:dest/n:enderDest/n:cMun", namespaces=NS) == "3550308"
    assert inf.findtext("n:dest/n:indIEDest", namespaces=NS) == "9"


@pytest.mark.django_db
def test_homologacao_troca_nome_dest(config_nfe) -> None:
    payload = _payload_nfe(config_nfe, _pessoa(), [_item("Farol", "1", "50.00")])
    hom = etree.fromstring(montar_nfe(payload, _dados("55", config_nfe), config_nfe))
    assert hom.findtext("n:infNFe/n:dest/n:xNome", namespaces=NS) == NOME_HOM
    assert hom.findtext("n:infNFe/n:ide/n:tpAmb", namespaces=NS) == "2"
    prod = etree.fromstring(
        montar_nfe(payload, _dados("55", config_nfe, ambiente="producao"), config_nfe)
    )
    assert prod.findtext("n:infNFe/n:dest/n:xNome", namespaces=NS) == "Cliente NF-e Proprio"
    assert prod.findtext("n:infNFe/n:ide/n:tpAmb", namespaces=NS) == "1"


@pytest.mark.django_db
def test_nfce_sem_dest_com_qrcode_v3(config_nfe, pfx_teste) -> None:
    itens = [
        NfceItem(codigo_produto="CERA", descricao="Cera automotiva", ncm="34052000",
                 unidade="UN", quantidade=Decimal("1"), valor_unitario=Decimal("39.90")),
    ]
    tax = NfceBuilder.tax_config_from_fiscal_config(config_nfe)
    payload = NfceBuilder.build(itens, config_nfe, tax, "ref-nfce", forma_pagamento="17")
    dados = _dados("65", config_nfe)
    assinada = _assinado(montar_nfe(payload, dados, config_nfe), pfx_teste)
    lote = lote_envi(assinada, "000000000000002")
    assert validar_xsd(lote, XSD_ENVI_NFE) == []
    nfe = etree.fromstring(assinada)
    assert [etree.QName(c).localname for c in nfe] == ["infNFe", "infNFeSupl", "Signature"]
    inf = nfe.find("n:infNFe", NS)
    assert inf.find("n:dest", NS) is None
    assert inf.findtext("n:ide/n:mod", namespaces=NS) == "65"
    assert inf.findtext("n:ide/n:tpImp", namespaces=NS) == "4"
    assert inf.findtext("n:det/n:prod/n:xProd", namespaces=NS) == PROD_HOM
    assert inf.findtext("n:pag/n:detPag/n:indPag", namespaces=NS) == "0"
    assert inf.findtext("n:pag/n:detPag/n:tPag", namespaces=NS) == "17"
    assert inf.findtext("n:pag/n:detPag/n:card/n:tpIntegra", namespaces=NS) == "2"  # PIX: 391
    assert inf.findtext("n:pag/n:detPag/n:vPag", namespaces=NS) == "39.90"
    qr = nfe.findtext("n:infNFeSupl/n:qrCode", namespaces=NS)
    assert qr == f"{URL_QRCODE_NFCE['homologacao']}?p={dados.chave}|3|2"
    assert qr.endswith("|3|2")
    assert nfe.findtext("n:infNFeSupl/n:urlChave", namespaces=NS)


def test_qrcode_v2_hash() -> None:
    chave = "13261212345678000195650020000000011000001033"
    url = "https://exemplo.am.gov.br/consulta"
    # SHA-1 de "{chave}|2|2|1" + "0123456789ABCDEF" (idCSC sem zeros à esquerda), maiúsculo.
    assert qrcode_nfce(chave, "homologacao", url, csc_id="000001", csc="0123456789ABCDEF") == (
        f"{url}?p={chave}|2|2|1|7D329B53A377BEB169F738190F6B221A2A4A6BE7"
    )
    assert qrcode_nfce(chave, "producao", url) == f"{url}?p={chave}|3|1"


@pytest.mark.django_db
def test_assinatura_inclusiva_no_infnfe(config_nfe, pfx_teste) -> None:
    payload = _payload_nfe(config_nfe, _pessoa(), [_item("Farol", "1", "50.00")])
    dados = _dados("55", config_nfe)
    cert = carregar_pfx(*pfx_teste)
    nfe = etree.fromstring(assinar_nfe(montar_nfe(payload, dados, config_nfe), cert))
    inf = nfe.find("n:infNFe", NS)
    sig = nfe.find("ds:Signature", NS)
    info = sig.find("ds:SignedInfo", NS)
    inclusiva = "http://www.w3.org/TR/2001/REC-xml-c14n-20010315"
    assert info.find("ds:CanonicalizationMethod", NS).get("Algorithm") == inclusiva
    assert info.find("ds:Reference", NS).get("URI") == f"#NFe{dados.chave}"
    digest = info.findtext("ds:Reference/ds:DigestValue", namespaces=NS)
    def isolado(el: etree._Element) -> bytes:  # o lxml erra o C14N inclusivo dentro da árvore
        return etree.tostring(etree.fromstring(etree.tostring(el, with_tail=False)), method="c14n")

    c14n = isolado(inf)
    assert b'xmlns=""' not in c14n
    assert base64.b64decode(digest) == hashlib.sha1(c14n).digest()
    cert.certificate.public_key().verify(
        base64.b64decode(sig.findtext("ds:SignatureValue", namespaces=NS)),
        isolado(info),
        padding.PKCS1v15(),
        hashes.SHA1(),
    )


@pytest.mark.django_db
def test_chave_e_dhemi_no_horario_de_manaus(config_nfe) -> None:
    # 31/12 21:30 em Manaus = 01/01 01:30 UTC: a chave não pode levar o mês seguinte (502).
    emissao_utc = datetime(2027, 1, 1, 1, 30, tzinfo=ZoneInfo("UTC"))
    dados = _dados("55", config_nfe, emissao=emissao_utc)
    assert dados.chave[2:6] == "2612"
    payload = _payload_nfe(config_nfe, _pessoa(), [_item("Farol", "1", "50.00")])
    nfe = etree.fromstring(montar_nfe(payload, dados, config_nfe))
    assert nfe.findtext("n:infNFe/n:ide/n:dhEmi", namespaces=NS) == "2026-12-31T21:30:00-04:00"
    ingenua = datetime(2026, 12, 31, 21, 30)
    with pytest.raises(ValueError, match="fuso"):
        gerar_chave("13", ingenua, config_nfe.cnpj, "55", "2", 1, "1", "00000103")
    with pytest.raises(ValueError, match="fuso"):
        montar_nfe(payload, DadosEmissao(
            "55", "2", 1, dados.chave, dados.cnf, "homologacao", ingenua
        ), config_nfe)


@pytest.mark.django_db
def test_texto_limpo_no_xml(config_nfe, pfx_teste) -> None:
    descricao = "Peça " * 30  # o corte em 120 cai num espaço
    payload = NFeBuilder.build(
        [_item("Farol", "1", "50.00"), NFeItem(
            codigo_produto="PC", descricao=descricao, ncm="87089990", unidade="UN",
            quantidade=Decimal("1"), valor_unitario=Decimal("10.00"),
        )],
        config_nfe, _pessoa(), NFeBuilder.tax_config_from_fiscal_config(config_nfe),
        "ref-texto", observacoes="linha 1\nlinha 2\t fim\x07",
    )
    lote = _lote_valido(montar_nfe(payload, _dados("55", config_nfe), config_nfe), pfx_teste)
    inf = lote.find("n:NFe/n:infNFe", NS)
    assert inf.findtext("n:infAdic/n:infCpl", namespaces=NS) == "linha 1 linha 2 fim"
    x_prod = inf.findall("n:det", NS)[1].findtext("n:prod/n:xProd", namespaces=NS)
    assert x_prod == descricao[:119] and not x_prod.endswith(" ")


@pytest.mark.django_db
def test_dest_contribuinte_com_ie(config_nfe, pfx_teste) -> None:
    pj = ("CNPJ", "11222333000181")
    payload = _payload_nfe(config_nfe, _pessoa(doc=pj, ie="041234567"), [_item("Farol", "1", "9")])
    inf = _lote_valido(
        montar_nfe(payload, _dados("55", config_nfe), config_nfe), pfx_teste
    ).find("n:NFe/n:infNFe", NS)
    assert inf.findtext("n:dest/n:CNPJ", namespaces=NS) == "11222333000181"
    assert inf.findtext("n:dest/n:indIEDest", namespaces=NS) == "1"
    assert inf.findtext("n:dest/n:IE", namespaces=NS) == "041234567"
    # IE "ISENTO" no cadastro: contribuinte isento (2), sem a tag IE
    payload = _payload_nfe(config_nfe, _pessoa(doc=pj, ie="ISENTO"), [_item("Farol", "1", "9")])
    inf = _lote_valido(
        montar_nfe(payload, _dados("55", config_nfe), config_nfe), pfx_teste
    ).find("n:NFe/n:infNFe", NS)
    assert inf.findtext("n:dest/n:indIEDest", namespaces=NS) == "2"
    assert inf.find("n:dest/n:IE", NS) is None


def _ibscbs(det) -> dict[str, str]:
    g = det.find("n:imposto/n:IBSCBS", NS)
    return {
        "CST": g.findtext("n:CST", namespaces=NS),
        "cClassTrib": g.findtext("n:cClassTrib", namespaces=NS),
        "vBC": g.findtext("n:gIBSCBS/n:vBC", namespaces=NS),
        "pIBSUF": g.findtext("n:gIBSCBS/n:gIBSUF/n:pIBSUF", namespaces=NS),
        "vIBSUF": g.findtext("n:gIBSCBS/n:gIBSUF/n:vIBSUF", namespaces=NS),
        "pIBSMun": g.findtext("n:gIBSCBS/n:gIBSMun/n:pIBSMun", namespaces=NS),
        "vIBSMun": g.findtext("n:gIBSCBS/n:gIBSMun/n:vIBSMun", namespaces=NS),
        "vIBS": g.findtext("n:gIBSCBS/n:vIBS", namespaces=NS),
        "pCBS": g.findtext("n:gIBSCBS/n:gCBS/n:pCBS", namespaces=NS),
        "vCBS": g.findtext("n:gIBSCBS/n:gCBS/n:vCBS", namespaces=NS),
    }


@pytest.mark.django_db
@pytest.mark.parametrize("modelo", ["55", "65"])
def test_ibscbs_2026_simples_por_item_e_total(config_nfe, pfx_teste, modelo) -> None:
    """Rejeição 1115: o grupo vai em todo item, com as alíquotas de teste de 2026."""
    itens = [_item("Parachoque", "1", "150.00"), _item("Farol", "2", "75.50")]
    if modelo == "55":
        payload = _payload_nfe(config_nfe, _pessoa(), itens)
    else:
        nfce_itens = [
            NfceItem(codigo_produto=str(n), descricao=i.descricao, ncm="87089990", unidade="UN",
                     quantidade=Decimal(i.quantidade), valor_unitario=Decimal(i.valor_unitario))
            for n, i in enumerate(itens, start=1)
        ]
        tax = NfceBuilder.tax_config_from_fiscal_config(config_nfe)
        payload = NfceBuilder.build(nfce_itens, config_nfe, tax, "ref-nfce", forma_pagamento="01")
    lote = _lote_valido(montar_nfe(payload, _dados(modelo, config_nfe), config_nfe), pfx_teste)
    inf = lote.find("n:NFe/n:infNFe", NS)
    a, b = (_ibscbs(d) for d in inf.findall("n:det", NS))
    assert a == {
        "CST": "000", "cClassTrib": "000001", "vBC": "150.00",
        "pIBSUF": "0.10", "vIBSUF": "0.15", "pIBSMun": "0.00", "vIBSMun": "0.00",
        "vIBS": "0.15", "pCBS": "0.90", "vCBS": "1.35",
    }
    assert (b["vBC"], b["vIBSUF"], b["vIBS"], b["vCBS"]) == ("151.00", "0.15", "0.15", "1.36")
    tot = inf.find("n:total/n:IBSCBSTot", NS)
    assert tot.findtext("n:vBCIBSCBS", namespaces=NS) == "301.00"
    assert tot.findtext("n:gIBS/n:gIBSUF/n:vIBSUF", namespaces=NS) == "0.30"
    assert tot.findtext("n:gIBS/n:gIBSMun/n:vIBSMun", namespaces=NS) == "0.00"
    assert tot.findtext("n:gIBS/n:vIBS", namespaces=NS) == "0.30"
    assert tot.findtext("n:gCBS/n:vCBS", namespaces=NS) == "2.71"
    # 2026 é ano de teste: o IBS/CBS não soma no valor da nota
    assert inf.findtext("n:total/n:ICMSTot/n:vNF", namespaces=NS) == "301.00"


@pytest.mark.django_db
def test_ibscbs_2026_regime_normal_tira_icms_pis_cofins_da_base(config_nfe, pfx_teste) -> None:
    config_nfe.regime_tributario = 3
    config_nfe.save()
    payload = _payload_nfe(
        config_nfe, _pessoa(),
        [_item("Parachoque", "2", "100.00", "10.00"), _item("Farol", "1", "50.00")],
    )
    lote = _lote_valido(montar_nfe(payload, _dados("55", config_nfe), config_nfe), pfx_teste)
    inf = lote.find("n:NFe/n:infNFe", NS)
    a, b = (_ibscbs(d) for d in inf.findall("n:det", NS))
    assert (a["vBC"], a["vIBSUF"], a["vCBS"]) == ("159.90", "0.16", "1.44")  # 190-22.80-1.30-6.00
    assert (b["vBC"], b["vIBSUF"], b["vCBS"]) == ("42.17", "0.04", "0.38")  # 50-6.00-0.33-1.50
    tot = inf.find("n:total/n:IBSCBSTot", NS)
    assert tot.findtext("n:vBCIBSCBS", namespaces=NS) == "202.07"
    assert tot.findtext("n:gCBS/n:vCBS", namespaces=NS) == "1.82"


@pytest.mark.django_db
def test_ibscbs_sem_regra_para_2027_recusa(config_nfe) -> None:
    from apps.fiscal.proprio.nfe_xml import NfeXmlInvalido

    payload = _payload_nfe(config_nfe, _pessoa(), [_item("Farol", "1", "50.00")])
    emissao = datetime(2027, 1, 2, 9, 0, tzinfo=ZoneInfo("America/Manaus"))
    with pytest.raises(NfeXmlInvalido, match="2027"):
        montar_nfe(payload, _dados("55", config_nfe, emissao=emissao), config_nfe)


@pytest.mark.django_db
def test_resp_tec_com_cnpj_do_emitente_por_padrao(config_nfe, pfx_teste, settings) -> None:
    settings.FISCAL_RESP_TEC_CNPJ = ""
    payload = _payload_nfe(config_nfe, _pessoa(), [_item("Farol", "1", "50.00")])
    lote = _lote_valido(montar_nfe(payload, _dados("55", config_nfe), config_nfe), pfx_teste)
    resp = lote.find("n:NFe/n:infNFe/n:infRespTec", NS)
    assert [(etree.QName(c).localname, c.text) for c in resp] == [
        ("CNPJ", config_nfe.cnpj), ("xContato", "Contato Teste"),
        ("email", "contato@example.com"), ("fone", "92000000000"),
    ]
    settings.FISCAL_RESP_TEC_CNPJ = "11.222.333/0001-81"
    xml = etree.fromstring(montar_nfe(payload, _dados("55", config_nfe), config_nfe))
    assert xml.findtext("n:infNFe/n:infRespTec/n:CNPJ", namespaces=NS) == "11222333000181"


@pytest.mark.django_db
def test_resp_tec_sem_telefone_recusa(config_nfe, settings) -> None:
    from apps.fiscal.proprio.nfe_xml import NfeXmlInvalido

    settings.FISCAL_RESP_TEC_FONE = ""
    payload = _payload_nfe(config_nfe, _pessoa(), [_item("Farol", "1", "50.00")])
    with pytest.raises(NfeXmlInvalido, match="Responsável técnico"):
        montar_nfe(payload, _dados("55", config_nfe), config_nfe)


@pytest.mark.django_db
def test_ibscbs_base_nunca_negativa_com_desconto_total(config_nfe, pfx_teste) -> None:
    config_nfe.regime_tributario = 3
    config_nfe.save()
    payload = _payload_nfe(config_nfe, _pessoa(), [_item("Cortesia", "1", "100.00", "100.00")])
    lote = _lote_valido(montar_nfe(payload, _dados("55", config_nfe), config_nfe), pfx_teste)
    det = lote.find("n:NFe/n:infNFe/n:det", NS)
    assert _ibscbs(det)["vBC"] == "0.00" and _ibscbs(det)["vCBS"] == "0.00"
