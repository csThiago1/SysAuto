"""
Testes T8: Celery task poll_fiscal_document(document_id, tenant_schema).
"""

import uuid

import pytest
import respx
from celery.exceptions import Retry
from httpx import Response

NFSE_CONSULTA = r".*/v2/nfsen/.*"


@pytest.fixture
def fiscal_doc_processing(fiscal_document):
    """FiscalDocument pendente (aguardando polling)."""
    fiscal_document.status = "pending"
    fiscal_document.save(update_fields=["status"])
    return fiscal_document


@respx.mock
def test_poll_skips_terminal_states(fiscal_document, tenant):
    """poll_fiscal_document deve retornar skip se o status já é terminal."""
    from apps.fiscal.tasks import poll_fiscal_document

    fiscal_document.status = "authorized"
    fiscal_document.save(update_fields=["status"])

    result = poll_fiscal_document(str(fiscal_document.pk), tenant.schema_name)

    assert result["skipped"] is True
    assert result["status"] == "authorized"


@respx.mock
def test_poll_returns_error_for_unknown_document(tenant):
    """poll_fiscal_document deve retornar erro para documento inexistente."""
    from apps.fiscal.tasks import poll_fiscal_document

    fake_id = str(uuid.uuid4())
    result = poll_fiscal_document(fake_id, tenant.schema_name)

    assert result["error"] == "not_found"


@respx.mock
def test_poll_creates_fiscal_event_and_retries_while_pending(fiscal_doc_processing, tenant):
    """Consulta grava FiscalEvent CONSULT; ainda processando, a task pede nova tentativa."""
    from apps.fiscal.models import FiscalEvent
    from apps.fiscal.tasks import poll_fiscal_document

    respx.get(url__regex=NFSE_CONSULTA).mock(
        return_value=Response(200, json={"status": "processando_autorizacao"})
    )

    with pytest.raises(Retry):
        poll_fiscal_document(str(fiscal_doc_processing.pk), tenant.schema_name)

    assert FiscalEvent.objects.filter(
        document=fiscal_doc_processing, event_type="CONSULT"
    ).exists()


@respx.mock
def test_poll_updates_status_to_authorized(fiscal_doc_processing, tenant):
    """poll_fiscal_document deve atualizar o status para authorized."""
    from apps.fiscal.tasks import poll_fiscal_document

    respx.get(url__regex=NFSE_CONSULTA).mock(
        return_value=Response(
            200,
            json={"status": "autorizado", "numero": "42", "codigo_verificacao": "ABCD1234"},
        )
    )

    result = poll_fiscal_document(str(fiscal_doc_processing.pk), tenant.schema_name)

    fiscal_doc_processing.refresh_from_db()
    assert fiscal_doc_processing.status == "authorized"
    assert result == {"document_id": str(fiscal_doc_processing.pk), "status": "authorized"}


def test_focus_status_map():
    """_FOCUS_STATUS_MAP (substituiu o _map_focus_status da task) mapeia os status da Focus."""
    from apps.fiscal.services.fiscal_service import _FOCUS_STATUS_MAP

    assert _FOCUS_STATUS_MAP["autorizado"] == "authorized"
    assert _FOCUS_STATUS_MAP["autorizado_fora_horario"] == "authorized"
    assert _FOCUS_STATUS_MAP["processando_autorizacao"] == "pending"
    assert "status_desconhecido" not in _FOCUS_STATUS_MAP
