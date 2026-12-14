from cryptography.fernet import Fernet
from decouple import config

from .base import *  # noqa: F401, F403

DEBUG = False

# Fiscal: garantir homologação nos testes — evita ImproperlyConfigured
FOCUS_NFE_AMBIENTE = "homologacao"
FOCUS_NFE_TOKEN = "test-token"
FOCUS_NFE_WEBHOOK_SECRET = "test-webhook-secret"
CNPJ_EMISSOR = "12345678000195"

# Testes: banco de dados em memória não é compatível com django-tenants
# Usa o mesmo banco mas com prefixo de teste
DATABASES["default"]["TEST"] = {"NAME": "paddock_test"}  # type: ignore[name-defined]

# Testes: Celery síncrono (sem worker)
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True

# Testes: email mock
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

# Testes: storage em memória
DEFAULT_FILE_STORAGE = "django.core.files.storage.InMemoryStorage"

# Mesmos settings no container e no CI: chave descartável, cache local, sem throttle.
FIELD_ENCRYPTION_KEY = config("FIELD_ENCRYPTION_KEY", default="") or Fernet.generate_key().decode()
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
REST_FRAMEWORK = {  # type: ignore[name-defined]
    **REST_FRAMEWORK,  # type: ignore[name-defined]  # noqa: F405
    "DEFAULT_THROTTLE_CLASSES": [],
}
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
