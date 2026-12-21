"""
Paddock Solutions — Accounts Payable Service

PayableDocumentService — criacao, baixa e cancelamento de titulos a pagar.
"""

import calendar
import logging
import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from .models import DocumentStatus, PayableDocument, PayableOrigin, PayablePayment

logger = logging.getLogger(__name__)

SeriesMode = Literal["total", "per_installment", "subscription"]


def normalize_name(name: str) -> str:
    """Nome de fornecedor como o findscar grava: maiúsculas e espaços colapsados."""
    return re.sub(r"\s+", " ", (name or "").strip()).upper()


def supplier_from_name(name: str) -> "object":
    """Fornecedor pelo nome digitado; cria PJ só com o nome se ainda não existe.

    Casa com ``full_name`` ou ``fantasy_name`` (sem diferença de maiúsculas/espaços) entre
    as pessoas que já têm o papel de fornecedor.

    Raises:
        ValidationError: Se o nome vier vazio.
    """
    from apps.persons.models import Person, PersonRole, RolePessoa, TipoPessoa

    nome = normalize_name(name)
    if not nome:
        raise ValidationError({"supplier_name": "Informe o fornecedor."})
    for person in Person.objects.filter(roles__role=RolePessoa.FORNECEDOR).only(
        "id", "full_name", "fantasy_name"
    ):
        if nome in (normalize_name(person.full_name), normalize_name(person.fantasy_name)):
            return person
    person = Person.objects.create(person_kind=TipoPessoa.JURIDICA, full_name=nome[:200])
    PersonRole.objects.create(person=person, role=RolePessoa.FORNECEDOR)
    return person


def supplier_from_cnpj(cnpj: str, name: str) -> "object":
    """Fornecedor pelo CNPJ (busca pelo hash); cria PJ com o CNPJ se ainda não existe."""
    from apps.persons.models import Person, PersonDocument, PersonRole, RolePessoa, TipoPessoa
    from apps.persons.utils import sha256_hex

    if cnpj:
        doc = (
            PersonDocument.objects.filter(doc_type="CNPJ", value_hash=sha256_hex(cnpj))
            .select_related("person")
            .first()
        )
        if doc:
            PersonRole.objects.get_or_create(person=doc.person, role=RolePessoa.FORNECEDOR)
            return doc.person
    person = Person.objects.create(
        person_kind=TipoPessoa.JURIDICA, full_name=(name or cnpj or "FORNECEDOR")[:200]
    )
    PersonRole.objects.create(person=person, role=RolePessoa.FORNECEDOR)
    if cnpj:
        PersonDocument.objects.create(
            person=person, doc_type="CNPJ", value=cnpj, value_hash=sha256_hex(cnpj),
            is_primary=True,
        )
    return person


def add_months(d: date, n: int) -> date:
    """Mesmo dia ``n`` meses depois, limitado ao último dia do mês (31/01 + 1 → 28/02)."""
    month = d.month - 1 + n
    year, month = d.year + month // 12, month % 12 + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


