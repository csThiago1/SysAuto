"""
Paddock Solutions — Contas a Pagar

Models:
  PayableDocument  — Titulo a pagar (nota fiscal de fornecedor, salario, etc.)
  PayablePayment   — Baixa de pagamento (parcial ou total)

Supplier/SupplierContact foram consolidados em persons.Person + PersonContact
(2026-06-22). PayableDocument.supplier agora aponta para persons.Person.
"""
import logging
from decimal import Decimal

from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.accounting.models.chart_of_accounts import CostCenter
from apps.authentication.models import GlobalUser, PaddockBaseModel

logger = logging.getLogger(__name__)


class PayableOrigin(models.TextChoices):
    MANUAL = "MAN", "Manual"
    PAYROLL = "FOLHA", "Folha de Pagamento"
    NFE_IN = "NFE_E", "NF-e de Entrada"
    AUTO = "AUTO", "Automatico"
    IMPORT = "IMP", "Importado do findscar"


class DocumentStatus(models.TextChoices):
    OPEN = "open", "Em Aberto"
    PARTIAL = "partial", "Parcialmente Pago"
    PAID = "paid", "Pago"
    OVERDUE = "overdue", "Vencido"
    CANCELLED = "cancelled", "Cancelado"


class PaymentMethod(models.TextChoices):
    BANK_TRANSFER = "bank_transfer", "Transferencia Bancaria"
    PIX = "pix", "PIX"
    BOLETO = "boleto", "Boleto"
    CHECK = "check", "Cheque"
    CASH = "cash", "Dinheiro"
    CREDIT_CARD = "credit_card", "Cartao de Credito"
    DEBIT_CARD = "debit_card", "Cartao de Debito"
    OTHER = "other", "Nao informada"


class PayableCategory(PaddockBaseModel):
    """Categoria de despesa do Contas a Pagar (OFICINA, IMPOSTO...), cadastrada pelo financeiro."""

    name = models.CharField(_("Nome"), max_length=60)
    default_expense_account = models.ForeignKey(
        "accounting.ChartOfAccount",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("Conta de despesa padrao"),
        help_text=_("Preenche a conta de despesa do titulo novo desta categoria."),
    )

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["name"],
                condition=models.Q(is_active=True),
                name="uniq_payable_category_name_ativa",
            )
        ]
        verbose_name = _("Categoria de despesa")
        verbose_name_plural = _("Categorias de despesa")

    def __str__(self) -> str:
        return self.name


