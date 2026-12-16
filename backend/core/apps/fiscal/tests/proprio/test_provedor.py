"""Escolha do provedor de NFS-e por emissor (Focus ou emissão própria) no FiscalService."""
from typing import Any

import pytest

from apps.fiscal.clients.focus_nfe_client import FocusNFeClient, FocusResponse
from apps.fiscal.models import FiscalConfigModel, FiscalDocument, FiscalEvent
from apps.fiscal.proprio.nfse_nacional import NfseNacionalEmissor
from apps.fiscal.services.fiscal_service import FiscalService

CHAVE = "13026032" + "2" * 42  # 50 dígitos


def _autorizada() -> FocusResponse:
    return FocusResponse(
        status_code=201,
        data={
            "status": "autorizado",
            "chave_nfse": CHAVE,
            "numero_nfse": "77",
            "caminho_xml_nota_fiscal": "fiscal-proprio/x.xml",
        },
        duration_ms=5,
    )


@pytest.fixture
def agendadas(monkeypatch) -> list[Any]:
    """Captura os agendamentos de ``poll_fiscal_document``."""
    from apps.fiscal import tasks

    chamadas: list[Any] = []
    monkeypatch.setattr(
        tasks.poll_fiscal_document,
        "apply_async",
        lambda *a, **kw: chamadas.append((a, kw)),
    )
    return chamadas


@pytest.fixture
def config_propria(fiscal_config, certificado_ativo):
    fiscal_config.provedor_nfse = "proprio"
    fiscal_config.save(update_fields=["provedor_nfse"])
    return fiscal_config


@pytest.mark.django_db
def test_padrao_continua_focus(fiscal_config):
    assert fiscal_config.provedor_nfse == "focus"
    with FiscalService._make_nfse_client(fiscal_config) as client:
        assert isinstance(client, FocusNFeClient)


@pytest.mark.django_db
def test_proprio_usa_emissor_nacional(config_propria):
    with FiscalService._make_nfse_client(config_propria) as client:
        assert isinstance(client, NfseNacionalEmissor)


@pytest.mark.django_db
def test_emit_nfse_proprio_autoriza_e_guarda_chave_50(
    config_propria, os_particular, monkeypatch, agendadas
):
    monkeypatch.setattr(NfseNacionalEmissor, "emit_nfse", lambda self, ref, p: _autorizada())
    doc = FiscalService.emit_nfse(os_particular, config=config_propria)
    assert doc.status == "authorized"
    assert doc.provedor == "proprio"
    assert len(doc.key) == 50
    assert doc.key == CHAVE
    tipos = set(doc.events.values_list("event_type", flat=True))
    assert tipos == {FiscalEvent.EventType.EMIT_REQUEST, FiscalEvent.EventType.EMIT_RESPONSE}
    assert doc.events.count() == 2
    assert agendadas == []


@pytest.mark.django_db
@pytest.mark.parametrize(
    "dados",
    [
        {"erros": [{"codigo": "TIMEOUT", "mensagem": "x"}]},
        {"status": "pendente", "chave_nfse": CHAVE, "erros": [{"codigo": "TIMEOUT"}]},
    ],
)
def test_503_do_emissor_mantem_pendente_e_nao_reaproveita_numero(
    config_propria, os_particular, monkeypatch, agendadas, dados
):
    monkeypatch.setattr(
        NfseNacionalEmissor,
        "emit_nfse",
        lambda self, ref, p: FocusResponse(status_code=503, data=dados, duration_ms=1),
    )
    doc = FiscalService.emit_nfse(os_particular, config=config_propria)
    config_propria.refresh_from_db()
    assert FiscalDocument.objects.count() == 1
    assert doc.status == "pending"
    assert doc.key == (CHAVE if dados.get("chave_nfse") else "")
    assert config_propria.seq_nfse == 2
    assert len(agendadas) == 1
    assert doc.events.filter(event_type=FiscalEvent.EventType.EMIT_RESPONSE).count() == 1

    from apps.fiscal.services.ref_generator import next_fiscal_ref

    _ref, seq = next_fiscal_ref(config_propria, "NFSE")
    assert seq == 2


