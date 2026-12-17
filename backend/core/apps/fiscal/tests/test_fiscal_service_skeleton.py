"""
Testes T7: FiscalService skeleton + _raise_for_http().
"""

import pytest

from apps.fiscal.proprio.nfse_nacional import RespostaEmissor
from apps.fiscal.exceptions import (
    EmissorAuthError,
    EmissorConflict,
    EmissorNotFoundError,
    EmissorRateLimitError,
    EmissorServerError,
    EmissorValidationError,
)
from apps.fiscal.services.fiscal_service import FiscalService


def make_response(status_code: int, data: dict | None = None) -> RespostaEmissor:
    """Helper para criar RespostaEmissor de teste."""
    return RespostaEmissor(
        status_code=status_code,
        data=data or {"error": "test"},
        duration_ms=10,
        raw_text="",
        headers={},
    )


# ─── _raise_for_http ──────────────────────────────────────────────────────────


def test_raise_for_http_200_does_not_raise():
    """2xx não deve levantar exceção."""
    for code in (200, 201, 202, 204):
        FiscalService._raise_for_http(make_response(code))  # não deve levantar


def test_raise_for_http_401_raises_auth_error():
    """401 deve levantar EmissorAuthError."""
    with pytest.raises(EmissorAuthError):
        FiscalService._raise_for_http(make_response(401))


def test_raise_for_http_403_raises_auth_error():
    """403 deve levantar EmissorAuthError."""
    with pytest.raises(EmissorAuthError):
        FiscalService._raise_for_http(make_response(403))


def test_raise_for_http_404_raises_not_found():
    """404 deve levantar EmissorNotFoundError."""
    with pytest.raises(EmissorNotFoundError):
        FiscalService._raise_for_http(make_response(404))


def test_raise_for_http_409_raises_conflict():
    """409 deve levantar EmissorConflict."""
    with pytest.raises(EmissorConflict):
        FiscalService._raise_for_http(make_response(409))


def test_raise_for_http_429_raises_rate_limit():
    """429 deve levantar EmissorRateLimitError."""
    with pytest.raises(EmissorRateLimitError):
        FiscalService._raise_for_http(make_response(429))


def test_raise_for_http_422_raises_validation_error():
    """422 deve levantar EmissorValidationError (não retry)."""
    with pytest.raises(EmissorValidationError):
        FiscalService._raise_for_http(make_response(422))


def test_raise_for_http_400_raises_validation_error():
    """400 deve levantar EmissorValidationError."""
    with pytest.raises(EmissorValidationError):
        FiscalService._raise_for_http(make_response(400))


def test_raise_for_http_500_raises_server_error():
    """500 deve levantar EmissorServerError (retry)."""
    with pytest.raises(EmissorServerError):
        FiscalService._raise_for_http(make_response(500))


def test_raise_for_http_503_raises_server_error():
    """503 deve levantar EmissorServerError."""
    with pytest.raises(EmissorServerError):
        FiscalService._raise_for_http(make_response(503))


def test_get_config_raises_does_not_exist_when_no_config(tenant):
    """get_config deve levantar DoesNotExist se não houver FiscalConfigModel ativo."""
    from apps.fiscal.models import FiscalConfigModel

    with pytest.raises(FiscalConfigModel.DoesNotExist):
        FiscalService.get_config()


def test_get_config_returns_active_config(fiscal_config):
    """get_config deve retornar o FiscalConfigModel ativo."""
    config = FiscalService.get_config()
    assert config.pk == fiscal_config.pk
    assert config.cnpj == "12345678000195"
