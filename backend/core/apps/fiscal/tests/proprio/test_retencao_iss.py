"""Retenção do ISS (skill dscar-nfse-emissao, seção 5) pelas regras do município."""
import copy
import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from django.core.cache import cache

from apps.fiscal.exceptions import FiscalValidationError
from apps.fiscal.proprio.nfse_nacional import NfseNacionalEmissor
from apps.fiscal.proprio.regras_nfse import (
    REGIME_NORMAL,
    REGIME_SIMPLES,
    codigo_servico_municipal,
)
from apps.fiscal.proprio.retencao_iss import consultar_retencoes, iss_retido
from apps.fiscal.services import manaus_nfse
from apps.fiscal.services.manaus_nfse import ManausNfseBuilder

COMP = date(2026, 6, 10)
NOV, DEZ = date(2026, 11, 15), date(2026, 12, 10)
CNPJ_TOMADOR = "61198164010394"
MANAUS, SAO_PAULO = "1302603", "3550308"
SERVICO = "141201"
VALOR = Decimal("250.00")
# Resposta real da produção restrita (GET .../parametrizacao/1302603/2026-12-01/retencoes).
CORPO_REAL = json.loads(
    (Path(__file__).parent / "fixtures" / "retencoes_manaus_restrita_202612.json").read_text()
)
REGRAS_REAIS = CORPO_REAL["retencoes"]["retencoesMunicipais"]


def _regras(*regras):
    return lambda municipio, competencia: list(regras)


def _regra_141201(**alteracoes):
    """Cópia da regra real que lista o 14.12.01.100 (vigente desde 01/12/2026), alterada."""
    base = next(
        r for r in REGRAS_REAIS
        if any(s["codigoCompleto"] == "14.12.01.100" for s in r.get("servicos") or [])
    )
    regra = copy.deepcopy(base)
    regra.update(alteracoes)
    return regra


def _sem_exclusoes(**alteracoes):
    return _regra_141201(
        **{"naoAplicarPrestNaoOpt": False, "naoAplicarPrestMeEpp": False, **alteracoes}
    )


def _retido(consultar, competencia=DEZ, regime=REGIME_NORMAL, valor=VALOR, doc=CNPJ_TOMADOR,
            municipio=MANAUS, servico=SERVICO) -> bool:
    return iss_retido(
        doc, municipio, competencia, consultar, c_trib_nac=servico, regime=regime, valor=valor
    )


def _falha(municipio, competencia):
    raise RuntimeError("API fora do ar")


def test_codigo_municipal_vem_da_tabela() -> None:
    assert codigo_servico_municipal("141201") == "14.12.01.100"
    assert codigo_servico_municipal("010101") is None


def test_cpf_nao_retem_sem_consultar() -> None:
    assert _retido(_falha, doc="123.456.789-09") is False


def test_pj_fora_de_manaus_nao_retem_sem_consultar() -> None:
    assert _retido(_falha, municipio=SAO_PAULO) is False


@pytest.mark.parametrize("competencia", [NOV, DEZ])
@pytest.mark.parametrize("regime", [REGIME_SIMPLES, REGIME_NORMAL])
def test_regras_reais_da_restrita_nao_retem(competencia, regime) -> None:
    # Novembro: nenhuma regra lista o 14.12.01.100. Dezembro: a regra lista, mas exclui
    # prestador do Simples e prestador não optante (os dois regimes).
    assert _retido(_regras(*REGRAS_REAIS), competencia, regime) is False


@pytest.mark.parametrize("regime", [REGIME_SIMPLES, REGIME_NORMAL])
def test_regra_sem_exclusoes_retem_em_dezembro_e_nao_em_novembro(regime) -> None:
    regras = _regras(*REGRAS_REAIS, _sem_exclusoes())
    assert _retido(regras, DEZ, regime) is True
    assert _retido(regras, NOV, regime) is False  # regra começa em 01/12


def test_exclusao_prestador_me_epp_so_afeta_o_simples() -> None:
    regras = _regras(_sem_exclusoes(naoAplicarPrestMeEpp=True))
    assert _retido(regras, regime=REGIME_SIMPLES) is False
    assert _retido(regras, regime=REGIME_NORMAL) is True


def test_exclusao_prestador_nao_optante_so_afeta_o_regime_normal() -> None:
    regras = _regras(_sem_exclusoes(naoAplicarPrestNaoOpt=True))
    assert _retido(regras, regime=REGIME_NORMAL) is False
    assert _retido(regras, regime=REGIME_SIMPLES) is True


