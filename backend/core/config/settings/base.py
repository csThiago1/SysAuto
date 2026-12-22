"""
Paddock Solutions — Django Settings Base
"""

import os
from datetime import date
from pathlib import Path

from celery.schedules import crontab
from decouple import Csv, config

# ─── Caminhos ────────────────────────────────────────────────────────────────
BASE_DIR = Path(__file__).resolve().parent.parent.parent

# ─── Segurança ───────────────────────────────────────────────────────────────
SECRET_KEY = config("DJANGO_SECRET_KEY")
DEBUG = config("DJANGO_DEBUG", default=False, cast=bool)
ALLOWED_HOSTS = config("DJANGO_ALLOWED_HOSTS", default="localhost").split(",")

# ─── Multitenancy ── django-tenants ─────────────────────────────────────────
# Apps instalados no schema PUBLIC (compartilhados entre tenants)
SHARED_APPS = [
    "django_tenants",
    # Django contrib
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.admin",
    # Third-party
    "rest_framework",
    "rest_framework_simplejwt",
    "corsheaders",
    "drf_spectacular",
    "django_filters",
    "django_celery_results",
    "django_celery_beat",
    "channels",
    # Paddock apps (public schema)
    "apps.authentication",
    "apps.tenants",
    "apps.customers",
    "apps.insurers",
    "apps.banks",
    "apps.vehicle_catalog",
    "apps.parts_catalog",
    "apps.lookups",
]

# Apps instalados em cada SCHEMA DE TENANT
TENANT_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    # Paddock apps (por tenant)
    "apps.persons",
    "apps.service_orders",
    "apps.experts",  # sem model/views/urls ativos — mantido só p/ histórico de migrations (persons.0013 depende dele)
    "apps.inventory",
    "apps.purchasing",
    "apps.fiscal",
    "apps.cilia",
    "apps.notifications",
    "apps.hr",
    "apps.accounting",
    "apps.accounts_payable",
    "apps.accounts_receivable",
    "apps.pricing_profile",
    "apps.pricing_catalog",
    "apps.pricing_engine",
    "apps.pricing_tech",
    "apps.quotes",
    "apps.pricing_benchmark",
    "apps.signatures",
    "apps.documents",
    "apps.items",
    "apps.authz",
    "apps.vehicles",
    "apps.payments",
    "apps.imports",
    "apps.budgets",
    "apps.followups",
]

INSTALLED_APPS = list(set(SHARED_APPS + TENANT_APPS))

# ─── Multitenancy config ──────────────────────────────────────────────────────
TENANT_MODEL = "tenants.Company"
TENANT_DOMAIN_MODEL = "tenants.Domain"
PUBLIC_SCHEMA_NAME = "public"

# ─── Middleware ───────────────────────────────────────────────────────────────
MIDDLEWARE = [
    "django_tenants.middleware.main.TenantMainMiddleware",  # PRIMEIRO SEMPRE
    "django.middleware.gzip.GZipMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# ─── Templates ───────────────────────────────────────────────────────────────
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

# ─── Banco de dados ──────────────────────────────────────────────────────────
DATABASES = {
    "default": {
        "ENGINE": "django_tenants.postgresql_backend",
        "NAME": config("DB_NAME", default="paddock_dev"),
        "USER": config("DB_USER", default="paddock"),
        "PASSWORD": config("DB_PASSWORD", default="paddock"),
        "HOST": config("DB_HOST", default="localhost"),
        "PORT": config("DB_PORT", default="5432"),
        # Mantém conexões abertas por até 10 min — evita handshake TCP a cada request
        "CONN_MAX_AGE": config("DB_CONN_MAX_AGE", default=600, cast=int),
        # Detecta conexões fechadas pelo Neon (idle timeout) antes de usar — evita 5xx
        "CONN_HEALTH_CHECKS": config("DB_CONN_HEALTH_CHECKS", default=True, cast=bool),
        "OPTIONS": {
            "sslmode": config("DB_SSLMODE", default="disable"),
            "connect_timeout": 10,
        },
    }
}

DATABASE_ROUTERS = ("django_tenants.routers.TenantSyncRouter",)

# ─── Auth ─────────────────────────────────────────────────────────────────────
AUTH_USER_MODEL = "authentication.GlobalUser"

AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
]

# ─── OIDC (deprecated — kept for KeycloakJWT migration fallback) ─────────────
OIDC_OP_JWKS_ENDPOINT = config("OIDC_OP_JWKS_ENDPOINT", default="")

# ─── JWT (simplejwt) ─────────────────────────────────────────────────────────
from datetime import timedelta  # noqa: E402

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=60),
    # Sessão rolante de 30d (spec 2026-06-22-mobile-webapp-session-design)
    "REFRESH_TOKEN_LIFETIME": timedelta(days=30),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "ALGORITHM": "RS256",
    "AUTH_HEADER_TYPES": ("Bearer",),
    "USER_ID_FIELD": "id",
    "USER_ID_CLAIM": "sub",
}

