"""
Paddock Solutions — Accounts Payable Serializers
"""

import logging
from decimal import Decimal

from rest_framework import serializers

from .models import DocumentStatus, PayableCategory, PayableDocument, PayablePayment

logger = logging.getLogger(__name__)


class EmpresaDoTituloMixin(serializers.Serializer):
    """CNPJ do título na criação: o escolhido ou o padrão (attrs["empresa_id"], None sem empresa)."""

    empresa_id = serializers.UUIDField(required=False, allow_null=True)
    payer_type_padrao = ""

    def validate(self, attrs: dict) -> dict:
        from apps.pricing_profile.models import Empresa

        try:
            empresa = Empresa.escolher(attrs.get("empresa_id"), self.payer_type_padrao)
        except ValueError as exc:
            raise serializers.ValidationError({"empresa_id": str(exc)}) from None
        # os serviços (e o parcelamento, que repassa os dados validados) recebem empresa_id
        attrs["empresa_id"] = empresa.pk if empresa else None
        return super().validate(attrs)


# Supplier serializers removidos — usar persons.PersonSerializer (?role=SUPPLIER).
# Mantemos SupplierListSerializer mínimo pra retro-compat em PayableDocumentSerializer.


class SupplierListSerializer(serializers.Serializer):
    """Serializer minimo de fornecedor — agora aponta para Person.

    Usado apenas em PayableDocumentSerializer.supplier (read_only).
    """

    id = serializers.UUIDField(read_only=True)
    name = serializers.CharField(source="full_name", read_only=True)
    cnpj = serializers.SerializerMethodField()
    is_active = serializers.BooleanField(read_only=True)

    def get_cnpj(self, obj) -> str:
        doc = obj.documents.filter(doc_type="CNPJ", is_primary=True).first()
        return doc.value if doc else ""


# ── PayablePayment ─────────────────────────────────────────────────────────────


class PayablePaymentSerializer(serializers.ModelSerializer):
    """Serializer de leitura de PayablePayment."""

    payment_method_display = serializers.CharField(
        source="get_payment_method_display", read_only=True
    )

    class Meta:
        model = PayablePayment
        fields = [
            "id",
            "payment_date",
            "amount",
            "payment_method",
            "payment_method_display",
            "bank_account",
            "notes",
            "journal_entry_id",
            "is_active",
            "imported",
            "reversed_at",
            "reverse_reason",
            "created_at",
        ]
        read_only_fields = fields


# ── PayableDocument ────────────────────────────────────────────────────────────


class PayableDocumentListSerializer(serializers.ModelSerializer):
    """Serializer de listagem de titulos a pagar — dados essenciais para tabelas."""

    empresa_nome = serializers.CharField(source="empresa.nome_fantasia", read_only=True, default=None)
    supplier_name = serializers.SerializerMethodField()
    amount_remaining = serializers.SerializerMethodField()
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    origin_display = serializers.CharField(source="get_origin_display", read_only=True)
    category_name = serializers.CharField(source="category.name", read_only=True, default=None)

    class Meta:
        model = PayableDocument
        fields = [
            "id",
            "supplier",
            "supplier_name",
            "category",
            "category_name",
            "barcode",
            "needs_review",
            "notes",
            "description",
            "document_number",
            "due_date",
            "amount",
            "amount_paid",
            "amount_remaining",
            "status",
            "status_display",
            "origin",
            "origin_display",
            "empresa",
            "empresa_nome",
            "created_at",
        ]
        read_only_fields = fields

    def get_supplier_name(self, obj: PayableDocument) -> str:
        """Retorna nome do fornecedor."""
        return obj.supplier.full_name

    def get_amount_remaining(self, obj: PayableDocument) -> str:
        """Retorna saldo restante a pagar."""
        return str(obj.amount_remaining)


