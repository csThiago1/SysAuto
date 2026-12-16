"""Retenção do ISS (skill dscar-nfse-emissao, seção 5) e ligação no builder."""
from datetime import date, datetime

import pytest
from django.core.cache import cache

from apps.fiscal.exceptions import FiscalValidationError
from apps.fiscal.proprio import nfse_nacional
from apps.fiscal.proprio.nfse_nacional import NfseNacionalEmissor
from apps.fiscal.proprio.retencao_iss import consultar_retencoes, iss_retido
from apps.fiscal.services import manaus_nfse
from apps.fiscal.services.manaus_nfse import ManausNfseBuilder

COMP = date(2026, 6, 10)
CNPJ_NA_LISTA = "61198164010394"
MANAUS, SAO_PAULO = "1302603", "3550308"


def _lista(*cnpjs: str):
    return lambda municipio, competencia: set(cnpjs)


def _falha(municipio, competencia):
    raise RuntimeError("API fora do ar")


def test_cpf_nao_retem() -> None:
    assert iss_retido("123.456.789-09", MANAUS, COMP, _falha) is False


def test_pj_fora_de_manaus_nao_retem_sem_consultar() -> None:
    assert iss_retido(CNPJ_NA_LISTA, SAO_PAULO, COMP, _falha) is False


def test_pj_em_manaus_na_lista_retem() -> None:
    assert iss_retido("61.198.164/0103-94", MANAUS, COMP, _lista(CNPJ_NA_LISTA)) is True


def test_pj_em_manaus_fora_da_lista_nao_retem() -> None:
    assert iss_retido("11222333000181", MANAUS, COMP, _lista(CNPJ_NA_LISTA)) is False


def test_consulta_que_falha_bloqueia_a_emissao() -> None:
    with pytest.raises(FiscalValidationError, match="confirme antes de emitir"):
        iss_retido(CNPJ_NA_LISTA, MANAUS, COMP, _falha)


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
    fiscal_config.provedor_nfse = "proprio"
    fiscal_config.save(update_fields=["provedor_nfse"])
    return fiscal_config


@pytest.mark.django_db
@pytest.mark.parametrize(
    "corpo",
    [
        ["61.198.164/0103-94"],
        [{"cnpj": CNPJ_NA_LISTA}],
        [{"CNPJ": CNPJ_NA_LISTA}],
        {"retencoes": [{"cnpj": CNPJ_NA_LISTA}]},
    ],
)
def test_emissor_le_os_formatos_da_resposta(config_propria, corpo) -> None:
    sessao = _Sessao(_Resp(200, corpo))
    with NfseNacionalEmissor(config_propria, session=sessao) as emissor:
        assert emissor.consultar_retencoes(MANAUS, COMP) == {CNPJ_NA_LISTA}
    metodo, url = sessao.urls[0]
    assert metodo == "GET"
    assert url.endswith("/parametrizacao/1302603/2026-06-01/retencoes")