def test_valor_servico_e_minimo() -> None:
    regras = _regras(_sem_exclusoes(valorServico=500))
    assert _retido(regras, valor=Decimal("499.99")) is False
    assert _retido(regras, valor=Decimal("500.00")) is True


def test_fim_de_vigencia_da_regra_e_exclusivo() -> None:
    regras = _regras(_sem_exclusoes(dataFimVigencia="2026-12-10T00:00:00"))
    assert _retido(regras, date(2026, 12, 9)) is True
    assert _retido(regras, DEZ) is False


def test_historico_do_servico_tambem_vale() -> None:
    regra = _sem_exclusoes()
    for s in regra["servicos"]:
        if s["codigoCompleto"] == "14.12.01.100":
            s["historico"] = [
                {"dataInicioVigencia": "2026-12-01T00:00:00",
                 "dataFimVigencia": "2026-12-05T00:00:00"}
            ]
    assert _retido(_regras(regra), date(2026, 12, 4)) is True
    assert _retido(_regras(regra), DEZ) is False


def test_regra_so_do_intermediario_nao_retem() -> None:
    assert _retido(_regras(_sem_exclusoes(tiposRetencao=[3]))) is False


def test_regra_sem_servicos_fica_de_fora() -> None:
    assert _retido(_regras(_sem_exclusoes(servicos=[]))) is False


def test_exclusao_de_tomador_me_epp_bloqueia() -> None:
    with pytest.raises(FiscalValidationError, match="confirme antes de emitir"):
        _retido(_regras(_sem_exclusoes(naoAplicarTomaInterMeEpp=True)))


def test_servico_sem_codigo_municipal_bloqueia() -> None:
    with pytest.raises(FiscalValidationError, match="confirme antes de emitir"):
        _retido(_regras(*REGRAS_REAIS), servico="010101")


def test_regra_malformada_bloqueia() -> None:
    regra = _sem_exclusoes()
    del regra["naoAplicarTomaInterMeEpp"]
    with pytest.raises(FiscalValidationError, match="confirme antes de emitir"):
        _retido(_regras(regra))


def test_consulta_que_falha_bloqueia_a_emissao() -> None:
    with pytest.raises(FiscalValidationError, match="confirme antes de emitir"):
        _retido(_falha)


# ── consulta real: cache e formato da resposta ─────────────────────────────────


class _Resp:
    def __init__(self, status: int, corpo) -> None:
        self.status_code, self._corpo = status, corpo

    def json(self):
        if isinstance(self._corpo, Exception):
            raise self._corpo
        return self._corpo


class _Sessao:
    def __init__(self, resp: _Resp) -> None:
        self.resp, self.urls = resp, []

    def request(self, metodo, url, **kw):
        self.urls.append((metodo, url))
        return self.resp

    def close(self) -> None:
        pass


@pytest.fixture
def config_propria(fiscal_config, certificado_ativo):
    cache.clear()
    return fiscal_config


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("ambiente", "base"),
    [
        ("homologacao", "https://adn.producaorestrita.nfse.gov.br"),
        ("producao", "https://adn.nfse.gov.br/v2"),
    ],
)
def test_emissor_le_as_regras_reais(config_propria, ambiente, base) -> None:
    config_propria.environment = ambiente
    sessao = _Sessao(_Resp(200, CORPO_REAL))
    with NfseNacionalEmissor(config_propria, session=sessao) as emissor:
        assert emissor.consultar_retencoes(MANAUS, DEZ) == REGRAS_REAIS
    assert sessao.urls == [("GET", f"{base}/parametrizacao/1302603/2026-12-01/retencoes")]


@pytest.mark.django_db
@pytest.mark.parametrize(
    "resp",
    [
        _Resp(500, CORPO_REAL),
        _Resp(200, ValueError("sem json")),
        _Resp(200, {"x": 1}),
        _Resp(200, ["61198164010394"]),
        _Resp(200, {"retencoes": {"retencoesMunicipais": None}}),
        _Resp(200, {"retencoes": {"retencoesMunicipais": ["abc"]}}),
    ],
)
def test_emissor_resposta_ilegivel_e_falha(config_propria, resp) -> None:
    with NfseNacionalEmissor(config_propria, session=_Sessao(resp)) as emissor:
        with pytest.raises(ValueError):
            emissor.consultar_retencoes(MANAUS, COMP)