class PayableDocumentSerializer(serializers.ModelSerializer):
    """Serializer completo de titulo a pagar — inclui pagamentos."""

    supplier = SupplierListSerializer(read_only=True)
    supplier_name = serializers.CharField(source="supplier.full_name", read_only=True)
    payments = PayablePaymentSerializer(many=True, read_only=True)
    amount_remaining = serializers.SerializerMethodField()
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    origin_display = serializers.CharField(source="get_origin_display", read_only=True)
    cancelled_by_name = serializers.SerializerMethodField()
    empresa_nome = serializers.CharField(source="empresa.nome_fantasia", read_only=True, default=None)
    category_name = serializers.CharField(source="category.name", read_only=True, default=None)
    # edicao: trocar o fornecedor pelo nome (cria se nao existe)
    new_supplier_name = serializers.CharField(write_only=True, required=False, max_length=200)

    class Meta:
        model = PayableDocument
        fields = [
            "id",
            "supplier",
            "supplier_name",
            "new_supplier_name",
            "category",
            "category_name",
            "barcode",
            "needs_review",
            "external_ref",
            "nota_recebida",
            "description",
            "document_number",
            "document_date",
            "amount",
            "amount_paid",
            "amount_remaining",
            "due_date",
            "competence_date",
            "status",
            "status_display",
            "origin",
            "origin_display",
            "empresa",
            "empresa_nome",
            "cost_center",
            "expense_account",
            "notes",
            "cancelled_at",
            "cancelled_by",
            "cancelled_by_name",
            "cancel_reason",
            "payments",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "amount_paid",
            "status",
            "needs_review",
            "external_ref",
            "nota_recebida",
            "origin",
            "empresa",
            "cancelled_at",
            "cancelled_by",
            "created_at",
            "updated_at",
        ]

    def get_amount_remaining(self, obj: PayableDocument) -> str:
        """Retorna saldo restante a pagar."""
        return str(obj.amount_remaining)

    def validate_category(self, value: PayableCategory | None) -> PayableCategory | None:
        """Categoria inativa nao entra em titulo."""
        if value is not None and not value.is_active:
            raise serializers.ValidationError("Categoria inativa.")
        return value

    def update(self, instance: PayableDocument, validated_data: dict) -> PayableDocument:
        """Edicao pelo financeiro: fornecedor pelo nome e o titulo deixa de pedir conferencia."""
        from .services import supplier_from_name

        name = validated_data.pop("new_supplier_name", "")
        if name:
            validated_data["supplier"] = supplier_from_name(name)
        validated_data["needs_review"] = False
        return super().update(instance, validated_data)

    def get_cancelled_by_name(self, obj: PayableDocument) -> str | None:
        """Retorna nome do usuario que cancelou, se houver."""
        if obj.cancelled_by:
            return obj.cancelled_by.name
        return None


class CreatePayableDocumentSerializer(EmpresaDoTituloMixin, serializers.Serializer):
    """Serializer de escrita para criacao de titulo a pagar."""

    # Person tem PK inteira (BigAutoField), não UUID. Declarado como UUIDField,
    # este endpoint rejeitava todo POST com 400 — nunca foi possível criar
    # título a pagar pela API.
    supplier_id = serializers.IntegerField(required=False, allow_null=True)
    # fornecedor digitado no jeito do findscar: casa pelo nome ou cria
    supplier_name = serializers.CharField(required=False, allow_blank=True, max_length=200)
    description = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")
    category_id = serializers.UUIDField(required=False, allow_null=True)
    barcode = serializers.CharField(required=False, allow_blank=True, default="", max_length=48)
    paid_on = serializers.DateField(required=False, allow_null=True)
    amount = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=Decimal("0.01"))
    due_date = serializers.DateField()
    competence_date = serializers.DateField()
    document_number = serializers.CharField(max_length=100, required=False, default="")
    origin = serializers.ChoiceField(
        choices=["MAN", "FOLHA", "NFE_E", "AUTO"],
        required=False,
        default="MAN",
    )
    cost_center_id = serializers.UUIDField(required=False, allow_null=True)
    expense_account_id = serializers.UUIDField(required=False, allow_null=True)
    notes = serializers.CharField(required=False, default="", allow_blank=True)

    def validate(self, attrs: dict) -> dict:
        """Fornecedor pelo id ou pelo nome; descricao vazia vira o nome do fornecedor."""
        from .services import supplier_from_name

        name = attrs.pop("supplier_name", "")
        if not attrs.get("supplier_id"):
            if not (name or "").strip():
                raise serializers.ValidationError({"supplier_name": "Informe o fornecedor."})
            attrs["supplier_id"] = supplier_from_name(name).pk
        if not attrs.get("description", "").strip():
            from apps.persons.models import Person

            person = Person.objects.filter(pk=attrs["supplier_id"]).only("full_name").first()
            attrs["description"] = (person.full_name if person else "Conta a pagar")[:300]
        return super().validate(attrs)