@pytest.mark.django_db
def test_focus_continua_levantando_503(fiscal_config, os_particular, monkeypatch, agendadas):
    from apps.fiscal.exceptions import FocusServerError

    monkeypatch.setattr(
        FocusNFeClient,
        "emit_nfse",
        lambda self, ref, p: FocusResponse(status_code=503, data={}, duration_ms=1),
    )
    with pytest.raises(FocusServerError):
        FiscalService.emit_nfse(os_particular, config=fiscal_config)


@pytest.mark.django_db
def test_consulta_usa_emissor_do_documento(
    config_propria, certificado_ativo, monkeypatch
):
    outra = FiscalConfigModel.objects.create(
        cnpj="98765432000110",
        razao_social="Outra Ltda",
        inscricao_municipal="999",
        regime_tributario=1,
        environment="homologacao",
        provedor_nfse="proprio",
        is_active=True,
    )
    doc = FiscalDocument.objects.create(
        document_type="nfse", status="pending", ref="ref-outra", config=outra,
        manual_reason="teste", provedor="proprio"
    )
    recebidos: list[FiscalConfigModel] = []

    def fake_init(self, config, session=None):
        recebidos.append(config)
        self._session = None
        self._pem_paths = []

    monkeypatch.setattr(NfseNacionalEmissor, "__init__", fake_init)
    monkeypatch.setattr(
        NfseNacionalEmissor,
        "consult_nfse",
        lambda self, ref: FocusResponse(status_code=404, data={}, duration_ms=1),
    )
    FiscalService.consult(doc)
    assert recebidos == [outra]


@pytest.mark.django_db
def test_nfe_continua_na_focus(config_propria, monkeypatch):
    usados: list[str] = []
    monkeypatch.setattr(
        NfseNacionalEmissor, "__init__", lambda *a, **k: usados.append("proprio")
    )
    doc = FiscalDocument.objects.create(
        document_type="nfe", status="pending", ref="ref-nfe", config=config_propria,
        manual_reason="teste"
    )
    monkeypatch.setattr(
        FocusNFeClient,
        "consult_nfe",
        lambda self, ref: usados.append("focus")
        or FocusResponse(status_code=404, data={}, duration_ms=1),
    )
    FiscalService.consult(doc)
    assert usados == ["focus"]


@pytest.mark.django_db
def test_apply_focus_data_chave_50_sem_corte_e_pendente_mapeado():
    from apps.fiscal.services.fiscal_service import _FOCUS_STATUS_MAP

    doc = FiscalDocument(status="authorized", key="", provedor="proprio")
    FiscalService._apply_focus_data(doc, {"chave_nfse": CHAVE, "numero_nfse": "77"})
    assert doc.key == CHAVE
    assert _FOCUS_STATUS_MAP["pendente"] == "pending"


def _autorizado_focus(config, ref="ref-focus"):
    return FiscalDocument.objects.create(
        document_type="nfse", status="authorized", ref=ref, config=config,
        manual_reason="teste", key="77",
    )


@pytest.mark.django_db
def test_doc_emitido_na_focus_segue_na_focus_apos_troca_de_provedor(
    config_propria, monkeypatch
):
    doc = _autorizado_focus(config_propria)
    assert doc.provedor == "focus"
    chamadas: list[str] = []
    monkeypatch.setattr(
        NfseNacionalEmissor, "__init__", lambda *a, **k: chamadas.append("proprio")
    )
    monkeypatch.setattr(
        FocusNFeClient,
        "consult_nfse",
        lambda self, ref: chamadas.append("focus-consulta")
        or FocusResponse(status_code=200, data={"status": "autorizado"}, duration_ms=1),
    )
    monkeypatch.setattr(
        FocusNFeClient,
        "cancel_nfse",
        lambda self, ref, j: chamadas.append("focus-cancela")
        or FocusResponse(status_code=200, data={"status": "cancelado"}, duration_ms=1),
    )
    FiscalService.consult(doc)
    FiscalService.cancel(doc, "Cancelamento de teste com justificativa")
    assert chamadas == ["focus-consulta", "focus-cancela"]