# ─── REST Framework ───────────────────────────────────────────────────────────
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_PAGINATION_CLASS": "config.pagination.StandardPagination",
    "PAGE_SIZE": 25,
    "DEFAULT_FILTER_BACKENDS": [
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.SearchFilter",
        "rest_framework.filters.OrderingFilter",
    ],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ],
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": "20/minute",
        "user": "200/minute",
    },
    "EXCEPTION_HANDLER": "config.exception_handler.exception_handler",
}

# ─── drf-spectacular (Swagger) ────────────────────────────────────────────────
SPECTACULAR_SETTINGS = {
    "TITLE": "Paddock Solutions API",
    "DESCRIPTION": "API do monorepo Grupo DS Car — Paddock Solutions",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "SCHEMA_PATH_PREFIX": r"/api/v[0-9]",
    # Restringe acesso ao Swagger/OpenAPI em producao a usuarios admin.
    # Em dev, dev.py sobrescreve para AllowAny.
    "SERVE_PERMISSIONS": ["rest_framework.permissions.IsAdminUser"],
    # Schemas de request separados dos de response — campos com default
    # ficam opcionais no request (essencial pro codegen TS de forms).
    "COMPONENT_SPLIT_REQUEST": True,
    # Hooks: enum dedup (default do spectacular) + nosso hook que marca
    # campos com default como required nos componentes de RESPONSE.
    "POSTPROCESSING_HOOKS": [
        "drf_spectacular.hooks.postprocess_schema_enums",
        "apps.authentication.schema_extensions.response_fields_are_required",
    ],
}

# ─── Celery ───────────────────────────────────────────────────────────────────
CELERY_BROKER_URL = config("CELERY_BROKER_URL", default="redis://localhost:6379/1")
CELERY_RESULT_BACKEND = "django-db"
CELERY_CACHE_BACKEND = "default"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_TIMEZONE = "America/Manaus"
CELERY_TASK_ALWAYS_EAGER = False
CELERY_TASK_ROUTES = {
    "apps.fiscal.*": {"queue": "fiscal"},
}

# Só NF-e emitidas a partir desta data viram entrada de compra automática (antes: lançadas à mão)
FISCAL_ENTRADA_AUTOMATICA_DESDE = date(2026, 12, 18)

# Conta a pagar nasce sozinha da nota recebida emitida a partir desta data (dia da virada do
# Contas a Pagar do findscar). Sem a variável, nenhuma conta é criada pelo manifesto.
AP_AUTOMATICO_DESDE = config(
    "AP_AUTOMATICO_DESDE", default="", cast=lambda v: date.fromisoformat(v) if v else None
)

# NF-e/NFC-e próprias só falam com a SEFAZ-AM de produção depois de liberadas de propósito
FISCAL_NFE_PRODUCAO_LIBERADA = config("FISCAL_NFE_PRODUCAO_LIBERADA", default=False, cast=bool)

# Responsável técnico da NF-e/NFC-e (infRespTec, NT 2018.005; SEFAZ-AM rejeita sem: 972).
# CNPJ vazio = o do próprio emitente (sistema desenvolvido pelo grupo). Sem contato, e-mail ou
# telefone a nota é recusada antes de pegar número.
FISCAL_RESP_TEC_CNPJ = config("FISCAL_RESP_TEC_CNPJ", default="")
FISCAL_RESP_TEC_CONTATO = config("FISCAL_RESP_TEC_CONTATO", default="")
FISCAL_RESP_TEC_EMAIL = config("FISCAL_RESP_TEC_EMAIL", default="")
FISCAL_RESP_TEC_FONE = config("FISCAL_RESP_TEC_FONE", default="")

# Ambiente em que o grupo recebe notas (Distribuição DF-e, ADN e manifestação)
FISCAL_AMBIENTE_PADRAO = config("FISCAL_AMBIENTE_PADRAO", default="homologacao")
assert FISCAL_AMBIENTE_PADRAO in ("homologacao", "producao"), FISCAL_AMBIENTE_PADRAO