class CreateSeriesSerializer(CreatePayableDocumentSerializer):
    """Parcelado (2 a 360, valor total ou por parcela) e assinatura (1 a 120 meses)."""

    num_parcelas = serializers.IntegerField()
    mode = serializers.ChoiceField(
        choices=["total", "per_installment", "subscription"], required=False, default="total"
    )

    def validate(self, attrs: dict) -> dict:
        n, mode = attrs["num_parcelas"], attrs.get("mode", "total")
        low, high = (1, 120) if mode == "subscription" else (2, 360)
        if not low <= n <= high:
            raise serializers.ValidationError({"num_parcelas": f"Deve ser entre {low} e {high}."})
        return super().validate(attrs)


class PayableCategorySerializer(serializers.ModelSerializer):
    """Categoria de despesa (cadastro do financeiro)."""

    class Meta:
        model = PayableCategory
        fields = ["id", "name", "default_expense_account", "is_active"]
        read_only_fields = ["id", "is_active"]

    def validate_name(self, value: str) -> str:
        from .services import normalize_name

        name = normalize_name(value)
        if not name:
            raise serializers.ValidationError("Informe o nome.")
        duplicada = PayableCategory.objects.filter(name=name, is_active=True)
        if self.instance is not None:
            duplicada = duplicada.exclude(pk=self.instance.pk)
        if duplicada.exists():
            raise serializers.ValidationError("Ja existe uma categoria com esse nome.")
        return name


class RecordPaymentBatchSerializer(serializers.Serializer):
    """Pagamento em lote: mesma data, forma e conta para todos."""

    document_ids = serializers.ListField(child=serializers.UUIDField(), min_length=1, max_length=500)
    payment_date = serializers.DateField()
    payment_method = serializers.ChoiceField(
        choices=["bank_transfer", "pix", "boleto", "check", "cash", "credit_card", "debit_card", "other"],
        required=False,
        default="pix",
    )
    bank_account = serializers.CharField(max_length=100, required=False, default="", allow_blank=True)
    notes = serializers.CharField(required=False, default="", allow_blank=True)


class ReopenBatchSerializer(serializers.Serializer):
    """Reabrir em lote: estorna as baixas ativas dos titulos."""

    document_ids = serializers.ListField(child=serializers.UUIDField(), min_length=1, max_length=500)
    reason = serializers.CharField(max_length=200)


class ReversePaymentSerializer(serializers.Serializer):
    """Estorno de uma baixa."""

    reason = serializers.CharField(max_length=200)


class RecordPaymentSerializer(serializers.Serializer):
    """Serializer de escrita para registro de pagamento."""

    payment_date = serializers.DateField()
    amount = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=Decimal("0.01"))
    payment_method = serializers.ChoiceField(
        choices=[
            "bank_transfer",
            "pix",
            "boleto",
            "check",
            "cash",
            "credit_card",
            "debit_card",
            "other",
        ],
        required=False,
        default="bank_transfer",
    )
    bank_account = serializers.CharField(
        max_length=100, required=False, default="", allow_blank=True
    )
    notes = serializers.CharField(required=False, default="", allow_blank=True)
