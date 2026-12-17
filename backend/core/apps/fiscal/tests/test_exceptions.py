"""
Testes T3: Hierarquia de exceções do emissor.
"""

import pytest

from apps.fiscal.exceptions import (
    EmissorAuthError,
    EmissorConflict,
    EmissorError,
    EmissorNotFoundError,
    EmissorRateLimitError,
    EmissorServerError,
    EmissorValidationError,
)


def test_all_exceptions_inherit_from_base():
    """Todas as exceptions filhas devem herdar de EmissorError."""
    children = [
        EmissorAuthError,
        EmissorValidationError,
        EmissorNotFoundError,
        EmissorRateLimitError,
        EmissorServerError,
        EmissorConflict,
    ]
    for cls in children:
        assert issubclass(cls, EmissorError), f"{cls.__name__} não herda de EmissorError"


def test_catch_base_catches_all_children():
    """Capturar EmissorError deve capturar qualquer exception filha."""
    exceptions_to_raise = [
        EmissorAuthError("401"),
        EmissorValidationError({"error": "invalid"}),
        EmissorNotFoundError("ref-not-found"),
        EmissorRateLimitError("429"),
        EmissorServerError("500"),
        EmissorConflict("409"),
    ]
    for exc in exceptions_to_raise:
        try:
            raise exc
        except EmissorError:
            pass  # esperado
        else:
            pytest.fail(f"{type(exc).__name__} não foi capturado por EmissorError")


def test_retry_vs_no_retry_separation():
    """Separação semântica: erros retryable vs não-retryable.

    EmissorServerError e EmissorRateLimitError → retry.
    EmissorValidationError e EmissorAuthError → NÃO retry.
    """
    retryable = (EmissorServerError, EmissorRateLimitError)
    non_retryable = (EmissorValidationError, EmissorAuthError, EmissorNotFoundError)

    # Apenas verifica que são tipos distintos (o retry é decisão do caller/Celery)
    for cls in retryable:
        assert issubclass(cls, EmissorError)

    for cls in non_retryable:
        assert issubclass(cls, EmissorError)

    # Nenhuma classe retryable é subclasse de non_retryable e vice-versa
    for r_cls in retryable:
        for nr_cls in non_retryable:
            assert not issubclass(
                r_cls, nr_cls
            ), f"{r_cls.__name__} não deveria ser subclasse de {nr_cls.__name__}"
