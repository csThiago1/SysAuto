"""
Paddock Solutions — Accounts Receivable Service

ReceivableDocumentService — criacao, baixa e cancelamento de titulos a receber.
"""

import logging
from collections.abc import Iterable
from decimal import Decimal
from uuid import UUID, uuid5

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from .models import ReceivableDocument, ReceivableOrigin, ReceivableReceipt, ReceivableStatus

logger = logging.getLogger(__name__)

FREE_REFERENCE_NAMESPACE = UUID("6b8df08f-b8c0-4a2c-9f8c-1a67d0c1dc0d")


def normalize_free_reference_id(value: object, *, kind: str = "ref") -> str:
    """Normaliza referência livre para UUID.

    `ReceivableDocument.customer_id` é UUID por legado. Fluxos novos usam
    `Person` com PK inteiro; nesses casos geramos UUIDv5 determinístico para
    manter rastreabilidade sem alterar schema agora.
    """
    text = str(value or "").strip()
    if not text:
        return str(uuid5(FREE_REFERENCE_NAMESPACE, f"{kind}:empty"))
    try:
        return str(UUID(text))
    except ValueError:
        return str(uuid5(FREE_REFERENCE_NAMESPACE, f"{kind}:{text}"))


def resumo_das_os(os_ids: "Iterable[object]") -> dict[str, dict[str, object]]:
    """Número, placa, veículo e seguradora das OS dos títulos, numa consulta só.

    O título guarda só o id da OS (sem FK); a lista usa isto para mostrar o carro.
    """
    from apps.service_orders.models import ServiceOrder

    ids = {str(i) for i in os_ids if i}
    if not ids:
        return {}
    resumo: dict[str, dict[str, object]] = {}
    for os_ in ServiceOrder.objects.filter(pk__in=ids).select_related("insurer").only(
        "pk", "number", "plate", "make", "model", "insurer__name", "insurer__trade_name"
    ):
        seguradora = os_.insurer and (os_.insurer.trade_name or os_.insurer.name) or ""
        resumo[str(os_.pk)] = {
            "number": os_.number,
            "plate": os_.plate or "",
            "vehicle": " ".join(p for p in (os_.make, os_.model) if p),
            "insurer_name": seguradora,
        }
    return resumo


def os_ids_por_busca(termo: str) -> list[object]:
    """Ids das OS cuja placa contém o termo (sem hífen) ou cujo número é o termo."""
    from apps.service_orders.models import ServiceOrder

    placa = "".join(c for c in termo.upper() if c.isalnum())
    if not placa:
        return []
    filtro = Q(plate__icontains=placa)
    if termo.strip().isdigit():
        filtro |= Q(number=int(termo.strip()))
    return list(ServiceOrder.objects.filter(filtro).values_list("pk", flat=True)[:500])