@pytest.mark.django_db
def test_cancel_com_dois_emissores_usa_config_do_documento(config_propria, monkeypatch):
    outra = FiscalConfigModel.objects.create(
        cnpj="98765432000110", razao_social="Outra Ltda", inscricao_municipal="9",
        regime_tributario=1, provedor_nfse="proprio", is_active=True,
    )
    doc = FiscalDocument.objects.create(
        document_type="nfse", status="authorized", ref="ref-o", config=outra,
        manual_reason="teste", key=CHAVE, provedor="proprio",
    )
    recebidos: list[FiscalConfigModel] = []

    def fake_init(self, config, session=None):
        recebidos.append(config)
        self._session = None
        self._pem_paths = []

    monkeypatch.setattr(NfseNacionalEmissor, "__init__", fake_init)
    monkeypatch.setattr(
        NfseNacionalEmissor,
        "cancel_nfse",
        lambda self, ref, j: FocusResponse(
            status_code=200, data={"status": "cancelado"}, duration_ms=1
        ),
    )
    FiscalService.cancel(doc, "Cancelamento de teste com justificativa")
    assert recebidos == [outra]
    assert doc.status == "cancelled"


def _outra_nota() -> FocusResponse:
    return FocusResponse(
        status_code=409,
        data={"erros": [{"codigo": "DPS_DE_OUTRA_NOTA", "mensagem": "Emita de novo."}]},
        duration_ms=1,
    )


@pytest.mark.django_db
def test_409_dps_de_outra_nota_grava_rejeitado_e_queima_numero(
    config_propria, os_particular, monkeypatch, agendadas
):
    monkeypatch.setattr(NfseNacionalEmissor, "emit_nfse", lambda self, ref, p: _outra_nota())
    doc = FiscalService.emit_nfse(os_particular, config=config_propria)
    config_propria.refresh_from_db()
    assert FiscalDocument.objects.count() == 1
    assert doc.status == "rejected"
    assert doc.mensagem_sefaz == "Emita de novo."
    assert config_propria.seq_nfse == 2
    assert doc.events.filter(event_type=FiscalEvent.EventType.EMIT_RESPONSE).count() == 1
    assert agendadas == []

    from apps.fiscal.services.ref_generator import next_fiscal_ref

    assert next_fiscal_ref(config_propria, "NFSE")[1] == 2


@pytest.mark.django_db
def test_consult_409_dps_de_outra_nota_rejeita(config_propria, monkeypatch):
    doc = FiscalDocument.objects.create(
        document_type="nfse", status="pending", ref="ref-p", config=config_propria,
        manual_reason="teste", provedor="proprio",
    )
    monkeypatch.setattr(NfseNacionalEmissor, "consult_nfse", lambda self, ref: _outra_nota())
    FiscalService.consult(doc)
    doc.refresh_from_db()
    assert doc.status == "rejected"
    assert doc.mensagem_sefaz == "Emita de novo."
    assert doc.events.filter(event_type=FiscalEvent.EventType.CONSULT).count() == 1


