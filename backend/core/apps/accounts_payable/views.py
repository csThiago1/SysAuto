"""
Paddock Solutions — Accounts Payable Views

ViewSets para Contas a Pagar.
Regras de negocio ficam em services.py — nunca aqui.
"""

import logging
from decimal import Decimal
from typing import Any

from django.db.models import Count, F, Q, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import filters, parsers, status
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.viewsets import ModelViewSet

from apps.accounting.services.account_suggestion_service import remember as remember_account
from apps.authentication.permissions import IsConsultantOrAbove, IsManagerOrAbove

from . import boleto
from .filters import PayableDocumentFilter
from .models import DocumentStatus, PayableCategory, PayableDocument
from .serializers import (
    CreatePayableDocumentSerializer,
    CreateSeriesSerializer,
    PayableCategorySerializer,
    PayableDocumentListSerializer,
    PayableDocumentSerializer,
    PayablePaymentSerializer,
    RecordPaymentBatchSerializer,
    RecordPaymentSerializer,
    ReopenBatchSerializer,
    ReversePaymentSerializer,
)
from .services import PayableDocumentService

logger = logging.getLogger(__name__)


class SupplierViewSet(ModelViewSet):
    """Endpoint deprecated — use /api/v1/persons/?role=SUPPLIER."""

    authentication_classes: list = []
    permission_classes: list = []
    queryset = PayableDocument.objects.none()
    serializer_class = PayableDocumentSerializer  # nunca usado, 410 antes

    def list(self, request, *args, **kwargs):
        return self._gone()

    def retrieve(self, request, *args, **kwargs):
        return self._gone()

    def create(self, request, *args, **kwargs):
        return self._gone()

    def update(self, request, *args, **kwargs):
        return self._gone()

    def partial_update(self, request, *args, **kwargs):
        return self._gone()

    def destroy(self, request, *args, **kwargs):
        return self._gone()

    @action(detail=True, methods=["get", "post"], url_path="contacts")
    def contacts(self, request, pk: str | None = None):
        return self._gone()

    @staticmethod
    def _gone() -> Response:
        return Response(
            {"detail": "Endpoint movido. Use /api/v1/persons/?role=SUPPLIER"},
            status=status.HTTP_410_GONE,
            headers={"Link": "</api/v1/persons/?role=SUPPLIER>; rel=successor-version"},
        )


