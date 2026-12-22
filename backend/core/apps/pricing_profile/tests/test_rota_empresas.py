"""A rota de empresas fica no ar mesmo com o motor de precificação desligado (produção)."""
import importlib

import pytest
from django.urls import Resolver404, clear_url_caches, resolve


@pytest.fixture
def urls_sem_pricing(settings):
    import config.urls

    settings.PRICING_API_ENABLED = False
    modulo = importlib.reload(config.urls)
    clear_url_caches()
    yield modulo
    settings.PRICING_API_ENABLED = True
    importlib.reload(config.urls)
    clear_url_caches()


def test_empresas_resolve_com_pricing_desligado(urls_sem_pricing):
    assert resolve("/api/v1/pricing/empresas/", urlconf=urls_sem_pricing).url_name == "empresa-list"
    with pytest.raises(Resolver404):
        resolve("/api/v1/pricing/segmentos/", urlconf=urls_sem_pricing)
