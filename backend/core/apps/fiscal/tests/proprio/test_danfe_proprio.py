"""DANFE (55), DANFC-e (65) e DACC-e das notas próprias, a partir de notas da Task 2."""
from decimal import Decimal

import pytest
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from lxml import etree

from apps.fiscal.models import FiscalDocument
from apps.fiscal.proprio.danfce import gerar_danfce_pdf
from apps.fiscal.proprio.danfe import gerar_danfe_pdf, regravar_danfe
from apps.fiscal.proprio.dacce import gerar_dacce_pdf
from apps.fiscal.proprio.nfe_xml import (
    NfeXmlInvalido,
    assinar_nfe,
    montar_nfe,
    montar_nfe_proc,
)
from apps.fiscal.proprio.sefaz_soap import chamar_soap
from apps.fiscal.services.nfce_builder import NfceBuilder, NfceItem
from apps.fiscal.tests.proprio.test_danfse import _texto
from apps.fiscal.tests.proprio.test_nfe_xml import (  # noqa: F401
    NS,
    _dados,
    _item,
    _payload_nfe,
    _pessoa,
    config_nfe,
)
from apps.fiscal.tests.proprio.test_nfse_nacional import storage_memoria  # noqa: F401
from apps.fiscal.proprio.certificado import carregar_pfx

NFE = "http://www.portalfiscal.inf.br/nfe"


def _proc(nfe_assinada: bytes, chave: str, tp_amb: str = "2") -> bytes:
    return montar_nfe_proc(nfe_assinada, _prot(chave, tp_amb).encode())


def _prot(chave: str, tp_amb: str = "2") -> str:
    return (
        f'<protNFe versao="4.00" xmlns="{NFE}"><infProt><tpAmb>{tp_amb}</tpAmb>'
        f"<verAplic>TESTE</verAplic><chNFe>{chave}</chNFe>"
        "<dhRecbto>2026-12-18T10:31:00-04:00</dhRecbto><nProt>113260000000001</nProt>"
        "<digVal>AAAAAAAAAAAAAAAAAAAAAAAAAAA=</digVal><cStat>100</cStat>"
        "<xMotivo>Autorizado o uso da NF-e</xMotivo></infProt></protNFe>"
    )


@pytest.fixture
def proc55(config_nfe, pfx_teste):  # noqa: F811
    payload = _payload_nfe(config_nfe, _pessoa(), [_item("Parachoque", "1", "150.00")])
    dados = _dados("55", config_nfe)
    nfe = assinar_nfe(montar_nfe(payload, dados, config_nfe), carregar_pfx(*pfx_teste))
    return _proc(nfe, dados.chave)


@pytest.fixture
def proc65(config_nfe, pfx_teste):  # noqa: F811
    itens = [NfceItem(codigo_produto="CERA", descricao="Cera automotiva", ncm="34052000",
                      unidade="UN", quantidade=Decimal("1"), valor_unitario=Decimal("39.90"))]
    tax = NfceBuilder.tax_config_from_fiscal_config(config_nfe)
    payload = NfceBuilder.build(itens, config_nfe, tax, "ref-nfce", forma_pagamento="17")
    dados = _dados("65", config_nfe)
    nfe = assinar_nfe(montar_nfe(payload, dados, config_nfe), carregar_pfx(*pfx_teste))
    return _proc(nfe, dados.chave)


def _evento(chave: str, cnpj: str) -> bytes:
    return (
        f'<procEventoNFe versao="1.00" xmlns="{NFE}"><evento versao="1.00"><infEvento '
        f'Id="ID110110{chave}01"><cOrgao>13</cOrgao><tpAmb>2</tpAmb><CNPJ>{cnpj}</CNPJ>'
        f"<chNFe>{chave}</chNFe><dhEvento>2026-12-18T11:00:00-04:00</dhEvento>"
        "<tpEvento>110110</tpEvento><nSeqEvento>1</nSeqEvento><verEvento>1.00</verEvento>"
        '<detEvento versao="1.00"><descEvento>Carta de Correção</descEvento>'
        "<xCorrecao>Corrigir o endereco de entrega do destinatario para a Rua B</xCorrecao>"
        "<xCondUso>A Carta de Correção é disciplinada pelo parágrafo 1o-A do art. 7o do "
        "Convênio S/N, de 15 de dezembro de 1970.</xCondUso></detEvento></infEvento></evento>"
        f'<retEvento versao="1.00"><infEvento><tpAmb>2</tpAmb><cStat>135</cStat>'
        f"<chNFe>{chave}</chNFe><nProt>113260000000002</nProt>"
        "<dhRegEvento>2026-12-18T11:00:05-04:00</dhRegEvento></infEvento></retEvento>"
        "</procEventoNFe>"
    ).encode()


@pytest.mark.django_db
def test_danfe_e_danfce_geram_pdf(proc55, proc65) -> None:
    for xml in (proc55, proc65):
        assert etree.fromstring(xml).tag == f"{{{NFE}}}nfeProc"
    pdf55 = gerar_danfe_pdf(proc55)
    pdf65 = gerar_danfce_pdf(proc65)
    assert pdf55.startswith(b"%PDF") and pdf65.startswith(b"%PDF")
    assert gerar_danfe_pdf(proc55, cancelada=True) != pdf55
    assert gerar_danfce_pdf(proc65, cancelada=True) != pdf65
    assert "CANCELADA" in _texto(gerar_danfce_pdf(proc65, cancelada=True))