CELERY_BEAT_SCHEDULE = {
    # Fiscal — notas emitidas contra os CNPJs do grupo (Distribuição DF-e + ADN)
    "fiscal-nfe-pendentes": {
        "task": "apps.fiscal.tasks.consultar_nfe_pendentes_todos_tenants",
        "schedule": crontab(minute="*/10"),  # rede de segurança de envio interrompido
    },
    "fiscal-notas-recebidas": {
        "task": "apps.fiscal.tasks.sincronizar_notas_recebidas_todos_tenants",
        "schedule": crontab(minute="*/15"),  # execuções fora da espera da Receita não chamam a SEFAZ
    },
    # Módulo Contábil — tarefas periódicas
    "accounting-update-overdue": {
        "task": "apps.accounting.tasks.update_overdue_entries",
        "schedule": crontab(hour=6, minute=0),  # Todo dia às 06:00
    },
    # Módulo Financeiro — atualização de vencidos (AP + AR)
    "ap-refresh-overdue": {
        "task": "apps.accounts_payable.tasks.task_refresh_overdue_payables_all_tenants",
        "schedule": crontab(hour=6, minute=15),  # Todo dia às 06:15
    },
    "ar-refresh-overdue": {
        "task": "apps.accounts_receivable.tasks.task_refresh_overdue_receivables_all_tenants",
        "schedule": crontab(hour=6, minute=15),  # Todo dia às 06:15
    },
    # OS — expirar overrides de transição pendentes há mais de 24h
    "os-expire-overrides": {
        "task": "apps.service_orders.tasks.task_expire_overrides",
        "schedule": crontab(minute=0),  # A cada hora cheia
    },
    # Módulo Contábil — geração de despesas recorrentes (AP) no dia 1 de cada mês
    "accounting-generate-recurring-expenses": {
        "task": "apps.accounting.tasks.task_generate_recurring_expenses_all_tenants",
        "schedule": crontab(hour=7, minute=0, day_of_month=1),  # Dia 1 de cada mês às 07:00
    },
    # Compras — verificar prazos de entrega e marcar itens atrasados
    "purchasing-check-deadlines": {
        "task": "apps.purchasing.tasks.task_check_delivery_deadlines",
        "schedule": crontab(hour=7, minute=30),  # Todo dia às 07:30
    },
    # Retornos ao cliente — dispara os vencidos de hora em hora
    "followups-dispatch-due": {
        "task": "apps.followups.tasks.task_dispatch_due_followups_all_tenants",
        "schedule": crontab(minute=5),
    },
    # Cilia — sondar versão nova dos orçamentos das OS abertas
    "cilia-sync-active-os": {
        "task": "apps.imports.tasks.sync_active_cilia_os",
        "schedule": crontab(minute="*/15"),  # A cada 15 minutos
    },
    # Catálogo FIPE — carga mensal do dump fipeX (dia 5, 04:00)
    "vehicle-catalog-sync-fipe": {
        "task": "vehicle_catalog.sync_fipe_catalog",
        "schedule": crontab(hour=4, minute=0, day_of_month=5),
        "kwargs": {"tenant_schema": "public"},
    },
}

# ─── Django Channels ─────────────────────────────────────────────────────────
CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels_redis.core.RedisChannelLayer",
        "CONFIG": {
            "hosts": [config("CHANNEL_LAYERS_URL", default="redis://localhost:6379/2")],
        },
    },
}

# Tempo real: desligado por padrão; dev.py liga.
REALTIME_ENABLED = config("REALTIME_ENABLED", default=False, cast=bool)
# Motor de precificação (pricing_*): fora do MVP, rotas só em dev e testes.
PRICING_API_ENABLED = config("PRICING_API_ENABLED", default=False, cast=bool)

# ─── Cache ────────────────────────────────────────────────────────────────────
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": config("REDIS_URL", default="redis://localhost:6379/0"),
    }
}

# ─── CORS ────────────────────────────────────────────────────────────────────
CORS_ALLOWED_ORIGIN_REGEXES = [
    r"^https://.*\.paddock\.solutions$",
    r"^http://localhost:[0-9]+$",
]
CORS_ALLOW_CREDENTIALS = True

# ─── Criptografia (LGPD) ─────────────────────────────────────────────────────
FIELD_ENCRYPTION_KEY = config("FIELD_ENCRYPTION_KEY", default="")

# ─── Web Push (VAPID) ────────────────────────────────────────────────────────
VAPID_PRIVATE_KEY = config("VAPID_PRIVATE_KEY", default="")
VAPID_PUBLIC_KEY = config("VAPID_PUBLIC_KEY", default="")
VAPID_CONTACT_EMAIL = config("VAPID_CONTACT_EMAIL", default="tech@paddock.solutions")

# ─── LLM (endpoint compatível com API OpenAI) ────────────────────────────────
# Vazio = sem classificação por LLM; a sugestão de conta contábil passa a usar
# apenas o cache de regras já aprendidas. Para Ollama na VM: trocar a base URL.
LLM_BASE_URL = config("LLM_BASE_URL", default="")
LLM_API_KEY = config("LLM_API_KEY", default="")
LLM_MODEL = config("LLM_MODEL", default="")