class PayableDocumentViewSet(ModelViewSet):
    """
    Gestao de titulos a pagar.

    list          GET  /accounts-payable/documents/            → PayableDocumentListSerializer
    retrieve      GET  /accounts-payable/documents/{id}/       → PayableDocumentSerializer
    create        POST /accounts-payable/documents/            → CreatePayableDocumentSerializer
    update        PUT  /accounts-payable/documents/{id}/       → 405 se status != 'open'
    partial_update PATCH /accounts-payable/documents/{id}/     → 405 se status != 'open'
    destroy       DELETE /accounts-payable/documents/{id}/     → 405 (usar cancel)
    pay           POST /accounts-payable/documents/{id}/pay/   → RecordPaymentSerializer
    cancel        POST /accounts-payable/documents/{id}/cancel/ → {"reason": "..."}
    """

    queryset = (
        PayableDocument.objects.filter(is_active=True)
        .select_related("supplier", "cost_center", "cancelled_by", "empresa", "category")
        .prefetch_related("payments")
    )
    permission_classes = [IsAuthenticated, IsConsultantOrAbove]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_class = PayableDocumentFilter
    search_fields = ["description", "document_number", "supplier__full_name"]
    ordering_fields = ["due_date", "amount", "status", "created_at"]
    ordering = ["due_date"]

    @staticmethod
    def _remember_account(document: PayableDocument) -> None:
        """
        Memoriza descricao → conta de despesa como regra de sugestao.

        A escolha do humano vira regra permanente: o mesmo item nunca mais
        precisa de LLM. Falha aqui nunca derruba o salvamento do titulo.
        """
        if not document.description or document.expense_account_id is None:
            return
        try:
            remember_account(document.description, document.expense_account)
        except Exception as exc:
            logger.warning("Falha ao memorizar sugestao de conta: %s", type(exc).__name__)

    def get_serializer_class(self) -> type:
        """Retorna serializer adequado para cada acao."""
        if self.action == "list":
            return PayableDocumentListSerializer
        if self.action == "create":
            return CreatePayableDocumentSerializer
        if self.action == "pay":
            return RecordPaymentSerializer
        return PayableDocumentSerializer

    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """
        Cria novo titulo a pagar via PayableDocumentService.

        Args:
            request: Request com dados do titulo.

        Returns:
            Response com PayableDocumentSerializer do titulo criado.
        """
        serializer = CreatePayableDocumentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        document = PayableDocumentService.create_payable(
            supplier_id=str(data["supplier_id"]),
            description=data["description"],
            amount=data["amount"],
            due_date=data["due_date"],
            competence_date=data["competence_date"],
            document_number=data.get("document_number", ""),
            origin=data.get("origin", "MAN"),
            cost_center_id=str(data["cost_center_id"]) if data.get("cost_center_id") else None,
            expense_account_id=(
                str(data["expense_account_id"]) if data.get("expense_account_id") else None
            ),
            notes=data.get("notes", ""),
            empresa_id=data.get("empresa_id"),
            category_id=data.get("category_id"),
            barcode=data.get("barcode", ""),
            paid_on=data.get("paid_on"),
            user=request.user,
        )

        self._remember_account(document)

        out_serializer = PayableDocumentSerializer(document)
        return Response(out_serializer.data, status=status.HTTP_201_CREATED)

    def update(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Edicao permitida apenas para titulos em aberto."""
        document = self.get_object()
        if document.status not in ("open", "overdue"):
            return Response(
                {"detail": "Apenas titulos em aberto podem ser editados."},
                status=status.HTTP_405_METHOD_NOT_ALLOWED,
            )
        response = super().update(request, *args, **kwargs)
        self._remember_account(self.get_object())
        return response

    def partial_update(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Edicao parcial permitida apenas para titulos em aberto."""
        document = self.get_object()
        if document.status not in ("open", "overdue"):
            return Response(
                {"detail": "Apenas titulos em aberto podem ser editados."},
                status=status.HTTP_405_METHOD_NOT_ALLOWED,
            )
        response = super().partial_update(request, *args, **kwargs)
        self._remember_account(self.get_object())
        return response

    def destroy(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """DELETE desabilitado — use a acao cancel."""
        return Response(
            {"detail": "Exclusao nao permitida. Use a acao /cancel/ para cancelar o titulo."},
            status=status.HTTP_405_METHOD_NOT_ALLOWED,
        )

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    @action(detail=False, methods=["get"], url_path="summary")
    def summary(self, request: Request) -> Response:
        """
        Totais dos cartoes da lista, somados no banco sobre todos os titulos ativos.

        GET /accounts-payable/documents/summary/

        Args:
            request: Request autenticado.

        Returns:
            Response com total_open, total_overdue, settled_this_month, due_today e as
            contagens overdue_count e due_today_count.
        """
        today = timezone.localdate()
        remaining = F("amount") - F("amount_paid")
        is_open = Q(status__in=[DocumentStatus.OPEN, DocumentStatus.PARTIAL])
        totals = self.get_queryset().aggregate(
            total_open=Sum(remaining, filter=is_open),
            total_overdue=Sum(
                remaining,
                filter=Q(due_date__lt=today)
                & ~Q(status__in=[DocumentStatus.PAID, DocumentStatus.CANCELLED]),
            ),
            settled_this_month=Sum(
                "amount_paid",
                filter=Q(
                    status=DocumentStatus.PAID,
                    due_date__year=today.year,
                    due_date__month=today.month,
                ),
            ),
            due_today=Sum(remaining, filter=is_open & Q(due_date=today)),
        )
        counts = self.get_queryset().aggregate(
            overdue_count=Count("pk", filter=is_open & Q(due_date__lt=today)),
            due_today_count=Count("pk", filter=is_open & Q(due_date=today)),
        )
        return Response(
            {key: str(value or Decimal("0.00")) for key, value in totals.items()}
            | {key: str(value) for key, value in counts.items()}
        )

    @action(
        detail=False,
        methods=["post"],
        url_path="installments",
        permission_classes=[IsAuthenticated, IsManagerOrAbove],
    )
    def create_installments_action(self, request: Request) -> Response:
        """
        Parcelado mensal (mesmo dia) ou assinatura.

        POST /accounts-payable/documents/installments/
        Body: campos de CreatePayableDocumentSerializer + num_parcelas + mode
        (total | per_installment | subscription)

        Args:
            request: Request com dados base do titulo + num_parcelas e mode.

        Returns:
            Response com lista de PayableDocumentListSerializer dos titulos criados.
        """
        serializer = CreateSeriesSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        base_data = dict(serializer.validated_data)
        count = base_data.pop("num_parcelas")
        mode = base_data.pop("mode", "total")
        base_data["supplier_id"] = str(base_data["supplier_id"])
        for key in ("cost_center_id", "expense_account_id"):
            if base_data.get(key):
                base_data[key] = str(base_data[key])

        parcelas = PayableDocumentService.create_series(
            base_data=base_data, count=count, mode=mode, user=request.user
        )
        return Response(
            PayableDocumentListSerializer(parcelas, many=True).data,
            status=status.HTTP_201_CREATED,
        )

    @action(
        methods=["post"],
        detail=True,
        url_path="pay",
        permission_classes=[IsAuthenticated, IsManagerOrAbove],
    )
    def pay(self, request: Request, pk: str | None = None) -> Response:
        """
        Registra pagamento (baixa) de titulo a pagar.

        POST /accounts-payable/documents/{id}/pay/
        Body: { payment_date, amount, payment_method, bank_account, notes }

        Args:
            request: Request com dados do pagamento.
            pk: UUID do titulo a pagar.

        Returns:
            Response com dados do pagamento registrado.
        """
        serializer = RecordPaymentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        payment = PayableDocumentService.record_payment(
            document_id=str(pk),
            payment_date=data["payment_date"],
            amount=data["amount"],
            payment_method=data.get("payment_method", "bank_transfer"),
            bank_account=data.get("bank_account", ""),
            notes=data.get("notes", ""),
            user=request.user,
        )

        return Response(
            PayablePaymentSerializer(payment).data,
            status=status.HTTP_201_CREATED,
        )

    @action(
        methods=["post"],
        detail=True,
        url_path="cancel",
        permission_classes=[IsAuthenticated, IsManagerOrAbove],
    )
    def cancel(self, request: Request, pk: str | None = None) -> Response:
        """
        Cancela titulo a pagar.

        POST /accounts-payable/documents/{id}/cancel/
        Body: { "reason": "..." }

        Args:
            request: Request com motivo do cancelamento.
            pk: UUID do titulo a pagar.

        Returns:
            Response com PayableDocumentSerializer do titulo cancelado.
        """
        reason = request.data.get("reason", "")
        if not reason:
            return Response(
                {"reason": "O motivo do cancelamento e obrigatorio."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        document = PayableDocumentService.cancel_payable(
            document_id=str(pk),
            reason=reason,
            user=request.user,
        )

        return Response(PayableDocumentSerializer(document).data)

    @action(
        methods=["post"],
        detail=False,
        url_path="pay-batch",
        permission_classes=[IsAuthenticated, IsManagerOrAbove],
    )
    def pay_batch(self, request: Request) -> Response:
        """
        Paga varios titulos pelo saldo numa transacao so (todos ou nenhum).

        POST /accounts-payable/documents/pay-batch/
        Body: { document_ids, payment_date, payment_method, bank_account, notes }
        """
        serializer = RecordPaymentBatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payments = PayableDocumentService.record_payments_batch(
            **serializer.validated_data, user=request.user
        )
        return Response(
            {
                "count": len(payments),
                "total": str(sum((p.amount for p in payments), Decimal("0.00"))),
                "payments": PayablePaymentSerializer(payments, many=True).data,
            },
            status=status.HTTP_201_CREATED,
        )

    @action(
        methods=["post"],
        detail=False,
        url_path="reopen-batch",
        permission_classes=[IsAuthenticated, IsManagerOrAbove],
    )
    def reopen_batch(self, request: Request) -> Response:
        """
        Reabre varios titulos estornando as baixas ativas deles (todos ou nenhum).

        POST /accounts-payable/documents/reopen-batch/
        Body: { document_ids, reason }
        """
        serializer = ReopenBatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        documents = PayableDocumentService.reopen_batch(
            **serializer.validated_data, user=request.user
        )
        return Response({"count": len(documents)})

    @action(
        methods=["post"],
        detail=True,
        url_path=r"payments/(?P<payment_id>[0-9a-f-]{36})/reverse",
        permission_classes=[IsAuthenticated, IsManagerOrAbove],
    )
    def reverse_payment(
        self, request: Request, pk: str | None = None, payment_id: str | None = None
    ) -> Response:
        """
        Estorna uma baixa do titulo (fica inativa, nunca apagada).

        POST /accounts-payable/documents/{id}/payments/{payment_id}/reverse/
        Body: { "reason": "..." }
        """
        document = self.get_object()
        get_object_or_404(document.payments, id=payment_id)
        serializer = ReversePaymentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        PayableDocumentService.reverse_payment(
            document_id=str(document.id),
            payment_id=str(payment_id),
            reason=serializer.validated_data["reason"],
            user=request.user,
        )
        return Response(PayableDocumentSerializer(self.get_object()).data)

    @extend_schema(request=OpenApiTypes.BINARY, responses=OpenApiTypes.OBJECT)
    @action(
        methods=["post"],
        detail=False,
        url_path="read-boleto",
        parser_classes=[parsers.MultiPartParser],
    )
    def read_boleto(self, request: Request) -> Response:
        """
        Le o boleto de um PDF ou foto e aponta a conta em aberto a que ele pertence.

        POST /accounts-payable/documents/read-boleto/  multipart: file
        Nao grava nada: devolve o codigo conferido, o beneficiario impresso, a conta que ja
        tem este codigo (se houver) e as contas em aberto sem boleto que podem ser dele.
        """
        arquivo = request.FILES.get("file")
        if arquivo is None or arquivo.content_type not in boleto.TIPOS_ACEITOS:
            return Response(
                {"detail": "Envie o boleto em PDF ou foto (JPG/PNG)."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if arquivo.size > boleto.TAMANHO_MAXIMO:
            return Response(
                {"detail": "Arquivo grande demais (limite de 4 MB)."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        impresso = boleto.extrair(arquivo.read(), arquivo.content_type)
        lido = boleto.ler_codigo(impresso["codigo"])
        contas = boleto.contas_do_boleto(lido, impresso["beneficiario_cnpj"])
        candidatas = PayableDocumentListSerializer(contas["candidatas"], many=True).data
        for item, doc in zip(candidatas, contas["candidatas"]):
            item["beneficiario_confere"] = contas["confere"][doc.id]
        return Response(
            {
                "codigo": lido.codigo if lido else "",
                "valido": lido is not None,
                "valor": str(lido.valor) if lido and lido.valor else None,
                "vencimento": lido.vencimento if lido else None,
                "beneficiario_nome": boleto.nome_do_cadastro(impresso["beneficiario_cnpj"])
                or impresso.get("beneficiario_nome", ""),
                "beneficiario_cnpj": impresso["beneficiario_cnpj"],
                "ja_lancado": (
                    PayableDocumentListSerializer(contas["ja_lancado"]).data
                    if contas["ja_lancado"]
                    else None
                ),
                "candidatas": candidatas,
                "exata": contas["exata"],
                "documento": impresso.get("documento", ""),
                "parcela": int(impresso.get("parcela") or 0) or None,
                "parcelas": int(impresso.get("parcelas") or 0) or None,
            }
        )


class PayableCategoryViewSet(ModelViewSet):
    """
    Categorias de despesa do Contas a Pagar.

    GET/POST /accounts-payable/categories/ ; PATCH /{id}/ ; DELETE /{id}/ desativa.
    """

    serializer_class = PayableCategorySerializer
    permission_classes = [IsAuthenticated, IsConsultantOrAbove]
    queryset = PayableCategory.objects.filter(is_active=True)
    pagination_class = None
    http_method_names = ["get", "post", "patch", "delete"]

    def perform_destroy(self, instance: PayableCategory) -> None:
        """Nunca apaga: so desativa (titulos antigos continuam com a categoria)."""
        instance.is_active = False
        instance.save(update_fields=["is_active", "updated_at"])