class PayableDocument(PaddockBaseModel):
    """Titulo a pagar — representa uma obrigacao de pagamento."""

    supplier = models.ForeignKey(
        "persons.Person",
        on_delete=models.PROTECT,
        related_name="payables",
        limit_choices_to={"roles__role": "SUPPLIER"},
        verbose_name=_("Fornecedor"),
    )
    description = models.CharField(_("Descricao"), max_length=300)
    document_number = models.CharField(_("No Documento"), max_length=100, blank=True, default="")
    document_date = models.DateField(_("Data do documento"), null=True, blank=True)
    amount = models.DecimalField(_("Valor"), max_digits=18, decimal_places=2)
    amount_paid = models.DecimalField(
        _("Valor pago"),
        max_digits=18,
        decimal_places=2,
        default=Decimal("0.00"),
    )
    due_date = models.DateField(_("Vencimento"), db_index=True)
    competence_date = models.DateField(_("Competencia"))
    status = models.CharField(
        _("Status"),
        max_length=10,
        choices=DocumentStatus.choices,
        default=DocumentStatus.OPEN,
        db_index=True,
    )
    origin = models.CharField(
        _("Origem"),
        max_length=10,
        choices=PayableOrigin.choices,
        default=PayableOrigin.MANUAL,
    )
    empresa = models.ForeignKey(
        "pricing_profile.Empresa",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("Empresa (CNPJ)"),
    )
    cost_center = models.ForeignKey(
        CostCenter,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="payables",
        verbose_name=_("Centro de Custo"),
    )
    expense_account = models.ForeignKey(
        "accounting.ChartOfAccount",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="payables",
        verbose_name=_("Conta de Despesa"),
        help_text=_("Conta contábil para reconhecimento da despesa (6.x). Se vazio, não gera lançamento de despesa."),
    )
    notes = models.TextField(_("Observacoes"), blank=True, default="")
    cancelled_at = models.DateTimeField(_("Cancelado em"), null=True, blank=True)
    cancelled_by = models.ForeignKey(
        GlobalUser,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="cancelled_payables",
        verbose_name=_("Cancelado por"),
    )
    cancel_reason = models.CharField(
        _("Motivo do cancelamento"), max_length=200, blank=True, default=""
    )

    category = models.ForeignKey(
        PayableCategory,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="payables",
        verbose_name=_("Categoria"),
    )
    barcode = models.CharField(_("Codigo do boleto"), max_length=48, blank=True, default="")
    needs_review = models.BooleanField(
        _("Conferir"),
        default=False,
        help_text=_("Criado sozinho sem todos os dados (ex.: nota sem parcelas): conferir."),
    )
    # importação do findscar: id da conta lá e quando a importação gravou este título
    external_ref = models.CharField(
        _("Id no findscar"), max_length=40, blank=True, default="", db_index=True
    )
    imported_at = models.DateTimeField(_("Importado em"), null=True, blank=True)
    nota_recebida = models.ForeignKey(
        "fiscal.NotaRecebida",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="contas_a_pagar",
        verbose_name=_("Nota recebida"),
    )

    # ── S4: Vínculo com NF-e de entrada ───────────────────────────────────
    nfe_entrada = models.ForeignKey(
        "fiscal.NFeEntrada",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="payable_documents",
        help_text="NF-e de entrada que originou este título.",
    )

    class Meta:
        ordering = ["due_date", "-created_at"]
        indexes = [
            models.Index(fields=["status", "due_date"]),
            models.Index(fields=["supplier", "status"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["external_ref"],
                condition=~models.Q(external_ref=""),
                name="uniq_payable_external_ref",
            )
        ]
        verbose_name = _("Titulo a Pagar")
        verbose_name_plural = _("Titulos a Pagar")

    def __str__(self) -> str:
        return f"{self.description} — {self.supplier.full_name} — R${self.amount}"

    @property
    def amount_remaining(self) -> Decimal:
        """Saldo restante a pagar."""
        return self.amount - self.amount_paid


class PayablePayment(PaddockBaseModel):
    """Baixa de pagamento — parcial ou total."""

    document = models.ForeignKey(
        PayableDocument,
        on_delete=models.PROTECT,
        related_name="payments",
        verbose_name=_("Titulo"),
    )
    payment_date = models.DateField(_("Data do pagamento"))
    amount = models.DecimalField(_("Valor pago"), max_digits=18, decimal_places=2)
    payment_method = models.CharField(
        _("Forma de pagamento"),
        max_length=20,
        choices=PaymentMethod.choices,
        default=PaymentMethod.BANK_TRANSFER,
    )
    bank_account = models.CharField(_("Conta bancaria"), max_length=100, blank=True, default="")
    notes = models.TextField(_("Observacoes"), blank=True, default="")
    journal_entry_id = models.UUIDField(_("Lancamento contabil"), null=True, blank=True)
    imported = models.BooleanField(_("Importado do findscar"), default=False)
    reversed_at = models.DateTimeField(_("Estornado em"), null=True, blank=True)
    reversed_by = models.ForeignKey(
        GlobalUser,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reversed_payable_payments",
        verbose_name=_("Estornado por"),
    )
    reverse_reason = models.CharField(
        _("Motivo do estorno"), max_length=200, blank=True, default=""
    )

    class Meta:
        ordering = ["-payment_date"]
        verbose_name = _("Pagamento")
        verbose_name_plural = _("Pagamentos")

    def __str__(self) -> str:
        return f"R${self.amount} em {self.payment_date} — {self.document.description}"
