"""Fixtures globais do pytest do backend."""

from collections.abc import Iterator

import pytest
from django.core.cache import cache


@pytest.fixture(autouse=True)
def _cache_limpo() -> Iterator[None]:
    """Cada teste começa com o cache vazio (LocMem nos settings de teste)."""
    cache.clear()
    yield
