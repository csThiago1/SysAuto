"""Leitura pura dos documentos recebidos (NF-e do AN e NFS-e do ADN)."""
import base64
import gzip
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest

from apps.fiscal.proprio.leitura_recebidas import (
    DocumentoIlegivel,
    ler_doc_zip,
    ler_evento_nfe,
    ler_evento_nfse,
    ler_nfse,
    ler_proc_nfe,
    ler_res_nfe,
)

AMOSTRAS = Path(__file__).parent / "amostras" / "recebidas"
CHAVE = "13261211111111000111550010000001231000001230"


def _xml(nome: str) -> bytes:
    return (AMOSTRAS / nome).read_bytes()


def test_res_nfe():
    d = ler_res_nfe(_xml("resNFe.xml"))
    assert d.chave == CHAVE and not d.completo and d.situacao == "autorizada"
    assert d.emitente_cnpj == "11111111000111" and d.emitente_ie == "042906105"
    assert d.emitente_nome == "FORNECEDOR PECAS LTDA"
    assert d.valor_total == Decimal("1234.56") and d.tipo_operacao == "1"
    assert d.data_emissao.utcoffset() is not None and d.itens == []
    assert isinstance(d.data_autorizacao, datetime)


def test_res_nfe_cancelada():
    assert ler_res_nfe(_xml("resNFe_cancelada.xml")).situacao == "cancelada"


def test_proc_nfe_st_por_item():
    d = ler_proc_nfe(_xml("procNFe_st.xml"))
    assert d.completo and d.situacao == "autorizada" and d.chave == CHAVE
    assert (d.numero, d.serie) == ("123", "1")
    assert d.destinatario_cnpj == "12345678000195"
    assert d.valor_total == Decimal("1234.56")
    assert d.data_autorizacao.isoformat() == "2026-12-10T10:31:00-04:00"
    i1, i2 = d.itens
    assert i1.numero_item == 1 and i1.cest == "0100100" and i1.ncm == "87081000"
    assert i1.quantidade == Decimal("2.0000") and i1.valor_total == Decimal("1000.00")
    assert i1.cst_icms == "60" and i1.v_bc_st_ret == Decimal("100.00")
    assert i1.p_st == Decimal("18.0000") and i1.v_icms_substituto == Decimal("5.00")
    assert i1.v_icms_st_ret == Decimal("13.00")
    assert i2.csosn == "102" and i2.cst_icms == "" and i2.v_icms_st_ret == 0 and i2.cest == ""


def test_evento_res_e_proc():
    r = ler_evento_nfe(_xml("resEvento_cancelamento.xml"))
    assert (r.chave, r.tp_evento, r.n_seq) == (CHAVE, "110111", 1)
    assert r.protocolo == "913260000000002" and r.cnpj_autor == "11111111000111"
    assert r.descricao == "Cancelamento homologado" and r.dh_evento.utcoffset() is not None
    p = ler_evento_nfe(_xml("procEventoNFe_cancelamento.xml"))
    assert (p.chave, p.tp_evento, p.n_seq, p.descricao) == (CHAVE, "110111", 1, "Cancelamento")
    assert p.protocolo == "913260000000002"


def test_nfse_tomador_e_prestador():
    d = ler_nfse(_xml("nfse_tomador.xml"))
    assert d.chave == "1302603221111111100011100000000000012612000020OQC2"
    assert d.numero == "1" and d.tomador_cnpj == "12345678000195"
    assert d.prestador_cnpj == "11111111000111" and d.valor_total == Decimal("1.00")
    assert d.prestador_nome == "DSCAR CENTRO AUTOMOTIVO LTDA" and d.data_emissao.utcoffset()
    assert ler_nfse(_xml("nfse_prestador.xml")).prestador_cnpj == "12345678000195"


def test_evento_nfse_cancelamento():
    e = ler_evento_nfse(_xml("evento_nfse_cancelamento.xml"))
    assert e.tipo == "cancelamento" and e.chave.startswith("1302603") and e.dh_evento.utcoffset()
    sub = _xml("evento_nfse_cancelamento.xml").replace(b"e101101", b"e105102")
    assert ler_evento_nfse(sub).tipo == "substituicao"
    assert ler_evento_nfse(_xml("evento_nfse_cancelamento.xml").replace(b"e101101", b"e999999")).tipo == "outro"


def test_doc_zip_tipo_pelo_schema():
    z = base64.b64encode(gzip.compress(b"<a/>")).decode()
    assert ler_doc_zip("resNFe_v1.01.xsd", z) == ("resNFe", b"<a/>")
    assert ler_doc_zip("procNFe_v4.00.xsd", z)[0] == "procNFe"
    assert ler_doc_zip("resEvento_v1.01.xsd", z)[0] == "resEvento"
    assert ler_doc_zip("procEventoNFe_v1.00.xsd", z)[0] == "procEvento"
    assert ler_doc_zip("outro.xsd", z)[0] == "desconhecido"


def test_ilegivel():
    with pytest.raises(DocumentoIlegivel):
        ler_res_nfe(b"<nao fechado")
    with pytest.raises(DocumentoIlegivel):
        ler_res_nfe(_xml("procNFe_st.xml"))


def test_xxe_nao_resolve():
    xml = (b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
           b'<resNFe xmlns="http://www.portalfiscal.inf.br/nfe"><chNFe>&x;</chNFe></resNFe>')
    try:
        d = ler_res_nfe(xml)
    except DocumentoIlegivel:
        return
    assert "root:" not in d.chave


def test_chave_invalida_e_ilegivel():
    ruim = _xml("resNFe.xml").replace(CHAVE.encode(), b"123")
    with pytest.raises(DocumentoIlegivel):
        ler_res_nfe(ruim)
    ruim = _xml("procNFe_st.xml").replace(CHAVE.encode(), b"9" * 43)
    with pytest.raises(DocumentoIlegivel):
        ler_proc_nfe(ruim)


def test_chave_nfse_invalida_e_ilegivel():
    with pytest.raises(DocumentoIlegivel):
        ler_nfse(_xml("nfse_tomador.xml").replace(b"NFS13026032", b"NFS1"))
