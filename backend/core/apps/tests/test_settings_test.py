"""Os testes rodam com os mesmos settings no container e no CI."""

from cryptography.fernet import Fernet
from django.conf import settings


def test_cache_em_memoria() -> None:
    assert settings.CACHES["default"]["BACKEND"] == "django.core.cache.backends.locmem.LocMemCache"


def test_chave_de_criptografia_valida() -> None:
    Fernet(settings.FIELD_ENCRYPTION_KEY)


def test_throttle_desligado() -> None:
    assert not settings.REST_FRAMEWORK.get("DEFAULT_THROTTLE_CLASSES")


def test_celery_sincrono() -> None:
    assert settings.CELERY_TASK_ALWAYS_EAGER is True


def test_tenant_middleware_le_header_como_em_producao() -> None:
    from django.conf import settings
    from django.test import RequestFactory

    from config.settings.test import TestTenantMiddleware

    assert settings.MIDDLEWARE[0] == "config.settings.test.TestTenantMiddleware"
    mw = TestTenantMiddleware(lambda r: None)
    com_header = RequestFactory().get("/", HTTP_X_TENANT_DOMAIN="tenant.test.com")
    assert mw.hostname_from_request(com_header) == "tenant.test.com"
    assert mw.hostname_from_request(RequestFactory().get("/")) == "testserver"
