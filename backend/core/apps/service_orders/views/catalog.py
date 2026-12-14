"""
Paddock Solutions — Service Orders: ServiceCatalog + Holiday ViewSets
"""
from typing import Any

from django.core.cache import cache
from django.db import connection
from django.db.models import QuerySet
from rest_framework import status, viewsets
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from apps.authentication.permissions import (
    IsConsultantOrAbove,
    IsManagerOrAbove,
    PermissionsByActionMixin,
)
from ..models import Holiday, ServiceCatalog
from ..serializers import (
    HolidaySerializer,
    ServiceCatalogListSerializer,
    ServiceCatalogSerializer,
)


def _catalog_cache_key() -> str:
    """Catálogo é por tenant: a chave leva o schema para um tenant nunca ler o de outro."""
    return f"service_catalog:active:{connection.schema_name}"


class ServiceCatalogViewSet(PermissionsByActionMixin, viewsets.ModelViewSet):
    """
    CRUD do catálogo de serviços.
    Leitura: CONSULTANT+. Escrita: MANAGER+.
    DELETE faz soft delete (is_active=False).
    """

    serializer_class = ServiceCatalogSerializer


    def get_queryset(self) -> QuerySet:
        """Retorna catálogo ativo, com filtros opcionais de busca e categoria."""
        qs = ServiceCatalog.objects.filter(is_active=True)
        search = self.request.query_params.get("search", "")
        category = self.request.query_params.get("category", "")
        if search:
            qs = qs.filter(name__icontains=search)
        if category:
            qs = qs.filter(category=category)
        return qs

    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Cache de resposta serializada quando não há filtros (caso quente)."""
        if request.query_params.get("search") or request.query_params.get("category"):
            return super().list(request, *args, **kwargs)
        cached = cache.get(_catalog_cache_key())
        if cached is not None:
            return Response(cached)
        response = super().list(request, *args, **kwargs)
        if response.status_code == 200:
            cache.set(_catalog_cache_key(), response.data, timeout=300)
        return response

    def get_serializer_class(self):  # type: ignore[override]
        if self.action == "list":
            return ServiceCatalogListSerializer
        return ServiceCatalogSerializer

    def destroy(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Soft delete: apenas marca is_active=False."""
        instance = self.get_object()
        instance.is_active = False
        instance.save(update_fields=["is_active", "updated_at"])
        cache.delete(_catalog_cache_key())
        return Response(status=status.HTTP_204_NO_CONTENT)

    def perform_create(self, serializer) -> None:  # type: ignore[override]
        serializer.save()
        cache.delete(_catalog_cache_key())

    def perform_update(self, serializer) -> None:  # type: ignore[override]
        serializer.save()
        cache.delete(_catalog_cache_key())


class HolidayViewSet(PermissionsByActionMixin, viewsets.ModelViewSet):
    """
    CRUD de feriados.
    Leitura: CONSULTANT+. Escrita: MANAGER+.
    DELETE faz soft delete (is_active=False).
    """

    serializer_class = HolidaySerializer


    def get_queryset(self) -> QuerySet:
        qs = Holiday.objects.filter(is_active=True).order_by("date")
        year = self.request.query_params.get("year")
        if year:
            try:
                qs = qs.filter(date__year=int(year))
            except (ValueError, TypeError):
                pass
        return qs

    def perform_destroy(self, instance: Holiday) -> None:
        instance.is_active = False
        instance.save(update_fields=["is_active"])