class PayableDocumentService:
    """
    Servico de negocio para Contas a Pagar.

    Centraliza criacao, baixa e cancelamento de titulos a pagar.
    Regras de negocio ficam aqui — nunca nos ViewSets.
    """

    @classmethod
    @transaction.atomic
    def create_payable(
        cls,
        *,
        supplier_id: str,
        description: str,
        amount: Decimal | str,
        due_date: "object",
        competence_date: "object",
        document_number: str = "",
        origin: str = PayableOrigin.MANUAL,
        cost_center_id: str | None = None,
        expense_account_id: str | None = None,
        notes: str = "",
        empresa_id: "object | None" = None,
        category_id: "object | None" = None,
        barcode: str = "",
        paid_on: "date | None" = None,
        needs_review: bool = False,
        nota_recebida_id: "object | None" = None,
        nfe_entrada_id: "object | None" = None,
        user: "object",
    ) -> PayableDocument:
        """
        Cria novo titulo a pagar.

        A conta de despesa vazia herda a conta padrao da categoria. ``paid_on`` cria o
        titulo ja pago (baixa do total nessa data, forma "nao informada").

        Define status inicial:
          - OVERDUE se due_date < hoje
          - OPEN caso contrario

        Args:
            supplier_id: UUID do fornecedor.
            description: Descricao do titulo.
            amount: Valor total do titulo (deve ser > 0).
            due_date: Data de vencimento.
            competence_date: Data de competencia.
            document_number: Numero do documento (opcional).
            origin: Origem do titulo (MAN, FOLHA, NFE_E, AUTO).
            cost_center_id: UUID do centro de custo (opcional).
            notes: Observacoes (opcional).
            user: Usuario criador.

        Returns:
            PayableDocument criado.

        Raises:
            ValidationError: Se amount <= 0 ou supplier nao encontrado.
        """
        amount_decimal = Decimal(str(amount))
        if amount_decimal <= 0:
            raise ValidationError({"amount": "O valor do titulo deve ser maior que zero."})

        from apps.persons.models import Person

        try:
            supplier = Person.objects.get(id=supplier_id, roles__role="SUPPLIER")
        except Person.DoesNotExist:
            raise ValidationError({"supplier_id": f"Fornecedor {supplier_id} nao encontrado."})

        if category_id and not expense_account_id:
            from .models import PayableCategory

            category = PayableCategory.objects.filter(id=category_id, is_active=True).first()
            if category is None:
                raise ValidationError({"category_id": "Categoria nao encontrada."})
            if category.default_expense_account_id:
                expense_account_id = str(category.default_expense_account_id)

        today = timezone.localdate()
        initial_status = DocumentStatus.OVERDUE if due_date < today else DocumentStatus.OPEN

        document = PayableDocument.objects.create(
            category_id=category_id,
            barcode=barcode,
            needs_review=needs_review,
            nota_recebida_id=nota_recebida_id,
            nfe_entrada_id=nfe_entrada_id,
            supplier=supplier,
            description=description,
            amount=amount_decimal,
            due_date=due_date,
            competence_date=competence_date,
            document_number=document_number,
            origin=origin,
            cost_center_id=cost_center_id,
            expense_account_id=expense_account_id,
            notes=notes,
            empresa_id=empresa_id,
            status=initial_status,
            created_by=user,
        )

        logger.info(
            "PayableDocumentService.create_payable: titulo %s criado — R$%s",
            document.id,
            amount_decimal,
        )

        # Gera lançamento de reconhecimento de despesa se expense_account informado
        if expense_account_id:
            try:
                from .accounting_service import PayableAccountingService

                PayableAccountingService.post_expense_recognition(document, user)
            except Exception as exc:
                logger.warning(
                    "Erro ao gerar lançamento de despesa para titulo %s: %s",
                    document.id,
                    exc,
                )

        if paid_on:
            cls.record_payment(
                document_id=str(document.id),
                payment_date=paid_on,
                amount=amount_decimal,
                payment_method="other",
                user=user,
            )
            document.refresh_from_db()

        return document

    @classmethod
    @transaction.atomic
    def record_payment(
        cls,
        *,
        document_id: str,
        payment_date: "object",
        amount: Decimal | str,
        payment_method: str = "bank_transfer",
        bank_account: str = "",
        notes: str = "",
        user: "object",
    ) -> PayablePayment:
        """
        Registra baixa de pagamento — parcial ou total.

        Recalcula amount_paid via aggregate para consistencia.
        Atualiza status do titulo apos cada baixa.
        Dispara lancamento contabil automatico via PayableAccountingService.

        Args:
            document_id: UUID do titulo a pagar.
            payment_date: Data do pagamento.
            amount: Valor a pagar (deve ser > 0 e <= amount_remaining).
            payment_method: Forma de pagamento.
            bank_account: Identificacao da conta bancaria (opcional).
            notes: Observacoes (opcional).
            user: Usuario que registrou o pagamento.

        Returns:
            PayablePayment criado.

        Raises:
            ValidationError: Se valor invalido, titulo pago ou cancelado.
        """
        amount_decimal = Decimal(str(amount))
        if amount_decimal <= 0:
            raise ValidationError({"amount": "O valor do pagamento deve ser maior que zero."})

        document = PayableDocument.objects.select_for_update().get(id=document_id)

        if document.status == DocumentStatus.PAID:
            raise ValidationError({"detail": "Titulo ja esta totalmente pago."})
        if document.status == DocumentStatus.CANCELLED:
            raise ValidationError({"detail": "Nao e possivel pagar um titulo cancelado."})

        if amount_decimal > document.amount_remaining:
            raise ValidationError(
                {
                    "amount": (
                        f"Valor do pagamento (R${amount_decimal}) excede o saldo "
                        f"restante (R${document.amount_remaining})."
                    )
                }
            )

        payment = PayablePayment.objects.create(
            document=document,
            payment_date=payment_date,
            amount=amount_decimal,
            payment_method=payment_method,
            bank_account=bank_account,
            notes=notes,
            created_by=user,
        )

        cls._refresh_paid(document)

        # Gerar lancamento contabil automatico
        # Idempotencia: nao cria lancamento se ja existe para este payment (ex: retry Celery)
        if payment.journal_entry_id:
            logger.info(
                "PayableDocumentService.record_payment: journal_entry ja existe "
                "para payment=%s, pulando",
                payment.id,
            )
        else:
            try:
                from .accounting_service import PayableAccountingService

                entry = PayableAccountingService.post_payment(payment, document, user)
                if entry is not None:
                    payment.journal_entry_id = entry.id
                    payment.save(update_fields=["journal_entry_id", "updated_at"])
            except Exception as exc:
                logger.warning(
                    "PayableDocumentService.record_payment: falha ao gerar lancamento "
                    "para payment %s: %s",
                    payment.id,
                    exc,
                )

        logger.info(
            "PayableDocumentService.record_payment: pagamento %s registrado — "
            "titulo %s status=%s",
            payment.id,
            document.id,
            document.status,
        )
        return payment

    @classmethod
    @transaction.atomic
    def cancel_payable(
        cls,
        *,
        document_id: str,
        reason: str,
        user: "object",
    ) -> PayableDocument:
        """
        Cancela titulo a pagar.

        Nao permite cancelar titulo ja pago ou ja cancelado.

        Args:
            document_id: UUID do titulo a pagar.
            reason: Motivo do cancelamento.
            user: Usuario que cancelou.

        Returns:
            PayableDocument cancelado.

        Raises:
            ValidationError: Se titulo ja pago ou ja cancelado.
        """
        document = PayableDocument.objects.select_for_update().get(id=document_id)

        if document.status == DocumentStatus.CANCELLED:
            raise ValidationError({"detail": "Titulo ja esta cancelado."})
        active = list(document.payments.select_for_update().filter(is_active=True))
        if document.status == DocumentStatus.PAID:
            # pago so com baixas do findscar (sem lancamento): desfaz a baixa e cancela
            if not active or any(not p.imported for p in active):
                raise ValidationError({"detail": "Nao e possivel cancelar um titulo ja pago."})
            for payment in active:
                cls._deactivate_payment(payment, reason=reason, user=user)
            cls._refresh_paid(document)

        # Estorna lancamentos contabeis das baixas ja realizadas (titulos PARTIAL)
        payments_with_entries = document.payments.filter(
            is_active=True, journal_entry_id__isnull=False
        )
        for payment in payments_with_entries:
            try:
                from apps.accounting.models.journal_entry import JournalEntry
                from apps.accounting.services.journal_entry_service import JournalEntryService

                entry = JournalEntry.objects.get(id=payment.journal_entry_id)
                JournalEntryService.reverse_entry(
                    entry=entry,
                    user=user,
                    description=(
                        f"Estorno automatico — titulo "
                        f"{document.document_number or document.id} cancelado"
                    ),
                )
            except Exception:
                logger.warning(
                    "cancel_payable: falha ao estornar journal_entry=%s para payment=%s",
                    payment.journal_entry_id,
                    payment.id,
                )

        # Estorna a despesa reconhecida na criacao do titulo, senao ela fica na DRE
        from apps.accounting.services.journal_entry_service import JournalEntryService

        from .accounting_service import PayableAccountingService

        for entry in PayableAccountingService.recognition_entries(document):
            try:
                JournalEntryService.reverse_entry(
                    entry=entry,
                    user=user,
                    description=(
                        f"Estorno automatico — titulo "
                        f"{document.document_number or document.id} cancelado"
                    ),
                )
            except Exception:
                logger.warning(
                    "cancel_payable: falha ao estornar reconhecimento journal_entry=%s do titulo=%s",
                    entry.id,
                    document.id,
                    exc_info=True,
                )

        document.status = DocumentStatus.CANCELLED
        document.cancelled_at = timezone.now()
        document.cancelled_by = user
        document.cancel_reason = reason
        document.save(
            update_fields=[
                "status",
                "cancelled_at",
                "cancelled_by",
                "cancel_reason",
                "updated_at",
            ]
        )

        logger.info(
            "PayableDocumentService.cancel_payable: titulo %s cancelado por %s",
            document.id,
            getattr(user, "id", user),
        )
        return document

    @staticmethod
    def _refresh_paid(document: PayableDocument) -> None:
        """Recalcula pago (soma das baixas ativas) e status do titulo — ponto unico."""
        paid = document.payments.filter(is_active=True).aggregate(total=Sum("amount"))[
            "total"
        ] or Decimal("0.00")
        document.amount_paid = paid
        if paid >= document.amount:
            document.status = DocumentStatus.PAID
        elif paid > 0:
            document.status = DocumentStatus.PARTIAL
        elif document.due_date < timezone.localdate():
            document.status = DocumentStatus.OVERDUE
        else:
            document.status = DocumentStatus.OPEN
        document.save(update_fields=["amount_paid", "status", "updated_at"])

    @staticmethod
    def _deactivate_payment(payment: PayablePayment, *, reason: str, user: "object") -> None:
        """Desativa uma baixa e estorna o lancamento dela; falha no estorno desfaz tudo."""
        if payment.journal_entry_id:
            from apps.accounting.models.journal_entry import JournalEntry
            from apps.accounting.services.journal_entry_service import JournalEntryService

            entry = JournalEntry.objects.filter(id=payment.journal_entry_id).first()
            if entry is None:
                raise ValidationError({"detail": "Lancamento contabil da baixa nao encontrado."})
            if not entry.is_reversed:
                JournalEntryService.reverse_entry(
                    entry=entry,
                    user=user,
                    description=f"Estorno de pagamento {entry.number}: {reason}",
                )
        payment.is_active = False
        payment.reversed_at = timezone.now()
        payment.reversed_by = user if getattr(user, "pk", None) else None
        payment.reverse_reason = reason[:200]
        payment.save(
            update_fields=["is_active", "reversed_at", "reversed_by", "reverse_reason", "updated_at"]
        )

    @classmethod
    @transaction.atomic
    def reverse_payment(
        cls, *, document_id: str, payment_id: str, reason: str, user: "object"
    ) -> PayableDocument:
        """
        Estorna uma baixa: fica inativa (nunca apagada), o lancamento e estornado e o
        titulo volta a aberto, vencido ou parcial.

        Raises:
            ValidationError: Motivo vazio, titulo cancelado ou baixa ja estornada.
        """
        reason = (reason or "").strip()
        if not reason:
            raise ValidationError({"detail": "O motivo do estorno e obrigatorio."})
        document = PayableDocument.objects.select_for_update().get(id=document_id)
        payment = document.payments.select_for_update().get(id=payment_id)
        if document.status == DocumentStatus.CANCELLED:
            raise ValidationError({"detail": "Nao e possivel estornar baixa de titulo cancelado."})
        if not payment.is_active:
            raise ValidationError({"detail": "Esta baixa ja foi estornada."})
        cls._deactivate_payment(payment, reason=reason, user=user)
        cls._refresh_paid(document)
        return document

    @classmethod
    @transaction.atomic
    def reopen_batch(
        cls, *, document_ids: list[str], reason: str, user: "object"
    ) -> list[PayableDocument]:
        """Reabre varios titulos estornando todas as baixas ativas deles. Tudo ou nada."""
        reason = (reason or "").strip()
        if not reason:
            raise ValidationError({"detail": "O motivo do estorno e obrigatorio."})
        ids = {str(i) for i in document_ids}
        documents = list(
            PayableDocument.objects.select_for_update()
            .filter(id__in=ids, is_active=True)
            .order_by("id")
        )
        if len(documents) != len(ids):
            raise ValidationError(
                {"detail": f"{len(ids) - len(documents)} titulo(s) do lote nao encontrado(s)."}
            )
        blocked = [
            d for d in documents
            if d.status == DocumentStatus.CANCELLED or not d.payments.filter(is_active=True).exists()
        ]
        if blocked:
            raise ValidationError(
                {"detail": f"{len(blocked)} titulo(s) do lote cancelado(s) ou sem pagamento."}
            )
        for document in documents:
            for payment in document.payments.select_for_update().filter(is_active=True):
                cls._deactivate_payment(payment, reason=reason, user=user)
            cls._refresh_paid(document)
        return documents

    @classmethod
    @transaction.atomic
    def record_payments_batch(
        cls,
        *,
        document_ids: list[str],
        payment_date: "object",
        payment_method: str = "pix",
        bank_account: str = "",
        notes: str = "",
        user: "object",
    ) -> list[PayablePayment]:
        """Paga varios titulos pelo saldo, com a mesma data, forma e conta. Tudo ou nada."""
        ids = {str(i) for i in document_ids}
        # trava em ordem de id: dois lotes com os mesmos titulos nao se travam um ao outro
        documents = list(
            PayableDocument.objects.select_for_update()
            .filter(id__in=ids, is_active=True)
            .order_by("id")
        )
        if len(documents) != len(ids):
            raise ValidationError(
                {"detail": f"{len(ids) - len(documents)} titulo(s) do lote nao encontrado(s)."}
            )
        blocked = sum(
            1 for d in documents
            if d.status in (DocumentStatus.PAID, DocumentStatus.CANCELLED)
            or d.amount_remaining <= 0
        )
        if blocked:
            raise ValidationError(
                {"detail": f"{blocked} titulo(s) do lote ja pago(s), cancelado(s) ou sem saldo."}
            )
        return [
            cls.record_payment(
                document_id=str(d.id),
                payment_date=payment_date,
                amount=d.amount_remaining,
                payment_method=payment_method,
                bank_account=bank_account,
                notes=notes,
                user=user,
            )
            for d in documents
        ]

    @classmethod
    @transaction.atomic
    def create_series(
        cls, base_data: dict, count: int, mode: SeriesMode, user: "object" = None
    ) -> list[PayableDocument]:
        """Parcelas mensais no mesmo dia, como o findscar.

        - ``total``: divide ``amount`` em ``count`` (centavos na ultima), doc "X (i/n)".
        - ``per_installment``: cada parcela vale ``amount``, doc "X (i/n)".
        - ``subscription``: ``count`` meses com o mesmo valor e o mesmo doc ("ASSINATURA").
        ``paid_on`` vale so para a primeira.
        """
        total = Decimal(str(base_data["amount"]))
        if mode == "total":
            parcela = (total / count).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            valores = [parcela] * (count - 1) + [total - parcela * (count - 1)]
        else:
            valores = [total] * count
        ndoc = base_data.get("document_number", "")
        documents: list[PayableDocument] = []
        for i, valor in enumerate(valores):
            data = {**base_data, "amount": valor, "due_date": add_months(base_data["due_date"], i)}
            if mode == "subscription":
                data["document_number"] = ndoc or "ASSINATURA"
            else:
                sufixo = f"({i + 1}/{count})"
                data["document_number"] = f"{ndoc} {sufixo}" if ndoc else f"PARCELA {i + 1}/{count}"
                data["description"] = f"{base_data['description']} {sufixo}"
            if i > 0:
                # pagamento e boleto são da primeira; as seguintes chegam com boleto próprio
                data["paid_on"] = None
                data["barcode"] = ""
            documents.append(cls.create_payable(**data, user=user))
        return documents

    @classmethod
    def refresh_overdue_status(cls) -> int:
        """
        Atualiza status de titulos em aberto ou parcialmente pagos com vencimento passado.

        Usa queryset.update() para performance — evita carregar cada objeto em memoria.

        Returns:
            Numero de titulos atualizados para OVERDUE.
        """
        today = timezone.localdate()
        count = PayableDocument.objects.filter(
            status__in=[DocumentStatus.OPEN, DocumentStatus.PARTIAL],
            due_date__lt=today,
            is_active=True,
        ).update(status=DocumentStatus.OVERDUE)

        if count:
            logger.info(
                "PayableDocumentService.refresh_overdue_status: %d titulos atualizados "
                "para OVERDUE",
                count,
            )
        return count
