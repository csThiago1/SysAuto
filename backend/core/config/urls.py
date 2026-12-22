"""
Paddock Solutions — URL Configuration
"""
from django.conf import settings
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from apps.authentication.views_health import healthz
from apps.pricing_profile.urls import empresas_urlpatterns
from apps.service_orders.views.checklist_public import ChecklistConfirmPdfView, ChecklistConfirmView

urlpatterns = [
    # Health check (before API routes, no auth required)
    path("healthz/", healthz, name="healthz"),
    path("api/v1/health/", healthz, name="health-check"),
    # Admin
    path("admin/", admin.site.urls),
    # API v1
    path("api/v1/auth/", include("apps.authentication.urls")),
    path("api/v1/tenants/", include("apps.tenants.urls")),
    path("api/v1/customers/", include("apps.customers.urls")),
    path("api/v1/persons/", include("apps.persons.urls")),
    path("api/v1/service-orders/", include("apps.service_orders.urls")),
    path("api/v1/inventory/", include("apps.inventory.urls")),
    path("api/v1/fiscal/", include("apps.fiscal.urls")),
    path("api/v1/notifications/", include("apps.notifications.urls")),
    path("api/v1/insurers/", include("apps.insurers.urls")),
    path("api/v1/banks/", include("apps.banks.urls")),
    path("api/v1/vehicle-catalog/", include("apps.vehicle_catalog.urls")),
    path("api/v1/parts-catalog/", include("apps.parts_catalog.urls")),
    path("api/v1/cilia/", include("apps.cilia.urls")),
    path("api/v1/imports/", include("apps.imports.urls")),
    path("api/v1/hr/", include("apps.hr.urls")),
    path("api/v1/accounting/", include("apps.accounting.urls")),
    path("api/v1/accounts-payable/", include("apps.accounts_payable.urls")),
    path("api/v1/followups/", include("apps.followups.urls")),
    path("api/v1/accounts-receivable/", include("apps.accounts_receivable.urls")),
    path("api/v1/quotes/", include("apps.quotes.urls")),
    path("api/v1/signatures/", include("apps.signatures.urls")),
    path("api/v1/authz/", include("apps.authz.urls")),
    path("api/v1/vehicles/", include("apps.vehicles.urls")),
    path("api/v1/budgets/", include("apps.budgets.urls")),
    path("api/v1/documents/", include("apps.documents.urls")),
    path("api/v1/purchasing/", include("apps.purchasing.urls")),
    path("api/v1/lookups/", include("apps.lookups.urls")),
    # Link remoto do checklist de entrada (sem login; tenant pelo domínio, como o reset de senha)
    path(
        "api/v1/public/checklist-confirm/<str:token>/",
        ChecklistConfirmView.as_view(),
        name="checklist-confirm",
    ),
    path(
        "api/v1/public/checklist-confirm/<str:token>/pdf/",
        ChecklistConfirmPdfView.as_view(),
        name="checklist-confirm-pdf",
    ),
    # MO-9: Capacidade
    path("api/v1/capacidade/", include("apps.service_orders.urls_capacidade")),
    # API Docs
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path(
        "api/docs/",
        SpectacularSwaggerView.as_view(url_name="schema"),
        name="swagger-ui",
    ),
]

# Empresas do grupo ficam fora da trava do motor de precificação: o cadastro de empresas, as
# notas recebidas e o financeiro dependem delas em produção.
urlpatterns += [path("api/v1/pricing/", include(empresas_urlpatterns))]

if settings.REALTIME_ENABLED:
    # Tempo real só em dev local; produção não expõe a rota.
    urlpatterns += [path("api/v1/realtime/", include("apps.realtime.urls"))]

if settings.PRICING_API_ENABLED:
    # PRD §9: Motor de precificação (pricing_*) está fora do MVP — desligado em produção.
    urlpatterns += [
        path("api/v1/pricing/", include("apps.pricing_profile.urls")),
        path("api/v1/pricing/catalog/", include("apps.pricing_catalog.urls")),
        path("api/v1/pricing/fichas/", include("apps.pricing_tech.urls")),
        path("api/v1/pricing/engine/", include("apps.pricing_engine.urls")),
        path("api/v1/pricing/", include("apps.pricing_benchmark.urls")),
        path("api/v1/pricing/variancias/", include("apps.pricing_tech.urls_variancia")),
    ]

if settings.DEBUG:
    import debug_toolbar
    from django.conf.urls.static import static

    urlpatterns = [path("__debug__/", include(debug_toolbar.urls))] + urlpatterns
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
