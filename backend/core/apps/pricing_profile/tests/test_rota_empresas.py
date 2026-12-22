"""A rota de empresas fica no ar mesmo com o motor de precificação desligado (produção)."""
import importlib

import pytest
from django.urls import Resolver404, clear_url_caches, resolve


@pytest.fixture
def urls_sem_pricing(settings):
    import config.urls

    original = settings.PRICING_API_ENABLED
    settings.PRICING_API_ENABLED = False
    modulo = importlib.reload(config.urls)
    clear_url_caches()
    yield modulo
    settings.PRICING_API_ENABLED = original
    importlib.reload(config.urls)
    clear_url_caches()


def test_empresas_resolve_com_pricing_desligado(urls_sem_pricing):
    assert resolve("/api/v1/pricing/empresas/", urlconf=urls_sem_pricing).url_name == "empresa-list"
    with pytest.raises(Resolver404):
        resolve("/api/v1/pricing/segmentos/", urlconf=urls_sem_pricing)


@pytest.mark.django_db
def test_excluir_empresa_so_desativa(tenant, settings):
    from apps.fiscal.tests.proprio.conftest import _cliente_api
    from apps.pricing_profile.models import Empresa

    empresa = Empresa.objects.create(
        cnpj="06637044000103", nome_fantasia="DS CAR", razao_social="DSCAR CENTRO AUTOMOTIVO LTDA"
    )
    resp = _cliente_api("ADMIN", settings).delete(f"/api/v1/pricing/empresas/{empresa.pk}/")

    assert resp.status_code == 204
    empresa.refresh_from_db()
    assert empresa.is_active is False
