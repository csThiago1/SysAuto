from cryptography.fernet import Fernet
from decouple import config

from .base import *  # noqa: F401, F403

DEBUG = False
PRICING_API_ENABLED = True  # rotas do motor de precificação, testadas mesmo fora do MVP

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
    # Como em dev: o JWT nativo de produção e o HS256 de dev-credentials que os testes emitem.
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "apps.authentication.backends.NativeJWTAuthentication",
        "config.settings.dev.DevJWTAuthentication",
    ],
}
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

# Tenant: como em produção (RailwayTenantMiddleware), o header X-Tenant-Domain vem primeiro;
# sem ele, vale o host da requisição (testes que usam SERVER_NAME).
from django_tenants.middleware.main import TenantMainMiddleware  # noqa: E402


class TestTenantMiddleware(TenantMainMiddleware):
    """Resolve o tenant pelo header X-Tenant-Domain e, sem ele, pelo host."""

    def hostname_from_request(self, request) -> str:  # type: ignore[no-untyped-def, override]
        return request.META.get("HTTP_X_TENANT_DOMAIN", "") or super().hostname_from_request(
            request
        )


MIDDLEWARE = [  # type: ignore[name-defined]
    "config.settings.test.TestTenantMiddleware" if m.endswith("TenantMainMiddleware") else m
    for m in MIDDLEWARE  # type: ignore[name-defined]
]
