"""
Paddock Solutions — Accounts Payable Filters
"""
import django_filters

from .models import PayableDocument


class PayableDocumentFilter(django_filters.FilterSet):
    """Filtros para listagem de titulos a pagar."""

    status = django_filters.CharFilter(field_name="status")
    origin = django_filters.CharFilter(field_name="origin")
    supplier = django_filters.NumberFilter(field_name="supplier__id")
    empresa = django_filters.UUIDFilter(field_name="empresa_id")
    category = django_filters.UUIDFilter(field_name="category_id")
    needs_review = django_filters.BooleanFilter(field_name="needs_review")
    due_date_gte = django_filters.DateFilter(field_name="due_date", lookup_expr="gte")
    due_date_lte = django_filters.DateFilter(field_name="due_date", lookup_expr="lte")

    class Meta:
        model = PayableDocument
        fields = [
            "status", "origin", "supplier", "empresa", "category", "needs_review",
            "due_date_gte", "due_date_lte",
        ]
