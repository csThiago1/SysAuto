from .base import *  # noqa: F401, F403

# Silenciar erro de FK lazy reference para PurchaseOrder (modelo renomeado para PedidoCompra)
SILENCED_SYSTEM_CHECKS = ["fields.E300", "fields.E307"]

import hashlib
import logging
import warnings

import jwt as pyjwt
from django_tenants.middleware.main import TenantMainMiddleware
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed

# Suprime warning de tamanho de chave HMAC (chave intencional para dev)
warnings.filterwarnings("ignore", message=".*HMAC key.*", module="jwt")

logger = logging.getLogger(__name__)

DEBUG = True
ALLOWED_HOSTS = ["*"]

DEFAULT_FILE_STORAGE = "django.core.files.storage.FileSystemStorage"
STATICFILES_STORAGE = "django.contrib.staticfiles.storage.StaticFilesStorage"
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
SENTRY_DSN = None
CORS_ALLOW_ALL_ORIGINS = True

INSTALLED_APPS += ["debug_toolbar"]  # type: ignore[name-defined]
INTERNAL_IPS = ["127.0.0.1"]


# ─── Dev Tenant Middleware ────────────────────────────────────────────────────
# Node.js fetch não encaminha headers Host customizados.
# O proxy Next.js envia X-Tenant-Domain para identificar o tenant.

_DEV_FALLBACK_TENANT = "dscar.localhost"


class DevTenantMiddleware(TenantMainMiddleware):
    """
    Em dev, resolve o tenant pelo seguinte ordem de prioridade:

    1. Header X-Tenant-Domain  — enviado pelo proxy Next.js
    2. Cookie paddock_dev_tenant — permite mudar de tenant no browser (admin, swagger)
    3. Fallback para dscar.localhost quando host é localhost/127.0.0.1
       Evita acesso ao schema public onde tabelas de TENANT_APPS não existem.
    """

    def hostname_from_request(self, request) -> str:  # type: ignore[override]
        # 1. Header do proxy Next.js
        x_tenant = request.META.get("HTTP_X_TENANT_DOMAIN", "")
        if x_tenant:
            return x_tenant

        # 2. Cookie de override — útil no browser (admin, /api/docs/)
        cookie_tenant = request.COOKIES.get("paddock_dev_tenant", "")
        if cookie_tenant:
            return cookie_tenant

        # 3. Fallback: localhost/IP local → dscar.localhost para evitar schema public
        hostname = super().hostname_from_request(request)
        if hostname in ("localhost", "127.0.0.1") or hostname.startswith("192.168."):
            return _DEV_FALLBACK_TENANT
        return hostname


# Substitui TenantMainMiddleware pelo DevTenantMiddleware
MIDDLEWARE = [  # type: ignore[name-defined]
    "config.settings.dev.DevTenantMiddleware",
    *[m for m in MIDDLEWARE if m != "django_tenants.middleware.main.TenantMainMiddleware"],  # type: ignore[name-defined]
    "debug_toolbar.middleware.DebugToolbarMiddleware",
]


# ─── Dev JWT Authentication (fallback legado) ────────────────────────────────
_DEV_JWT_SECRET = "dscar-dev-secret-" + "paddock-2025"


class DevJWTAuthentication(BaseAuthentication):
    """
    FALLBACK: Autentica JWTs HS256 do provider dev-credentials antigo.
    Cria o GlobalUser automaticamente se não existir.
    Retorna None para tokens não-HS256.
    """

    def authenticate(self, request) -> tuple | None:  # type: ignore[override]
        from apps.authentication.models import GlobalUser

        auth_header: str = request.META.get("HTTP_AUTHORIZATION", "")
        if not auth_header.startswith("Bearer "):
            return None

        raw_token = auth_header.split(" ", 1)[1]

        try:
            unverified_header = pyjwt.get_unverified_header(raw_token)
        except pyjwt.exceptions.DecodeError:
            return None

        if unverified_header.get("alg") != "HS256":
            return None

        try:
            payload = pyjwt.decode(
                raw_token,
                _DEV_JWT_SECRET,
                algorithms=["HS256"],
                options={"verify_aud": False},
            )
        except pyjwt.exceptions.ExpiredSignatureError:
            raise AuthenticationFailed("Token dev expirado.")
        except pyjwt.exceptions.InvalidTokenError as exc:
            raise AuthenticationFailed(f"Token dev inválido: {exc}")

        email: str = payload.get("email", "")
        if not email:
            raise AuthenticationFailed("Claim 'email' ausente no token dev.")

        email_hash = hashlib.sha256(email.lower().encode()).hexdigest()
        user, created = GlobalUser.objects.get_or_create(
            email_hash=email_hash,
            defaults={
                "email": email,
                "name": payload.get("name", email.split("@")[0]),
                "is_active": True,
            },
        )
        if created:
            logger.info("Dev: usuario criado automaticamente para %s", email)

        return (user, payload)

    def authenticate_header(self, request) -> str:  # type: ignore[override]
        return "Bearer"


# ─── DRF Authentication: NativeJWT first, DevJWT fallback ───────────────────
REST_FRAMEWORK = {
    **REST_FRAMEWORK,  # type: ignore[name-defined]
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "apps.authentication.backends.NativeJWTAuthentication",
        "config.settings.dev.DevJWTAuthentication",
    ],
}

# ─── drf-spectacular: Swagger aberto em dev ──────────────────────────────────
# Em base.py o Swagger e restrito a IsAdminUser para producao.
# Em dev, liberamos para AllowAny para facilitar exploracao da API.
SPECTACULAR_SETTINGS = {  # type: ignore[name-defined]
    **SPECTACULAR_SETTINGS,  # type: ignore[name-defined]
    "SERVE_PERMISSIONS": ["rest_framework.permissions.AllowAny"],
}

# Tempo real local (websocket); em prod fica desligado até a VM nova.
REALTIME_ENABLED = True
PRICING_API_ENABLED = True