# ─── Storage (AWS S3) ────────────────────────────────────────────────────────
AWS_ACCESS_KEY_ID = config("AWS_ACCESS_KEY_ID", default="")
AWS_SECRET_ACCESS_KEY = config("AWS_SECRET_ACCESS_KEY", default="")
AWS_DEFAULT_REGION = config("AWS_DEFAULT_REGION", default="sa-east-1")
AWS_STORAGE_BUCKET_NAME = config("AWS_S3_BUCKET", default="paddock-dev-storage")
AWS_S3_REGION_NAME = AWS_DEFAULT_REGION
AWS_S3_FILE_OVERWRITE = False
AWS_DEFAULT_ACL = None
DW_S3_BUCKET = config("DW_S3_BUCKET", default="paddock-dev-datalake")

# Storage condicional: local em dev, S3 em prod
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ─── Internacionalização ──────────────────────────────────────────────────────
LANGUAGE_CODE = "pt-br"
TIME_ZONE = "America/Manaus"
USE_I18N = True
USE_TZ = True

# ─── Arquivos estáticos ───────────────────────────────────────────────────────
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

# ─── Logging ─────────────────────────────────────────────────────────────────
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "{levelname} {asctime} {name} {module} {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": "INFO",
    },
    "loggers": {
        "django": {"handlers": ["console"], "level": "WARNING", "propagate": False},
        "apps": {"handlers": ["console"], "level": "DEBUG", "propagate": False},
        # O httpx loga a URL em INFO, e a URL das consultas traz CEP/CNPJ/placa.
        "httpx": {"level": "WARNING"},
    },
}

# ─── Claude / IA ─────────────────────────────────────────────────────────────
ANTHROPIC_API_KEY = config("ANTHROPIC_API_KEY", default="")
AI_DEFAULT_MODEL = "claude-sonnet-4-5"
AI_HEAVY_MODEL = "claude-opus-4-5"

# ─── Auth Nativo (JWT) ───────────────────────────────────────────────────────
DEV_JWT_SECRET = config("DEV_JWT_SECRET", default="dscar-dev-secret-" + "paddock-2025")
JWT_PRIVATE_KEY = config("JWT_PRIVATE_KEY", default="")  # RS256 private key inline
JWT_PUBLIC_KEY = config("JWT_PUBLIC_KEY", default="")  # RS256 public key inline
JWT_PRIVATE_KEY_FILE = config("JWT_PRIVATE_KEY_FILE", default="")  # Path to PEM file
JWT_PUBLIC_KEY_FILE = config("JWT_PUBLIC_KEY_FILE", default="")  # Path to PEM file
JWT_AUDIENCE = config("JWT_AUDIENCE", default="dscar-erp")  # claim 'aud' nos tokens emitidos

# ─── Email (Resend) ─────────────────────────────────────────────────────────
RESEND_API_KEY = config("RESEND_API_KEY", default="")
EMAIL_FROM = config("EMAIL_FROM", default="noreply@paddock.solutions")
FRONTEND_URL = config("FRONTEND_URL", default="http://localhost:3001")

# ─── Checklist 3D ────────────────────────────────────────────────────────────
# Schemas que podem usar modelos 3D CC BY-NC-SA (uso não comercial, com crédito).
CAR3D_NC_TENANTS = config("CAR3D_NC_TENANTS", default="tenant_dscar", cast=Csv())

# ─── Cilia Web Service ───────────────────────────────────────────────────────
CILIA_BASE_URL = config("CILIA_BASE_URL", default="https://sistema.cilia.com.br")
CILIA_AUTH_TOKEN = config("CILIA_AUTH_TOKEN", default="")

# ─── API Placas ───────────────────────────────────────────────────────────────
APIPLACAS_ENABLED = config("APIPLACAS_ENABLED", default=False, cast=bool)  # paga: desligada
APIPLACAS_TOKEN = config("APIPLACAS_TOKEN", default="")
# endpoint: GET https://wdapi2.com.br/consulta/{plate}/{token}
APIPLACAS_URL = "https://wdapi2.com.br/consulta"
APIPLACAS_TIMEOUT = 8.0

# ─── AwesomeAPI (CEP, fallback das consultas) ─────────────────────────────────
AWESOMEAPI_TOKEN = config("AWESOMEAPI_TOKEN", default="")

# ─── Fiscal ──────────────────────────────────────────────────────────────────
CNPJ_EMISSOR = config("CNPJ_EMISSOR", default="") or config("DSCAR_CNPJ", default="")

# ─── Proxy do Next (/api/proxy) ───────────────────────────────────────────────
# Mesmo valor no web (PROXY_SHARED_SECRET). Com ele o Django aceita o X-Client-IP
# que o proxy repassa (IP do aparelho na assinatura). Vazio = usa REMOTE_ADDR.
PROXY_SHARED_SECRET = config("PROXY_SHARED_SECRET", default="")
