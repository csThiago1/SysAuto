"""Fixtures globais do pytest do backend."""

from collections.abc import Iterator
from typing import Any

import pytest
from django.core.cache import cache
from django.db import connection

TEST_SCHEMA = "test"
TEST_DOMAIN = "tenant.test.com"


@pytest.fixture(autouse=True)
def _cache_limpo() -> Iterator[None]:
    """Cada teste começa com o cache vazio (LocMem nos settings de teste)."""
    cache.clear()
    yield


@pytest.fixture(scope="session")
def tenant_schema(django_db_setup: None, django_db_blocker: Any) -> Any:
    """Tenant ``test`` da sessão, o mesmo que ``apps.tests.base.TenantTestCase`` reaproveita.

    Criado (com o schema migrado) uma vez só, fora de transação, porque CREATE SCHEMA precisa
    ficar gravado para as classes e testes seguintes.
    """
    from apps.tenants.models import Company, Domain

    with django_db_blocker.unblock():
        tenant = Company.objects.filter(schema_name=TEST_SCHEMA).first()
        if tenant is None:
            tenant = Company(schema_name=TEST_SCHEMA, name="Test", slug="test")
            tenant.save(verbosity=0)
        Domain.objects.get_or_create(domain=TEST_DOMAIN, defaults={"tenant": tenant})
        connection.set_schema_to_public()
    return tenant


@pytest.fixture
def tenant(db: None, tenant_schema: Any) -> Iterator[Any]:
    """Teste pytest dentro do schema do tenant, desfeito no fim (``db`` é transacional)."""
    connection.set_tenant(tenant_schema)
    yield tenant_schema
    connection.set_schema_to_public()