class ReceivableDocumentService:
    """
    Servico de negocio para Contas a Receber.

    Centraliza criacao, baixa e cancelamento de titulos a receber.
    Regras de negocio ficam aqui — nunca nos ViewSets.
    """

    @classmethod
    @transaction.atomic
    def create_receivable(
        cls,
        *,
        customer_id: str,
        customer_name: str,
        description: str,
        amount: Decimal | str,
        due_date: "object",
        competence_date: "object",
        origin: str = ReceivableOrigin.MANUAL,
        service_order_id: str | None = None,
        document_number: str = "",
        cost_center_id: str | None = None,
        notes: str = "",
        fiscal_document: "object | None" = None,
        payer_type: str = "",
        category: str = "",
        empresa_id: "object | None" = None,
        user: "object",
    ) -> ReceivableDocument:
        """
        Cria novo titulo a receber.

        Define status inicial:
          - OVERDUE se due_date < hoje
          - OPEN caso contrario

        Args:
            customer_id: UUID do cliente (referencia livre — sem FK cross-schema).
            customer_name: Nome desnormalizado do cliente.
            description: Descricao do titulo.
            amount: Valor total do titulo (deve ser > 0).
            due_date: Data de vencimento.
            competence_date: Data de competencia.
            origin: Origem do titulo (MAN, OS, NFE, NFCE, NFSE).
            service_order_id: UUID da OS vinculada (opcional).
            document_number: Numero do documento fiscal (opcional).
            cost_center_id: UUID do centro de custo (opcional).
            notes: Observacoes (opcional).
            fiscal_document: FiscalDocument vinculado (opcional).
            payer_type: Quem paga (insurer/customer); vazio no título manual.
            category: services, parts, deductible ou full; vazio no título manual.
            user: Usuario criador.

        Returns:
            ReceivableDocument criado.

        Raises:
            ValidationError: Se amount <= 0.
        """
        amount_decimal = Decimal(str(amount))
        if amount_decimal <= 0:
            raise ValidationError({"amount": "O valor do titulo deve ser maior que zero."})

        today = timezone.localdate()
        initial_status = ReceivableStatus.OVERDUE if due_date < today else ReceivableStatus.OPEN

        document = ReceivableDocument.objects.create(
            customer_id=normalize_free_reference_id(customer_id, kind="customer"),
            customer_name=customer_name,
            description=description,
            amount=amount_decimal,
            due_date=due_date,
            competence_date=competence_date,
            origin=origin,
            service_order_id=service_order_id,
            document_number=document_number,
            cost_center_id=cost_center_id,
            notes=notes,
            status=initial_status,
            fiscal_document=fiscal_document,
            empresa_id=empresa_id,
            payer_type=payer_type,
            category=category,
            created_by=user,
        )

        logger.info(
            "ReceivableDocumentService.create_receivable: titulo %s criado — R$%s",
            document.id,
            amount_decimal,
        )
        return document

    @classmethod
    @transaction.atomic
    def create_from_billing(
        cls,
        order: "object",
        person: "object | None",
        billing_item: dict,
        fiscal_document: "object | None" = None,
    ) -> ReceivableDocument:
        """Cria titulo a receber a partir de um item de faturamento de OS.

        Converte os dados do billing_item (preview) para os parametros
        esperados por create_receivable().

        Args:
            order: ServiceOrder instance.
            person: Person do cliente (pode ser None).
            billing_item: Dict com keys: recipient_type, category, label,
                          amount, default_payment_method, default_payment_term_days.
            fiscal_document: FiscalDocument vinculado (opcional).

        Returns:
            ReceivableDocument criado.
        """
        category = billing_item.get("category", "full")
        is_services = category == "services"
        is_parts = category == "parts"
        origin = "NFSE" if is_services else ("NFE" if is_parts else "MAN")

        term_days = int(billing_item.get("default_payment_term_days", 0))
        today = timezone.localdate()
        due_date = today + timezone.timedelta(days=term_days)

        customer_id = str(person.pk) if person else str(getattr(order, "customer_uuid", "") or "")
        customer_name = (
            getattr(person, "full_name", None) or getattr(order, "customer_name", "") or ""
        )

        return cls.create_receivable(
            customer_id=customer_id,
            customer_name=customer_name,
            description=f"OS {getattr(order, 'number', '')} — {billing_item.get('label', category)}",
            amount=billing_item.get("amount", "0"),
            due_date=due_date,
            competence_date=today,
            origin=origin,
            service_order_id=str(order.pk),
            fiscal_document=fiscal_document,
            payer_type=billing_item.get("recipient_type", "customer"),
            category=category,
            empresa_id=billing_item.get("empresa_id"),
            user=getattr(order, "created_by", None),
        )

    @classmethod
    @transaction.atomic
    def record_receipt(
        cls,
        *,
        document_id: str,
        receipt_date: "object",
        amount: Decimal | str,
        payment_method: str = "pix",
        bank_account: str = "",
        notes: str = "",
        user: "object",
    ) -> ReceivableReceipt:
        """
        Registra baixa de recebimento — parcial ou total.

        Recalcula amount_received via aggregate para consistencia.
        Atualiza status do titulo apos cada baixa.
        Dispara lancamento contabil automatico via ReceivableAccountingService.

        Args:
            document_id: UUID do titulo a receber.
            receipt_date: Data do recebimento.
            amount: Valor a receber (deve ser > 0 e <= amount_remaining).
            payment_method: Forma de pagamento/recebimento.
            bank_account: Identificacao da conta bancaria (opcional).
            notes: Observacoes (opcional).
            user: Usuario que registrou o recebimento.

        Returns:
            ReceivableReceipt criado.

        Raises:
            ValidationError: Se valor invalido, titulo recebido ou cancelado.
        """
        amount_decimal = Decimal(str(amount))
        if amount_decimal <= 0:
            raise ValidationError({"amount": "O valor do recebimento deve ser maior que zero."})

        document = ReceivableDocument.objects.select_for_update().get(id=document_id)

        if document.status == ReceivableStatus.RECEIVED:
            raise ValidationError({"detail": "Titulo ja esta totalmente recebido."})
        if document.status == ReceivableStatus.CANCELLED:
            raise ValidationError({"detail": "Nao e possivel receber um titulo cancelado."})

        if amount_decimal > document.amount_remaining:
            raise ValidationError(
                {
                    "amount": (
                        f"Valor do recebimento (R${amount_decimal}) excede o saldo "
                        f"restante (R${document.amount_remaining})."
                    )
                }
            )

        receipt = ReceivableReceipt.objects.create(
            document=document,
            receipt_date=receipt_date,
            amount=amount_decimal,
            payment_method=payment_method,
            bank_account=bank_account,
            notes=notes,
            created_by=user,
        )

        cls._refresh_received(document)

        # Gerar lancamento contabil automatico
        # Idempotencia: nao cria lancamento se ja existe para este receipt (ex: retry Celery)
        if receipt.journal_entry_id:
            logger.info(
                "ReceivableDocumentService.record_receipt: journal_entry ja existe "
                "para receipt=%s, pulando",
                receipt.id,
            )
        else:
            try:
                from .accounting_service import ReceivableAccountingService

                entry = ReceivableAccountingService.post_receipt(receipt, document, user)
                if entry is not None:
                    receipt.journal_entry_id = entry.id
                    receipt.save(update_fields=["journal_entry_id", "updated_at"])
            except Exception as exc:
                logger.warning(
                    "ReceivableDocumentService.record_receipt: falha ao gerar lancamento "
                    "para receipt %s: %s",
                    receipt.id,
                    exc,
                )

        logger.info(
            "ReceivableDocumentService.record_receipt: recebimento %s registrado — "
            "titulo %s status=%s",
            receipt.id,
            document.id,
            document.status,
        )
        return receipt

    @staticmethod
    def _refresh_received(document: ReceivableDocument) -> None:
        """Recalcula recebido (soma das baixas ativas) e status do titulo — ponto unico."""
        received = document.receipts.filter(is_active=True).aggregate(total=Sum("amount"))[
            "total"
        ] or Decimal("0.00")
        document.amount_received = received
        if received >= document.amount:
            document.status = ReceivableStatus.RECEIVED
        elif received > 0:
            document.status = ReceivableStatus.PARTIAL
        elif document.due_date < timezone.localdate():
            document.status = ReceivableStatus.OVERDUE
        else:
            document.status = ReceivableStatus.OPEN
        document.save(update_fields=["amount_received", "status", "updated_at"])

    @staticmethod
    def _deactivate_receipt(receipt: ReceivableReceipt, *, reason: str, user: "object") -> None:
        """Desativa uma baixa e estorna o lancamento contabil dela.

        Falha no estorno contabil propaga: quem chama esta em transacao e desfaz tudo.
        """
        if receipt.journal_entry_id:
            from apps.accounting.models.journal_entry import JournalEntry
            from apps.accounting.services.journal_entry_service import JournalEntryService

            entry = JournalEntry.objects.filter(id=receipt.journal_entry_id).first()
            if entry is None:
                raise ValidationError({"detail": "Lancamento contabil da baixa nao encontrado."})
            # ja estornado a mao na contabilidade: falta so desativar a baixa
            if not entry.is_reversed:
                JournalEntryService.reverse_entry(
                    entry=entry,
                    user=user,
                    description=f"Estorno de recebimento {entry.number}: {reason}",
                )

        receipt.is_active = False
        receipt.reversed_at = timezone.now()
        receipt.reversed_by = user
        receipt.reverse_reason = reason
        receipt.save(
            update_fields=[
                "is_active",
                "reversed_at",
                "reversed_by",
                "reverse_reason",
                "updated_at",
            ]
        )

    @classmethod
    @transaction.atomic
    def reverse_receipt(
        cls,
        *,
        document_id: str,
        receipt_id: str,
        reason: str,
        user: "object",
    ) -> ReceivableDocument:
        """
        Estorna uma baixa: ela fica inativa (nunca apagada), o lancamento contabil
        e estornado e o recebido e o status do titulo sao recalculados.

        Args:
            document_id: UUID do titulo a receber.
            receipt_id: UUID da baixa, que precisa ser desse titulo.
            reason: Motivo do estorno (obrigatorio).
            user: Usuario que estornou.

        Returns:
            ReceivableDocument recalculado.

        Raises:
            ValidationError: Se motivo vazio, titulo cancelado, baixa ja estornada
                ou se o estorno contabil falhar.
        """
        reason = reason.strip()
        if not reason:
            raise ValidationError({"detail": "O motivo do estorno e obrigatorio."})

        document = ReceivableDocument.objects.select_for_update().get(id=document_id)
        receipt = document.receipts.select_for_update().get(id=receipt_id)

        if document.status == ReceivableStatus.CANCELLED:
            raise ValidationError(
                {"detail": "Nao e possivel estornar baixa de um titulo cancelado."}
            )
        if not receipt.is_active:
            raise ValidationError({"detail": "Esta baixa ja foi estornada."})

        cls._deactivate_receipt(receipt, reason=reason, user=user)
        cls._refresh_received(document)

        logger.info(
            "ReceivableDocumentService.reverse_receipt: recebimento %s estornado — "
            "titulo %s status=%s",
            receipt.id,
            document.id,
            document.status,
        )
        return document

    @classmethod
    @transaction.atomic
    def record_receipts_batch(
        cls,
        *,
        document_ids: list[str],
        receipt_date: "object",
        payment_method: str = "pix",
        bank_account: str = "",
        notes: str = "",
        user: "object",
    ) -> list[ReceivableReceipt]:
        """
        Baixa varios titulos pelo saldo, com a mesma data, forma e conta. Tudo ou nada.

        Args:
            document_ids: UUIDs dos titulos (repetidos contam uma vez).
            receipt_date: Data do recebimento.
            payment_method: Forma de pagamento/recebimento.
            bank_account: Identificacao da conta bancaria (opcional).
            notes: Observacoes (opcional).
            user: Usuario que registrou os recebimentos.

        Returns:
            Lista de ReceivableReceipt criados, um por titulo.

        Raises:
            ValidationError: Se algum titulo nao existe, esta inativo, recebido,
                cancelado ou sem saldo.
        """
        ids = {str(document_id) for document_id in document_ids}
        # trava em ordem de id: dois lotes com os mesmos titulos nao se travam um ao outro
        documents = list(
            ReceivableDocument.objects.select_for_update()
            .filter(id__in=ids, is_active=True)
            .order_by("id")
        )
        missing = len(ids) - len(documents)
        if missing:
            raise ValidationError({"detail": f"{missing} titulo(s) do lote nao encontrado(s)."})

        blocked = sum(
            1
            for document in documents
            if document.status in (ReceivableStatus.RECEIVED, ReceivableStatus.CANCELLED)
            or document.amount_remaining <= 0
        )
        if blocked:
            message = f"{blocked} titulo(s) do lote ja recebido(s), cancelado(s) ou sem saldo."
            raise ValidationError({"detail": message})

        return [
            cls.record_receipt(
                document_id=str(document.id),
                receipt_date=receipt_date,
                amount=document.amount_remaining,
                payment_method=payment_method,
                bank_account=bank_account,
                notes=notes,
                user=user,
            )
            for document in documents
        ]

    @classmethod
    @transaction.atomic
    def cancel_receivable(
        cls,
        *,
        document_id: str,
        reason: str,
        user: "object",
    ) -> ReceivableDocument:
        """
        Cancela titulo a receber.

        Nao permite cancelar titulo ja recebido ou ja cancelado.
        Estorna e desativa as baixas ativas e zera o recebido.

        Args:
            document_id: UUID do titulo a receber.
            reason: Motivo do cancelamento.
            user: Usuario que cancelou.

        Returns:
            ReceivableDocument cancelado.

        Raises:
            ValidationError: Se titulo ja recebido, ja cancelado ou se o estorno
                contabil de alguma baixa falhar (nada e gravado).
        """
        document = ReceivableDocument.objects.select_for_update().get(id=document_id)

        if document.status == ReceivableStatus.RECEIVED:
            raise ValidationError({"detail": "Nao e possivel cancelar um titulo ja recebido."})
        if document.status == ReceivableStatus.CANCELLED:
            raise ValidationError({"detail": "Titulo ja esta cancelado."})

        # Estorna e desativa as baixas ja realizadas (titulos PARTIAL)
        for receipt in document.receipts.filter(is_active=True):
            cls._deactivate_receipt(receipt, reason=f"Titulo cancelado: {reason}"[:200], user=user)

        document.amount_received = Decimal("0.00")
        document.status = ReceivableStatus.CANCELLED
        document.cancelled_at = timezone.now()
        document.cancelled_by = user
        document.cancel_reason = reason
        document.save(
            update_fields=[
                "amount_received",
                "status",
                "cancelled_at",
                "cancelled_by",
                "cancel_reason",
                "updated_at",
            ]
        )

        logger.info(
            "ReceivableDocumentService.cancel_receivable: titulo %s cancelado por %s",
            document.id,
            getattr(user, "id", user),
        )
        return document

    @classmethod
    @transaction.atomic
    def create_installments(
        cls, base_data: dict, num_parcelas: int, interval_days: int = 30, user: "object" = None
    ) -> list:
        """Cria N titulos a receber com vencimentos escalonados.

        Divide o valor total em parcelas iguais, ajustando centavos
        na ultima parcela para garantir que a soma bata exatamente.

        Args:
            base_data: Dict com campos de CreateReceivableDocumentSerializer.validated_data.
            num_parcelas: Quantidade de parcelas (1-12).
            interval_days: Intervalo em dias entre vencimentos (default 30).
            user: Usuario criador.

        Returns:
            Lista de ReceivableDocument criados.
        """
        from datetime import timedelta
        from decimal import ROUND_HALF_UP

        total = Decimal(str(base_data["amount"]))
        valor_parcela = (total / num_parcelas).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        valor_ultima = total - (valor_parcela * (num_parcelas - 1))

        parcelas: list = []
        for i in range(num_parcelas):
            data = {**base_data}
            data["amount"] = valor_ultima if i == num_parcelas - 1 else valor_parcela
            data["due_date"] = base_data["due_date"] + timedelta(days=i * interval_days)
            data["description"] = f"{base_data['description']} ({i + 1}/{num_parcelas})"
            doc_number = base_data.get("document_number", "")
            data["document_number"] = f"{doc_number}-{i + 1}" if doc_number else f"P{i + 1}"
            parcelas.append(cls.create_receivable(**data, user=user))
        return parcelas

    @classmethod
    def refresh_overdue_status(cls) -> int:
        """
        Atualiza status de titulos em aberto ou parcialmente recebidos com vencimento passado.

        Usa queryset.update() para performance — evita carregar cada objeto em memoria.

        Returns:
            Numero de titulos atualizados para OVERDUE.
        """
        today = timezone.localdate()
        count = ReceivableDocument.objects.filter(
            status__in=[ReceivableStatus.OPEN, ReceivableStatus.PARTIAL],
            due_date__lt=today,
            is_active=True,
        ).update(status=ReceivableStatus.OVERDUE)

        if count:
            logger.info(
                "ReceivableDocumentService.refresh_overdue_status: %d titulos atualizados "
                "para OVERDUE",
                count,
            )
        return count
