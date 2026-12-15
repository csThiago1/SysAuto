"""
Paddock Solutions — Accounts Receivable Filters
"""

import django_filters
from django.db.models import QuerySet
from django.utils import timezone

from .models import ReceivableDocument, ReceivableStatus, vencido_q


class ReceivableDocumentFilter(django_filters.FilterSet):
    """Filtros para listagem de titulos a receber."""

    status = django_filters.CharFilter(method="filter_status")
    origin = django_filters.CharFilter(field_name="origin")
    payer_type = django_filters.CharFilter(field_name="payer_type")
    category = django_filters.CharFilter(field_name="category")
    empresa = django_filters.UUIDFilter(field_name="empresa_id")
    customer_id = django_filters.UUIDFilter(field_name="customer_id")
    due_date_gte = django_filters.DateFilter(field_name="due_date", lookup_expr="gte")
    due_date_lte = django_filters.DateFilter(field_name="due_date", lookup_expr="lte")
    competence_date_gte = django_filters.DateFilter(field_name="competence_date", lookup_expr="gte")
    competence_date_lte = django_filters.DateFilter(field_name="competence_date", lookup_expr="lte")

    class Meta:
        model = ReceivableDocument
        fields = [
            "status",
            "origin",
            "payer_type",
            "category",
            "empresa",
            "customer_id",
            "due_date_gte",
            "due_date_lte",
            "competence_date_gte",
            "competence_date_lte",
        ]

    def filter_status(
        self, queryset: QuerySet[ReceivableDocument], name: str, value: str
    ) -> QuerySet[ReceivableDocument]:
        """'Vencido' é pela data; aberto e parcial deixam de fora o que já venceu."""
        today = timezone.localdate()
        if value == ReceivableStatus.OVERDUE:
            return queryset.filter(vencido_q(today))
        if value in (ReceivableStatus.OPEN, ReceivableStatus.PARTIAL):
            return queryset.filter(status=value, due_date__gte=today)
        return queryset.filter(status=value)
