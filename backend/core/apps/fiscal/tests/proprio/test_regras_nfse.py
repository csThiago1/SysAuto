"""Testes das regras tributárias da DS Car na NFS-e (por competência e regime)."""
from datetime import date, datetime
from decimal import Decimal

import pytest

from apps.fiscal.proprio.dps import montar_dps
from apps.fiscal.proprio.regras_nfse import tributos_nfse
from apps.fiscal.services import manaus_nfse
from apps.fiscal.services.manaus_nfse import ManausNfseBuilder, ManualNfseBuilder

D = Decimal


@pytest.fixture
def propria(fiscal_config, monkeypatch):
    """Sem consulta de retenção na rede."""
    monkeypatch.setattr(
        manaus_nfse, "consultar_retencoes", lambda config: lambda municipio, competencia: []
    )


def _normal(valor: str = "1000.00", competencia: date = date(2026, 6, 10), retido=False):
    return tributos_nfse(D(valor), competencia, 3, retido)


def test_regime_normal_2026_valor_1000() -> None:
    t = _normal()
    assert (t.aliquota_iss, t.valor_iss) == (D("5.00"), D("50.00"))
    assert (t.pis, t.cofins) == (D("6.50"), D("30.00"))
    assert (t.aliquota_pis, t.aliquota_cofins) == (D("0.65"), D("3.00"))
    assert t.cst_pis_cofins == "01"
    assert t.ibscbs == {
        "cst": "000",
        "cclasstrib": "000001",
        "cind_op": "050101",
        "base": D("913.50"),
        "cbs": D("8.22"),
        "ibs_uf": D("0.91"),
        "ibs_mun": D("0.00"),
    }
    assert (t.trib_aprox_fed, t.trib_aprox_est, t.trib_aprox_mun) == (
        D("36.50"),
        D("0.00"),
        D("50.00"),
    )
    assert t.valor_liquido == D("1000.00")


def test_regime_normal_iss_retido() -> None:
    t = _normal(retido=True)
    assert t.valor_liquido == D("1000.00") - t.valor_iss == D("950.00")


def test_simples_2026() -> None:
    t = tributos_nfse(D("1000.00"), date(2026, 6, 10), 1, False)
    assert t.ibscbs is None
    assert (t.pis, t.cofins) == (D("0.00"), D("0.00"))
    assert t.cst_pis_cofins is None
    assert (t.aliquota_iss, t.valor_iss) == (D("0.00"), D("0.00"))
    assert t.trib_aprox_mun == D("20.10")
    assert t.trib_aprox_fed == D("39.90")
    assert t.trib_aprox_est == D("0.00")
    assert t.valor_liquido == D("1000.00")


def test_competencia_2027_regime_normal_nao_emite() -> None:
    with pytest.raises(NotImplementedError, match="2027"):
        tributos_nfse(D("1000.00"), date(2027, 1, 1), 3, False)


def test_competencia_2027_simples_segue_regra_do_simples() -> None:
    assert tributos_nfse(D("1000.00"), date(2027, 3, 1), 1, False).ibscbs is None


def test_regra_pela_competencia_nao_pela_emissao() -> None:
    """A função só recebe a competência: 31/12/2026 usa a regra de 2026 mesmo em 2027."""
    t = tributos_nfse(D("1000.00"), date(2026, 12, 31), 3, False)
    assert t.valor_iss == D("50.00")
    assert t.ibscbs is not None


@pytest.mark.django_db
def test_manual_competencia_explicita_vence_a_data_de_emissao(fiscal_config, os_particular, propria):
    fiscal_config.regime_tributario = 3
    fiscal_config.save(update_fields=["regime_tributario"])
    payload = ManualNfseBuilder.build(
        {
            "itens": [{"valor_unitario": "100.00", "quantidade": "1"}],
            "discriminacao": "Serviço",
            "data_emissao": datetime(2027, 1, 2, 10, 0, tzinfo=manaus_nfse._TZ_MANAUS),
            "data_competencia": date(2026, 12, 31),
        },
        os_particular.destinatario,
        fiscal_config,
        "ref-teste",
    )
    assert payload["data_competencia"] == "2026-12-31"
    assert payload["tributos"]["valor_iss"] == "5.00"
    assert payload["codigo_nbs"] == "120013110"


