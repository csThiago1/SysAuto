"""
Testes T8: Celery task poll_fiscal_document(document_id, tenant_schema).
"""

import uuid

import pytest
from celery.exceptions import Retry

from apps.fiscal.proprio.nfse_nacional import RespostaEmissor
from apps.fiscal.services.fiscal_service import FiscalService


class _EmissorFalso:
    """Emissor que devolve uma resposta fixa à consulta."""

    def __init__(self, data: dict) -> None:
        self._data = data

    def __enter__(self) -> "_EmissorFalso":
        return self

    def __exit__(self, *_exc: object) -> bool:
        return False

    def consult_nfse(self, _ref: str) -> RespostaEmissor:
        return RespostaEmissor(status_code=200, data=self._data, duration_ms=1)


def _consulta_devolve(monkeypatch, data: dict) -> None:
    monkeypatch.setattr(
        FiscalService, "_make_nfse_client", staticmethod(lambda _c: _EmissorFalso(data))
    )


@pytest.fixture
def fiscal_doc_processing(fiscal_document):
    """FiscalDocument pendente (aguardando polling)."""
    fiscal_document.status = "pending"
    fiscal_document.save(update_fields=["status"])
    return fiscal_document


def test_poll_skips_terminal_states(fiscal_document, tenant):
    """poll_fiscal_document deve retornar skip se o status já é terminal."""
    from apps.fiscal.tasks import poll_fiscal_document

    fiscal_document.status = "authorized"
    fiscal_document.save(update_fields=["status"])

    result = poll_fiscal_document(str(fiscal_document.pk), tenant.schema_name)

    assert result["skipped"] is True
    assert result["status"] == "authorized"


def test_poll_returns_error_for_unknown_document(tenant):
    """poll_fiscal_document deve retornar erro para documento inexistente."""
    from apps.fiscal.tasks import poll_fiscal_document

    fake_id = str(uuid.uuid4())
    result = poll_fiscal_document(fake_id, tenant.schema_name)

    assert result["error"] == "not_found"


def test_poll_creates_fiscal_event_and_retries_while_pending(
    fiscal_doc_processing, tenant, monkeypatch
):
    """Consulta grava FiscalEvent CONSULT; ainda processando, a task pede nova tentativa."""
    from apps.fiscal.models import FiscalEvent
    from apps.fiscal.tasks import poll_fiscal_document

    _consulta_devolve(monkeypatch, {"status": "processando_autorizacao"})

    with pytest.raises(Retry):
        poll_fiscal_document(str(fiscal_doc_processing.pk), tenant.schema_name)

    assert FiscalEvent.objects.filter(
        document=fiscal_doc_processing, event_type="CONSULT"
    ).exists()


def test_poll_updates_status_to_authorized(fiscal_doc_processing, tenant, monkeypatch):
    """poll_fiscal_document deve atualizar o status para authorized."""
    from apps.fiscal.tasks import poll_fiscal_document

    _consulta_devolve(
        monkeypatch,
        {"status": "autorizado", "numero": "42", "codigo_verificacao": "ABCD1234"},
    )

    result = poll_fiscal_document(str(fiscal_doc_processing.pk), tenant.schema_name)

    fiscal_doc_processing.refresh_from_db()
    assert fiscal_doc_processing.status == "authorized"
    assert result == {"document_id": str(fiscal_doc_processing.pk), "status": "authorized"}


def test_status_map():
    """_STATUS_MAP mapeia os status da resposta do emissor."""
    from apps.fiscal.services.fiscal_service import _STATUS_MAP

    assert _STATUS_MAP["autorizado"] == "authorized"
    assert _STATUS_MAP["autorizado_fora_horario"] == "authorized"
    assert _STATUS_MAP["processando_autorizacao"] == "pending"
    assert "status_desconhecido" not in _STATUS_MAP