@pytest.mark.django_db
def test_consult_4xx_rejeitado_do_emissor_rejeita_sem_levantar(config_propria, monkeypatch):
    doc = FiscalDocument.objects.create(
        document_type="nfse", status="pending", ref="ref-r", config=config_propria,
        manual_reason="teste", provedor="proprio",
    )
    monkeypatch.setattr(
        NfseNacionalEmissor,
        "consult_nfse",
        lambda self, ref: FocusResponse(
            status_code=400,
            data={"status": "erro_autorizacao", "erros": [{"codigo": "E1", "mensagem": "Nao"}]},
            duration_ms=1,
        ),
    )
    FiscalService.consult(doc)
    doc.refresh_from_db()
    assert doc.status == "rejected"
    assert doc.mensagem_sefaz == "Nao"
    assert doc.events.filter(event_type=FiscalEvent.EventType.CONSULT).count() == 1


@pytest.mark.django_db
def test_consult_nao_rejeita_documento_autorizado(config_propria, monkeypatch):
    doc = FiscalDocument.objects.create(
        document_type="nfse", status="authorized", ref="ref-a", config=config_propria,
        manual_reason="teste", provedor="proprio", key=CHAVE,
    )
    monkeypatch.setattr(NfseNacionalEmissor, "consult_nfse", lambda self, ref: _outra_nota())
    from apps.fiscal.exceptions import FocusConflict

    with pytest.raises(FocusConflict):
        FiscalService.consult(doc)
    doc.refresh_from_db()
    assert doc.status == "authorized"


@pytest.mark.django_db
def test_erro_400_do_proprio_continua_levantando(
    config_propria, os_particular, monkeypatch, agendadas
):
    from apps.fiscal.exceptions import FocusValidationError

    monkeypatch.setattr(
        NfseNacionalEmissor,
        "emit_nfse",
        lambda self, ref, p: FocusResponse(
            status_code=400, data={"erros": [{"codigo": "XSD", "mensagem": "x"}]}, duration_ms=1
        ),
    )
    with pytest.raises(FocusValidationError):
        FiscalService.emit_nfse(os_particular, config=config_propria)


@pytest.mark.django_db
def test_emit_manual_503_mantem_pendente(config_propria, monkeypatch, agendadas):
    from apps.persons.models import Person, PersonAddress, PersonDocument

    pessoa = Person.objects.create(person_kind="PF", full_name="Cliente Manual")
    PersonDocument.objects.create(
        person=pessoa, doc_type="CPF", value="12345678909", is_primary=True
    )
    PersonAddress.objects.create(
        person=pessoa, street="Av. Djalma Batista", number="1661", neighborhood="Chapada",
        city="Manaus", state="AM", zip_code="69050010", municipio_ibge="1302603",
        is_primary=True,
    )
    monkeypatch.setattr(
        NfseNacionalEmissor,
        "emit_nfse",
        lambda self, ref, p: FocusResponse(
            status_code=503, data={"erros": [{"codigo": "TIMEOUT"}]}, duration_ms=1
        ),
    )
    doc = FiscalService.emit_manual_nfse(
        {
            "destinatario_id": str(pessoa.pk),
            "manual_reason": "teste",
            "discriminacao": "Serviço",
            "itens": [
                {"descricao": "Serviço", "quantidade": 1, "valor_unitario": "100.00"}
            ],
        },
        user=None,
        config=config_propria,
    )
    config_propria.refresh_from_db()
    assert doc.status == "pending"
    assert doc.provedor == "proprio"
    assert config_propria.seq_nfse == 2
    assert len(agendadas) == 1


# Chaves do payload enviado à Focus em fb4d688a (antes dos tributos da emissão própria).
_CHAVES_FOCUS = {
    "data_emissao", "serie_dps", "numero_dps", "data_competencia", "cnpj_prestador",
    "inscricao_municipal_prestador", "codigo_municipio_emissora",
    "codigo_municipio_prestacao", "codigo_opcao_simples_nacional",
    "regime_especial_tributacao", "razao_social_tomador", "logradouro_tomador",
    "numero_tomador", "bairro_tomador", "codigo_municipio_tomador", "uf_tomador",
    "cep_tomador", "codigo_tributacao_nacional_iss", "codigo_nbs", "descricao_servico",
    "valor_servico", "tributacao_iss", "tipo_retencao_iss", "cpf_tomador",
}


