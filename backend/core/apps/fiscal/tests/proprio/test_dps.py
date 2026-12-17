"""Testes da montagem da DPS e do pedido de cancelamento (NFS-e nacional)."""
from datetime import datetime

import pytest

from apps.fiscal.proprio.dps import dps_id, montar_cancelamento, montar_dps

CHAVE = "1" * 50


def test_dps_id_tem_45_caracteres_e_pedacos() -> None:
    valor = dps_id("1302603", "12345678000195", "1", "7")
    assert len(valor) == 45
    assert valor.startswith("DPS")
    assert valor[3:10] == "1302603"
    assert valor[10] == "2"
    assert valor[11:25] == "12345678000195"
    assert valor[25:30] == "00001"
    assert valor[30:] == "000000000000007"


@pytest.mark.django_db
def test_dps_particular_valida_no_xsd(fiscal_config, payload_particular) -> None:
    dps = montar_dps(payload_particular, "homologacao")
    assert dps.validate_xml() == []
    inf = dps.infDPS
    assert inf.Id == dps_id(
        "1302603", fiscal_config.cnpj, payload_particular["serie_dps"],
        payload_particular["numero_dps"],
    )
    assert inf.tpAmb.value == "2"
    assert inf.toma.CPF == "12345678909"
    assert inf.prest.regTrib.opSimpNac.value == "3"  # ME/EPP (2 = MEI: E0160)
    assert inf.prest.regTrib.regApTribSN.value == "1"  # exigido no ME/EPP (E0166)
    assert datetime.fromisoformat(inf.dhEmi).microsecond == 0


@pytest.mark.django_db
def test_dps_producao_usa_tpamb_1(payload_particular) -> None:
    assert montar_dps(payload_particular, "producao").infDPS.tpAmb.value == "1"


@pytest.mark.django_db
def test_dps_tomador_cnpj(payload_particular) -> None:
    payload = dict(payload_particular)
    payload.pop("cpf_tomador")
    payload["cnpj_tomador"] = "11222333000181"
    dps = montar_dps(payload, "homologacao")
    assert dps.infDPS.toma.CNPJ == "11222333000181"
    assert dps.infDPS.toma.CPF is None
    assert dps.validate_xml() == []


@pytest.mark.django_db
def test_dps_opcionais_vazios_ficam_none(payload_particular) -> None:
    dps = montar_dps(payload_particular, "homologacao")
    assert dps.infDPS.subst is None
    assert dps.infDPS.toma.email is None
    assert dps.infDPS.toma.fone is None
    assert dps.infDPS.toma.end.xCpl is None


@pytest.mark.django_db
def test_dps_com_contatos_e_complemento_valida(payload_particular) -> None:
    payload = {
        **payload_particular,
        "complemento_tomador": "Sala 2",
        "email_tomador": "cliente@example.com",
        "telefone_tomador": "92999990000",
    }
    dps = montar_dps(payload, "homologacao")
    assert dps.infDPS.toma.email == "cliente@example.com"
    assert dps.validate_xml() == []


def _com_substituicao(payload: dict, codigo: str) -> dict:
    """Como a NfseSubstituirView: ``update`` com as chaves extras sobre o payload do builder."""
    resultado = dict(payload)
    resultado.update(
        {"chave_nfse_substituida": CHAVE, "codigo_justificativa_substituicao": codigo}
    )
    return resultado


@pytest.mark.django_db
def test_dps_substituicao_preenche_subst(payload_particular) -> None:
    dps = montar_dps(_com_substituicao(payload_particular, "01"), "homologacao")
    subst = dps.infDPS.subst
    assert subst.chSubstda == CHAVE
    assert subst.cMotivo.value == "01"
    assert subst.xMotivo == "Desenquadramento de NFS-e do Simples Nacional"
    assert dps.validate_xml() == []


@pytest.mark.django_db
def test_dps_substituicao_codigo_99_usa_outros(payload_particular) -> None:
    dps = montar_dps(_com_substituicao(payload_particular, "99"), "homologacao")
    assert dps.infDPS.subst.xMotivo == "Outros: correção dos dados da NFS-e"
    assert dps.validate_xml() == []  # xMotivo tem no mínimo 15 caracteres (TSMotivo)


@pytest.mark.django_db
def test_dps_substituicao_codigo_invalido_levanta_erro_claro(payload_particular) -> None:
    with pytest.raises(ValueError, match="substituição inválido: 77"):
        montar_dps(_com_substituicao(payload_particular, "77"), "homologacao")


@pytest.mark.django_db
def test_dps_cpf_formatado_vira_so_digitos(payload_particular) -> None:
    payload = {**payload_particular, "cpf_tomador": "123.456.789-09"}
    dps = montar_dps(payload, "homologacao")
    assert dps.infDPS.toma.CPF == "12345678909"
    assert dps.validate_xml() == []


@pytest.mark.django_db
def test_dps_cnpj_formatado_vira_so_digitos(payload_particular) -> None:
    payload = dict(payload_particular)
    payload.pop("cpf_tomador")
    payload["cnpj_tomador"] = "11.222.333/0001-81"
    dps = montar_dps(payload, "homologacao")
    assert dps.infDPS.toma.CNPJ == "11222333000181"
    assert dps.infDPS.toma.CPF is None
    assert dps.validate_xml() == []


def test_cancelamento_valido_no_xsd() -> None:
    pedido = montar_cancelamento(
        CHAVE, "12345678000195", "homologacao", "Erro na emissao da nota"
    )
    assert pedido.validate_xml() == []
    assert pedido.versao == "1.02"
    inf = pedido.infPedReg
    assert inf.Id == "PRE" + CHAVE + "101101"  # 59 posições (TSIdPedRegEvt 1.02)
    assert inf.chNFSe == CHAVE
    assert inf.CNPJAutor == "12345678000195"
    assert inf.tpAmb.value == "2"
    assert inf.e101101.cMotivo.value == "1"
    assert inf.e101101.xMotivo == "Erro na emissao da nota"


@pytest.mark.django_db
def test_dps_leiaute_1_02_com_inddest_na_raiz(payload_particular) -> None:
    from lxml import etree

    dps = montar_dps(payload_particular, "homologacao")
    raiz = etree.fromstring(dps.to_xml().encode())
    assert raiz.get("versao") == "1.02"
    filhos = [etree.QName(e).localname for e in raiz.find("{*}infDPS")]
    i = filhos.index("toma")
    assert filhos[i + 1] == "indDest" and filhos[i + 2] == "serv"
    assert raiz.findtext("{*}infDPS/{*}indDest") == "0"
    assert not dps.to_xml().startswith("<?xml")  # a declaração entra depois da assinatura


def test_xml_invalido_devolve_mensagem_do_xsd_1_02() -> None:
    pedido = montar_cancelamento(CHAVE, "123", "homologacao", "Erro na emissao da nota")
    assert pedido.validate_xml()  # CNPJAutor com 3 dígitos não passa no TSCNPJ