def test_arredondamento_half_up() -> None:
    t = _normal("10.10")  # PIS 0,0657 -> 0,07; COFINS 0,303 -> 0,30
    assert (t.pis, t.cofins) == (D("0.07"), D("0.30"))


def test_regime_invalido() -> None:
    with pytest.raises(ValueError):
        tributos_nfse(D("10"), date(2026, 1, 1), 9, False)


def _payload_regime(fiscal_config, os_particular, regime: int, monkeypatch) -> dict:
    monkeypatch.setattr(
        manaus_nfse,
        "_agora_manaus",
        lambda: datetime(2026, 6, 10, 9, 0, tzinfo=manaus_nfse._TZ_MANAUS),
    )
    fiscal_config.regime_tributario = regime
    fiscal_config.save(update_fields=["regime_tributario"])
    return ManausNfseBuilder.build(os_particular, fiscal_config, "ref-teste")


@pytest.mark.django_db
def test_dps_regime_normal_tem_tribfed_e_ibscbs(fiscal_config, os_particular, monkeypatch, propria):
    payload = _payload_regime(fiscal_config, os_particular, 3, monkeypatch)
    dps = montar_dps(payload, "homologacao")
    assert dps.validate_xml() == []
    xml = dps.to_xml()
    inf = dps.infDPS
    assert inf.IBSCBS.cIndOp == "050101"
    assert inf.prest.regTrib.opSimpNac.value == "1"
    assert inf.prest.regTrib.regApTribSN is None and "regApTribSN" not in xml
    assert inf.IBSCBS.valores.trib.CST == "000"
    assert inf.IBSCBS.valores.trib.cClassTrib == "000001"
    pc = inf.valores.trib.tribFed.piscofins
    assert (pc.CST.value, pc.vBCPisCofins) == ("01", "250.00")
    assert (pc.vPis, pc.vCofins, pc.tpRetPisCofins) == ("1.63", "7.50", "0")
    assert pc.pAliqPis == "0.65" and pc.pAliqCofins == "3.00"
    tot = inf.valores.trib.totTrib.vTotTrib
    assert (tot.vTotTribFed, tot.vTotTribEst, tot.vTotTribMun) == ("9.13", "0.00", "12.50")
    assert "IBSCBS" in xml
    assert inf.indDest.value == "0" and "indDest" not in xml.split("<IBSCBS>")[1]
    assert payload["codigo_nbs"] == "120013110"


@pytest.mark.django_db
def test_dps_simples_sem_ibscbs(fiscal_config, os_particular, monkeypatch, propria):
    payload = _payload_regime(fiscal_config, os_particular, 1, monkeypatch)
    dps = montar_dps(payload, "homologacao")
    assert dps.validate_xml() == []
    assert dps.infDPS.IBSCBS is None
    assert dps.infDPS.prest.regTrib.opSimpNac.value == "3"
    assert dps.infDPS.prest.regTrib.regApTribSN.value == "1"
    assert dps.infDPS.valores.trib.tribFed is None
    assert "IBSCBS" not in dps.to_xml()
    assert dps.infDPS.valores.trib.totTrib.vTotTrib.vTotTribMun == "5.03"


@pytest.mark.django_db
def test_builder_usa_nbs_120013110(fiscal_config, os_particular) -> None:
    payload = ManausNfseBuilder.build(os_particular, fiscal_config, "ref-teste")
    assert payload["codigo_nbs"] == "120013110"
    assert payload["codigo_tributacao_nacional_iss"] == "141201"


@pytest.mark.django_db
def test_builder_aliquota_iss_vem_da_tabela_nao_da_config(
    fiscal_config, os_particular, monkeypatch, propria
) -> None:
    fiscal_config.aliquota_iss_default = D("2.00")
    payload = _payload_regime(fiscal_config, os_particular, 3, monkeypatch)
    assert payload["tributos"]["aliquota_iss"] == "5.00"
    assert payload["tributos"]["valor_iss"] == "12.50"  # 250,00 x 5%
    assert payload["data_competencia"] == "2026-06-10"