@pytest.mark.django_db
def test_consulta_usa_cache_por_municipio_e_competencia(config_propria, monkeypatch) -> None:
    chamadas: list[tuple[str, date]] = []

    def _fake(self, municipio, competencia):
        chamadas.append((municipio, competencia))
        return REGRAS_REAIS

    monkeypatch.setattr(NfseNacionalEmissor, "consultar_retencoes", _fake)
    consultar = consultar_retencoes(config_propria)
    assert consultar(MANAUS, date(2026, 12, 1)) == REGRAS_REAIS
    assert consultar(MANAUS, date(2026, 12, 25)) == REGRAS_REAIS
    assert len(chamadas) == 1
    consultar(MANAUS, NOV)
    assert len(chamadas) == 2


@pytest.mark.django_db
def test_cache_separa_ambientes(config_propria, monkeypatch) -> None:
    monkeypatch.setattr(
        NfseNacionalEmissor, "consultar_retencoes", lambda self, m, c: REGRAS_REAIS
    )
    consultar_retencoes(config_propria)(MANAUS, DEZ)
    assert cache.get("nfse_retencoes:homologacao:1302603:2026-12") == REGRAS_REAIS
    assert cache.get("nfse_retencoes:producao:1302603:2026-12") is None


def test_certificado_invalido_mantem_a_propria_mensagem() -> None:
    from apps.fiscal.proprio.certificado import CertificadoInvalido

    def _cert(municipio, competencia):
        raise CertificadoInvalido("Certificado vencido.")

    with pytest.raises(CertificadoInvalido, match="vencido"):
        _retido(_cert)


@pytest.mark.django_db
def test_falha_nao_e_guardada_no_cache(config_propria, monkeypatch) -> None:
    def _quebra(self, municipio, competencia):
        raise ValueError("ilegível")

    monkeypatch.setattr(NfseNacionalEmissor, "consultar_retencoes", _quebra)
    with pytest.raises(ValueError):
        consultar_retencoes(config_propria)(MANAUS, COMP)
    monkeypatch.setattr(
        NfseNacionalEmissor, "consultar_retencoes", lambda self, m, c: REGRAS_REAIS
    )
    assert consultar_retencoes(config_propria)(MANAUS, COMP) == REGRAS_REAIS


# ── builder: tipo_retencao_iss, valor líquido, sinistro e pedido ───────────────


def _fixa_2026(monkeypatch, dia: date = COMP) -> None:
    monkeypatch.setattr(
        manaus_nfse,
        "_agora_manaus",
        lambda: datetime(dia.year, dia.month, dia.day, 9, 0, tzinfo=manaus_nfse._TZ_MANAUS),
    )


def _os_seguradora(os_particular, cnpj: str, municipio: str, sinistro: str = "99887766"):
    """OS de seguradora: destinatário = Person da seguradora (PJ); cliente = o segurado."""
    from apps.insurers.models import Insurer
    from apps.persons.models import Person, PersonAddress, PersonDocument

    seguradora = Person.objects.create(person_kind="PJ", full_name="Porto Seguro Cia")
    PersonDocument.objects.create(
        person=seguradora, doc_type="CNPJ", value=cnpj, is_primary=True
    )
    PersonAddress.objects.create(
        person=seguradora, street="Rua A", number="1", neighborhood="Centro",
        city="X", state="AM", zip_code="69000000", municipio_ibge=municipio, is_primary=True,
    )
    os_particular.insurer = Insurer.objects.create(
        name="Porto Seguro Cia de Seguros Gerais", trade_name="PORTO SEGURO", cnpj=cnpj
    )
    os_particular.customer_type = "insurer"
    os_particular.casualty_number = sinistro
    os_particular.make, os_particular.model = "FIAT", "TORO"
    os_particular.save()
    os_particular.destinatario = seguradora
    return os_particular


@pytest.mark.django_db
def test_builder_seguradora_manaus_com_regra_de_retencao_retem(
    config_propria, os_particular, monkeypatch
) -> None:
    _fixa_2026(monkeypatch, DEZ)
    config_propria.regime_tributario = 3
    config_propria.save(update_fields=["regime_tributario"])
    os = _os_seguradora(os_particular, CNPJ_TOMADOR, MANAUS)
    cache.set("nfse_retencoes:homologacao:1302603:2026-12", [*REGRAS_REAIS, _sem_exclusoes()])
    p = ManausNfseBuilder.build(os, config_propria, "ref-teste")
    assert p["tipo_retencao_iss"] == 2
    assert p["tributos"]["valor_liquido"] == "237.50"  # 250,00 - ISS 12,50
    assert p["numero_pedido"] == "99887766"
    assert p["descricao_servico"] == (
        "O.S. NR. 9801 VEÍCULO: PRP9801 - FIAT - TORO SINISTRO: 99887766 "
        "CLIENTE: CLIENTE FISCAL PROPRIO"
    )


