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
        manual_reason="teste"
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

    doc = FiscalDocument(status="authorized", key="")
    FiscalService._apply_focus_data(doc, {"chave_nfse": CHAVE, "numero_nfse": "77"})
    assert doc.key == CHAVE
    assert _FOCUS_STATUS_MAP["pendente"] == "pending"