@pytest.mark.django_db
def test_dacce_gera_pdf(proc55, config_nfe) -> None:
    chave = etree.fromstring(proc55).findtext(".//n:infProt/n:chNFe", namespaces=NS)
    pdf = gerar_dacce_pdf(proc55, _evento(chave, config_nfe.cnpj))
    assert pdf.startswith(b"%PDF")
    assert config_nfe.razao_social in _texto(pdf)


@pytest.mark.django_db
@pytest.mark.parametrize("tipo", ["nfe", "nfce"])
def test_regravar_danfe_poe_cancelada(tipo, proc55, proc65, config_nfe, storage_memoria):  # noqa: F811
    xml = proc55 if tipo == "nfe" else proc65
    base = f"fiscal-proprio/nfe/homologacao/{tipo}"
    doc = FiscalDocument.objects.create(
        document_type=tipo, status="cancelled", ref=f"ref-{tipo}", config=config_nfe,
        key="x" * 44, manual_reason="teste",
        caminho_xml=default_storage.save(f"{base}.xml", ContentFile(xml)),
    )
    regravar_danfe(doc, "cancelada")
    assert doc.caminho_pdf.endswith(".pdf")
    with default_storage.open(doc.caminho_pdf) as f:
        assert f.read().startswith(b"%PDF")


@pytest.mark.django_db
def test_amostras_para_inspecao(proc55, proc65, config_nfe) -> None:
    import os
    pasta = os.environ.get("AMOSTRAS_DANFE")
    if not pasta:
        pytest.skip("só para gerar amostras")
    chave = etree.fromstring(proc55).findtext(".//n:infProt/n:chNFe", namespaces=NS)
    for nome, pdf in (
        ("danfe55.pdf", gerar_danfe_pdf(proc55)), ("danfce65.pdf", gerar_danfce_pdf(proc65)),
        ("dacce.pdf", gerar_dacce_pdf(proc55, _evento(chave, config_nfe.cnpj))),
    ):
        with open(os.path.join(pasta, nome), "wb") as f:
            f.write(pdf)


class _Resp:
    status_code = 200

    def __init__(self, content: bytes) -> None:
        self.content = content


class _Sessao:
    def __init__(self, content: bytes) -> None:
        self.resp = _Resp(content)

    def post(self, *a, **k):  # noqa: ANN002, ANN003
        return self.resp


@pytest.mark.django_db
def test_proc_sem_namespace_do_envelope_e_valido_no_xsd(config_nfe, pfx_teste) -> None:
    payload = _payload_nfe(config_nfe, _pessoa(), [_item("Parachoque", "1", "150.00")])
    dados = _dados("55", config_nfe)
    nfe = assinar_nfe(montar_nfe(payload, dados, config_nfe), carregar_pfx(*pfx_teste))
    wsdl = "http://www.portalfiscal.inf.br/nfe/wsdl/NFeAutorizacao4"
    ret = (
        '<soap12:Envelope xmlns:soap12="http://www.w3.org/2003/05/soap-envelope"><soap12:Body>'
        f'<nfeResultMsg xmlns="{wsdl}"><retEnviNFe xmlns="{NFE}" versao="4.00"><tpAmb>2</tpAmb>'
        "<verAplic>TESTE</verAplic><cStat>104</cStat><xMotivo>Lote processado</xMotivo>"
        "<cUF>13</cUF><dhRecbto>2026-12-18T10:31:00-04:00</dhRecbto>"
        f"{_prot(dados.chave)}</retEnviNFe></nfeResultMsg></soap12:Body></soap12:Envelope>"
    ).encode()
    el = chamar_soap(_Sessao(ret), "https://x", "nfeAutorizacaoLote", wsdl, b"<a/>",
                     envolver_em=None)
    prot = el.find(f"{{{NFE}}}protNFe")
    assert "soap" in etree.tostring(prot).decode()  # prova que a origem herda o namespace
    proc = montar_nfe_proc(nfe, prot)
    assert b"soap" not in proc
    raiz = etree.fromstring(proc)
    assert raiz.findtext(".//n:infProt/n:cStat", namespaces=NS) == "100"
    assert raiz.findtext(".//n:infProt/n:nProt", namespaces=NS) == "113260000000001"
    assert gerar_danfe_pdf(proc).startswith(b"%PDF")


@pytest.mark.django_db
def test_proc_invalido_no_xsd_levanta(config_nfe, pfx_teste) -> None:
    payload = _payload_nfe(config_nfe, _pessoa(), [_item("Parachoque", "1", "150.00")])
    dados = _dados("55", config_nfe)
    nfe = assinar_nfe(montar_nfe(payload, dados, config_nfe), carregar_pfx(*pfx_teste))
    ruim = _prot(dados.chave).replace("<nProt>113260000000001</nProt>", "<nProt>12</nProt>")
    with pytest.raises(NfeXmlInvalido):
        montar_nfe_proc(nfe, ruim.encode())
