"""Testes da montagem da DPS e do pedido de cancelamento (NFS-e nacional)."""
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
    assert inf.prest.regTrib.opSimpNac.value == "2"
    assert "." not in inf.dhEmi.split("T")[1].split("-")[0]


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


@pytest.mark.django_db
def test_dps_substituicao_preenche_subst(payload_particular) -> None:
    payload = {
        **payload_particular,
        "chave_nfse_substituida": CHAVE,
        "codigo_justificativa_substituicao": "01",
    }
    dps = montar_dps(payload, "homologacao")
    subst = dps.infDPS.subst
    assert subst.chSubstda == CHAVE
    assert subst.cMotivo.value == "01"
    assert subst.xMotivo == "Desenquadramento de NFS-e do Simples Nacional"
    assert dps.validate_xml() == []


@pytest.mark.django_db
def test_dps_substituicao_codigo_desconhecido_usa_descricao_padrao(payload_particular) -> None:
    payload = {
        **payload_particular,
        "chave_nfse_substituida": CHAVE,
        "codigo_justificativa_substituicao": "99",
    }
    assert montar_dps(payload, "homologacao").infDPS.subst.xMotivo == "Outros"


def test_cancelamento_valido_no_xsd() -> None:
    pedido = montar_cancelamento(
        CHAVE, "12345678000195", "homologacao", "Erro na emissao da nota"
    )
    assert pedido.validate_xml() == []
    inf = pedido.infPedReg
    assert inf.Id == "PRE" + CHAVE + "101101"  # 59 posições, como exige o XSD v1.01
    assert inf.chNFSe == CHAVE
    assert inf.CNPJAutor == "12345678000195"
    assert inf.tpAmb.value == "2"
    assert inf.e101101.cMotivo.value == "1"
    assert inf.e101101.xMotivo == "Erro na emissao da nota"
