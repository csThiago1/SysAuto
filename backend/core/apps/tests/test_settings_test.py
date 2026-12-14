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