@pytest.mark.django_db
def test_builder_seguradora_manaus_com_regras_reais_nao_retem(
    config_propria, os_particular, monkeypatch
) -> None:
    _fixa_2026(monkeypatch, DEZ)
    os = _os_seguradora(os_particular, CNPJ_TOMADOR, MANAUS)
    cache.set("nfse_retencoes:homologacao:1302603:2026-12", REGRAS_REAIS)
    p = ManausNfseBuilder.build(os, config_propria, "ref-teste")
    assert p["tipo_retencao_iss"] == 1


@pytest.mark.django_db
def test_builder_seguradora_fora_de_manaus_nao_retem(
    config_propria, os_particular, monkeypatch
) -> None:
    _fixa_2026(monkeypatch)
    os = _os_seguradora(os_particular, CNPJ_TOMADOR, SAO_PAULO)
    p = ManausNfseBuilder.build(os, config_propria, "ref-teste")
    assert p["tipo_retencao_iss"] == 1


@pytest.mark.django_db
def test_builder_consulta_falha_bloqueia(config_propria, os_particular, monkeypatch) -> None:
    _fixa_2026(monkeypatch)
    cache.clear()
    monkeypatch.setattr(NfseNacionalEmissor, "consultar_retencoes", _falha_emissor)
    os = _os_seguradora(os_particular, CNPJ_TOMADOR, MANAUS)
    with pytest.raises(FiscalValidationError, match="confirme antes de emitir"):
        ManausNfseBuilder.build(os, config_propria, "ref-teste")


def _falha_emissor(self, municipio, competencia):
    raise ValueError("ilegível")


@pytest.mark.django_db
@pytest.mark.parametrize("sinistro", ["", "XX", "[Nº]"])
def test_builder_seguradora_sem_sinistro_valido_bloqueia(
    fiscal_config, os_particular, monkeypatch, sinistro
) -> None:
    _fixa_2026(monkeypatch)
    os = _os_seguradora(os_particular, CNPJ_TOMADOR, SAO_PAULO, sinistro)
    with pytest.raises(FiscalValidationError, match="Informe o número do sinistro"):
        ManausNfseBuilder.build(os, fiscal_config, "ref-teste")


@pytest.mark.django_db
def test_builder_franquia_quando_destinatario_e_o_segurado(
    fiscal_config, os_particular, monkeypatch
) -> None:
    _fixa_2026(monkeypatch)
    os = _os_seguradora(os_particular, CNPJ_TOMADOR, SAO_PAULO)
    os.destinatario = os.customer
    p = ManausNfseBuilder.build(os, fiscal_config, "ref-teste")
    assert p["descricao_servico"].startswith("FRANQUIA REF. SINISTRO 99887766 PORTO SEGURO")
    assert p["numero_pedido"] == "99887766"


@pytest.mark.django_db
def test_builder_particular_sem_pedido(fiscal_config, os_particular, monkeypatch) -> None:
    _fixa_2026(monkeypatch)
    p = ManausNfseBuilder.build(os_particular, fiscal_config, "ref-teste")
    assert "numero_pedido" not in p
    assert p["descricao_servico"] == (
        "O.S. NR. 9801 VEÍCULO: PRP9801 CLIENTE: CLIENTE FISCAL PROPRIO"
    )


@pytest.mark.django_db
def test_pedido_vai_na_dps(
    fiscal_config, config_propria, os_particular, monkeypatch
) -> None:
    from apps.fiscal.proprio.dps import montar_dps
    _fixa_2026(monkeypatch)
    os = _os_seguradora(os_particular, CNPJ_TOMADOR, SAO_PAULO)
    payload = ManausNfseBuilder.build(os, config_propria, "ref-teste")
    dps = montar_dps(payload, "homologacao")
    assert dps.validate_xml() == []
    assert dps.infDPS.serv.infoCompl.xPed == "99887766"
    assert "numero_pedido" in payload