@pytest.mark.django_db
@pytest.mark.parametrize(
    "resp",
    [
        _Resp(500, []),
        _Resp(200, ValueError("sem json")),
        _Resp(200, {"x": 1}),
        _Resp(200, [{"outro": 1}]),
        _Resp(200, ["abc"]),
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
        return {CNPJ_NA_LISTA}

    monkeypatch.setattr(NfseNacionalEmissor, "consultar_retencoes", _fake)
    consultar = consultar_retencoes(config_propria)
    assert consultar(MANAUS, date(2026, 6, 10)) == {CNPJ_NA_LISTA}
    assert consultar(MANAUS, date(2026, 6, 25)) == {CNPJ_NA_LISTA}
    assert len(chamadas) == 1
    consultar(MANAUS, date(2026, 7, 1))
    assert len(chamadas) == 2


@pytest.mark.django_db
def test_cache_separa_ambientes(config_propria, monkeypatch) -> None:
    monkeypatch.setattr(
        NfseNacionalEmissor, "consultar_retencoes", lambda self, m, c: {CNPJ_NA_LISTA}
    )
    consultar_retencoes(config_propria)(MANAUS, COMP)
    assert cache.get("nfse_retencoes:homologacao:1302603:2026-06") == [CNPJ_NA_LISTA]
    assert cache.get("nfse_retencoes:producao:1302603:2026-06") is None


def test_certificado_invalido_mantem_a_propria_mensagem() -> None:
    from apps.fiscal.proprio.certificado import CertificadoInvalido

    def _cert(municipio, competencia):
        raise CertificadoInvalido("Certificado vencido.")

    with pytest.raises(CertificadoInvalido, match="vencido"):
        iss_retido(CNPJ_NA_LISTA, MANAUS, COMP, _cert)


@pytest.mark.django_db
def test_falha_nao_e_guardada_no_cache(config_propria, monkeypatch) -> None:
    def _quebra(self, municipio, competencia):
        raise ValueError("ilegível")

    monkeypatch.setattr(NfseNacionalEmissor, "consultar_retencoes", _quebra)
    with pytest.raises(ValueError):
        consultar_retencoes(config_propria)(MANAUS, COMP)
    monkeypatch.setattr(
        NfseNacionalEmissor, "consultar_retencoes", lambda self, m, c: {CNPJ_NA_LISTA}
    )
    assert consultar_retencoes(config_propria)(MANAUS, COMP) == {CNPJ_NA_LISTA}


# ── builder: tipo_retencao_iss, valor líquido, sinistro e pedido ───────────────


def _fixa_2026(monkeypatch) -> None:
    monkeypatch.setattr(
        manaus_nfse,
        "_agora_manaus",
        lambda: datetime(2026, 6, 10, 9, 0, tzinfo=manaus_nfse._TZ_MANAUS),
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
def test_builder_seguradora_manaus_na_lista_retem(
    config_propria, os_particular, monkeypatch
) -> None:
    _fixa_2026(monkeypatch)
    config_propria.regime_tributario = 3
    config_propria.save(update_fields=["regime_tributario"])
    os = _os_seguradora(os_particular, CNPJ_NA_LISTA, MANAUS)
    cache.set("nfse_retencoes:homologacao:1302603:2026-06", [CNPJ_NA_LISTA])
    p = ManausNfseBuilder.build(os, config_propria, "ref-teste")
    assert p["tipo_retencao_iss"] == 2
    assert p["tributos"]["valor_liquido"] == "237.50"  # 250,00 - ISS 12,50
    assert p["numero_pedido"] == "99887766"
    assert p["descricao_servico"] == (
        "O.S. NR. 9801 VEÍCULO: PRP9801 - FIAT - TORO SINISTRO: 99887766 "
        "CLIENTE: CLIENTE FISCAL PROPRIO"
    )


@pytest.mark.django_db
def test_builder_seguradora_fora_de_manaus_nao_retem(
    config_propria, os_particular, monkeypatch
) -> None:
    _fixa_2026(monkeypatch)
    os = _os_seguradora(os_particular, CNPJ_NA_LISTA, SAO_PAULO)
    p = ManausNfseBuilder.build(os, config_propria, "ref-teste")
    assert p["tipo_retencao_iss"] == 1


@pytest.mark.django_db
def test_builder_consulta_falha_bloqueia(config_propria, os_particular, monkeypatch) -> None:
    _fixa_2026(monkeypatch)
    cache.clear()
    monkeypatch.setattr(NfseNacionalEmissor, "consultar_retencoes", _falha_emissor)
    os = _os_seguradora(os_particular, CNPJ_NA_LISTA, MANAUS)
    with pytest.raises(FiscalValidationError, match="confirme antes de emitir"):
        ManausNfseBuilder.build(os, config_propria, "ref-teste")


def _falha_emissor(self, municipio, competencia):
    raise ValueError("ilegível")


@pytest.mark.django_db
def test_builder_focus_nao_consulta_nem_retem(fiscal_config, os_particular, monkeypatch) -> None:
    _fixa_2026(monkeypatch)
    monkeypatch.setattr(NfseNacionalEmissor, "consultar_retencoes", _falha_emissor)
    os = _os_seguradora(os_particular, CNPJ_NA_LISTA, MANAUS)
    assert fiscal_config.provedor_nfse == "focus"
    assert ManausNfseBuilder.build(os, fiscal_config, "ref-teste")["tipo_retencao_iss"] == 1


@pytest.mark.django_db
@pytest.mark.parametrize("sinistro", ["", "XX", "[Nº]"])
def test_builder_seguradora_sem_sinistro_valido_bloqueia(
    fiscal_config, os_particular, monkeypatch, sinistro
) -> None:
    _fixa_2026(monkeypatch)
    os = _os_seguradora(os_particular, CNPJ_NA_LISTA, SAO_PAULO, sinistro)
    with pytest.raises(FiscalValidationError, match="Informe o número do sinistro"):
        ManausNfseBuilder.build(os, fiscal_config, "ref-teste")


@pytest.mark.django_db
def test_builder_franquia_quando_destinatario_e_o_segurado(
    fiscal_config, os_particular, monkeypatch
) -> None:
    _fixa_2026(monkeypatch)
    os = _os_seguradora(os_particular, CNPJ_NA_LISTA, SAO_PAULO)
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
def test_pedido_vai_na_dps_e_nao_na_focus(
    fiscal_config, config_propria, os_particular, monkeypatch
) -> None:
    from apps.fiscal.proprio.dps import montar_dps
    from apps.fiscal.services.fiscal_service import FiscalService

    _fixa_2026(monkeypatch)
    os = _os_seguradora(os_particular, CNPJ_NA_LISTA, SAO_PAULO)
    payload = ManausNfseBuilder.build(os, config_propria, "ref-teste")
    dps = montar_dps(payload, "homologacao")
    assert dps.validate_xml() == []
    assert dps.infDPS.serv.infoCompl.xPed == "99887766"
    assert "numero_pedido" in FiscalService._payload_nfse_para(config_propria, payload)
    focus = FiscalService._payload_nfse_para(
        type("C", (), {"provedor_nfse": "focus"})(), payload
    )
    assert "numero_pedido" not in focus and "tributos" not in focus