def _fixa_2026(monkeypatch) -> None:
    from datetime import datetime

    from apps.fiscal.services import manaus_nfse

    monkeypatch.setattr(
        manaus_nfse,
        "_agora_manaus",
        lambda: datetime(2026, 6, 10, 9, 0, tzinfo=manaus_nfse._TZ_MANAUS),
    )


@pytest.mark.django_db
@pytest.mark.parametrize("regime", [1, 3])
def test_focus_nao_recebe_nem_guarda_tributos(
    fiscal_config, os_particular, monkeypatch, regime
):
    _fixa_2026(monkeypatch)
    fiscal_config.regime_tributario = regime
    fiscal_config.save(update_fields=["regime_tributario"])
    enviados: list[dict] = []

    def _emit(self, ref, payload):
        enviados.append(payload)
        return _autorizada()

    monkeypatch.setattr(FocusNFeClient, "emit_nfse", _emit)
    doc = FiscalService.emit_nfse(os_particular, config=fiscal_config)
    assert set(enviados[0]) == _CHAVES_FOCUS
    assert "tributos" not in doc.payload_enviado


@pytest.mark.django_db
def test_proprio_recebe_tributos_e_reenvio_reconstroi_dps(
    config_propria, os_particular, monkeypatch, agendadas
):
    from apps.fiscal.proprio.dps import montar_dps

    _fixa_2026(monkeypatch)
    config_propria.regime_tributario = 3
    config_propria.save(update_fields=["regime_tributario"])
    enviados: list[dict] = []

    def _emit(self, ref, payload):
        enviados.append(payload)
        return _autorizada()

    monkeypatch.setattr(NfseNacionalEmissor, "emit_nfse", _emit)
    doc = FiscalService.emit_nfse(os_particular, config=config_propria)
    assert "tributos" in enviados[0]
    dps = montar_dps(doc.payload_enviado, "homologacao")
    assert dps.validate_xml() == []
    assert dps.infDPS.IBSCBS.cIndOp == "050101"


def _fixa_2027(monkeypatch) -> None:
    from datetime import datetime

    from apps.fiscal.services import manaus_nfse

    monkeypatch.setattr(
        manaus_nfse,
        "_agora_manaus",
        lambda: datetime(2027, 1, 5, 9, 0, tzinfo=manaus_nfse._TZ_MANAUS),
    )


@pytest.mark.django_db
def test_regime_normal_em_2027_vira_erro_de_dados_sem_documento(
    config_propria, os_particular, monkeypatch
):
    from apps.fiscal.exceptions import NfseBuilderError

    _fixa_2027(monkeypatch)
    config_propria.regime_tributario = 3
    config_propria.save(update_fields=["regime_tributario"])
    with pytest.raises(NfseBuilderError, match="Regras de 2027 ainda não confirmadas"):
        FiscalService.emit_nfse(os_particular, config=config_propria)
    assert FiscalDocument.objects.count() == 0


@pytest.mark.django_db
def test_focus_regime_normal_em_2027_emite_normalmente(
    fiscal_config, os_particular, monkeypatch
):
    _fixa_2027(monkeypatch)
    fiscal_config.regime_tributario = 3
    fiscal_config.save(update_fields=["regime_tributario"])
    monkeypatch.setattr(FocusNFeClient, "emit_nfse", lambda self, ref, payload: _autorizada())
    doc = FiscalService.emit_nfse(os_particular, config=fiscal_config)
    assert doc.provedor == "focus"


@pytest.mark.django_db
def test_focus_chave_nfse_nao_toca_a_key_do_jeito_novo():
    doc = FiscalDocument(status="authorized", key="", provedor="focus")
    FiscalService._apply_focus_data(doc, {"chave_nfse": "NFS" + "1" * 50, "numero_nfse": "77"})
    assert doc.key == "77"
