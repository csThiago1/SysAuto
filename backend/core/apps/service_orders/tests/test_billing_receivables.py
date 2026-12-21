"""Titulos a receber gerados pelo faturamento da OS: origem valida e sem duplicar."""

import hashlib
from decimal import Decimal

from django.utils import timezone
from apps.tests.base import TenantTestCase

from apps.accounts_receivable.models import ReceivableDocument, ReceivableOrigin
from apps.authentication.models import GlobalUser
from apps.insurers.models import Insurer
from apps.service_orders.billing import BillingResult, BillingService
from apps.service_orders.models import ServiceOrder, ServiceOrderStatus


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class BillingReceivablesTestCase(TenantTestCase):
    """Faturamento da OS cria titulos validos e nao repete na nova tentativa."""

    def setUp(self) -> None:
        super().setUp()
        self.user = GlobalUser.objects.create_user(
            email="billing-titulos@dscar.com",
            email_hash=_sha256("billing-titulos@dscar.com"),
            password="x",
        )

    def test_titulo_de_franquia_usa_origem_valida(self) -> None:
        """C2: franquia nao gera NF, mas a origem precisa estar nas choices."""
        order = ServiceOrder.objects.create(
            number=9411,
            plate="FRQ1D23",
            customer_name="Cliente Franquia",
            customer_type="insurer",
            status=ServiceOrderStatus.REPAIR,
            created_by=self.user,
        )
        result = BillingResult()
        items = [{"recipient_type": "customer", "category": "deductible", "amount": "300.00"}]

        emissoes = BillingService._create_receivables(
            order, items, self.user, timezone.now().date(), result
        )
        BillingService._emit_fiscal(order, emissoes, result)

        assert len(result.receivables) == 1
        assert result.receivables[0].origin in ReceivableOrigin.values

    def test_refaturar_apos_falha_fiscal_nao_duplica_titulo(self) -> None:
        """C1b: sem tomador a nota nao sai e a OS segue faturavel; o retry reaproveita o titulo."""
        insurer = Insurer.objects.create(
            name="Retry Seguros S.A.",
            cnpj="11.222.333/0001-81",
            cnpjs=["11222333000181"],
        )
        order = ServiceOrder.objects.create(
            number=9412,
            plate="RTY1D23",
            customer_type="insurer",
            insurer=insurer,
            insurer_cnpj="11222333000181",
            status=ServiceOrderStatus.REPAIR,
            created_by=self.user,
        )
        # 2a tentativa com valor corrigido: o mesmo titulo passa a valer 750, sem sobrar o de 700
        for valor in ("700.00", "750.00"):
            items = [{"recipient_type": "insurer", "category": "services", "amount": valor}]
            emissoes = BillingService._create_receivables(
                order, items, self.user, timezone.now().date(), BillingResult()
            )
            BillingService._emit_fiscal(order, emissoes, BillingResult())

        titulos = ReceivableDocument.objects.filter(service_order_id=order.pk)
        assert [t.amount for t in titulos] == [Decimal("750.00")]

    def test_titulo_grava_pagador_e_categoria(self) -> None:
        """Fatia 4 (F16): o título sabe quem paga e o que cobra."""
        order = ServiceOrder.objects.create(
            number=9413, plate="PAG1D23", customer_name="Cliente Pagador",
            customer_type="insurer", status=ServiceOrderStatus.REPAIR, created_by=self.user,
        )
        items = [
            {"recipient_type": "insurer", "category": "services", "amount": "900.00"},
            {"recipient_type": "customer", "category": "deductible", "amount": "300.00"},
        ]
        emissoes = BillingService._create_receivables(
            order, items, self.user, timezone.now().date(), BillingResult()
        )
        BillingService._emit_fiscal(order, emissoes, BillingResult())
        gravados = set(
            ReceivableDocument.objects.filter(service_order_id=order.pk).values_list(
                "payer_type", "category"
            )
        )
        assert gravados == {("insurer", "services"), ("customer", "deductible")}


    def test_nfse_rejeitada_nao_conta_como_emitida(self) -> None:
        """Task 14: doc REJECTED do emit_nfse vira erro; título fica, OS não faturada."""
        from types import SimpleNamespace
        from unittest.mock import patch

        from apps.fiscal.services.fiscal_service import FiscalService

        order = ServiceOrder.objects.create(
            number=9414, plate="REJ1D23", customer_name="Cliente Rejeitada",
            customer_type="private", status=ServiceOrderStatus.REPAIR, created_by=self.user,
        )
        rejeitada = SimpleNamespace(status="rejected", mensagem_sefaz="DPS de outra nota.")
        result = BillingResult()
        items = [{"recipient_type": "customer", "category": "services", "amount": "500.00"}]
        with patch.object(FiscalService, "get_config", return_value=None), patch.object(
            FiscalService, "emit_nfse", return_value=rejeitada
        ):
            emissoes = BillingService._create_receivables(
                order, items, self.user, timezone.now().date(), result
            )
            BillingService._emit_fiscal(order, emissoes, result)
        BillingService._mark_order_billed(order, result)

        assert len(result.receivables) == 1
        assert result.fiscal_documents == []
        assert any("DPS de outra nota." in e for e in result.errors)
        assert getattr(result.receivables[0], "fiscal_document", None) is None
        order.refresh_from_db()
        assert order.invoice_issued is False


class BillingAmountsFromOrderTestCase(TenantTestCase):
    """Fatia 2 do A Receber: o valor sai da OS, desconto global trava, terceiro sem franquia."""

    def setUp(self) -> None:
        super().setUp()
        self.user = GlobalUser.objects.create_user(
            email="billing-valores@dscar.com",
            email_hash=_sha256("billing-valores@dscar.com"),
            password="x",
        )

    def _order(self, number: int, **kwargs) -> ServiceOrder:
        defaults = {
            "number": number,
            "plate": f"VAL{number % 10000:04d}",
            "customer_name": "Cliente Valores",
            "customer_type": "private",
            "status": ServiceOrderStatus.REPAIR,
            "created_by": self.user,
            "parts_total": Decimal("800.00"),
            "services_total": Decimal("1200.00"),
        }
        defaults.update(kwargs)
        return ServiceOrder.objects.create(**defaults)

    def test_valor_do_navegador_e_ignorado_e_o_prazo_vale(self) -> None:
        order = self._order(9421)
        pedido = [
            {"recipient_type": "customer", "category": "services", "amount": "1.00",
             "payment_term_days": 15},
            {"recipient_type": "customer", "category": "parts", "amount": "1.00"},
        ]
        itens = BillingService._items_from_preview(order, pedido)

        valores = {i["category"]: (i["amount"], i["payment_term_days"]) for i in itens}
        assert valores == {"services": ("1200.00", 15), "parts": ("800.00", 0)}

    def test_prazo_fora_da_faixa_recusa(self) -> None:
        order = self._order(9422)
        for prazo in (-1, 366, "abc"):
            with self.assertRaises(ValueError):
                BillingService._items_from_preview(
                    order,
                    [{"recipient_type": "customer", "category": "services",
                      "payment_term_days": prazo}],
                )

    def test_desconto_global_recusa_faturamento(self) -> None:
        order = self._order(9423, discount_total=Decimal("200.00"))
        with self.assertRaisesMessage(ValueError, "desconto global"):
            BillingService._validate_billable(order)

    def test_terceiro_nao_paga_franquia(self) -> None:
        order = self._order(
            9424,
            customer_type="insurer",
            insured_type=ServiceOrder.InsuredType.THIRD,
            deductible_amount=Decimal("500.00"),
        )
        itens = BillingService.preview(order)["items"]

        assert [i["category"] for i in itens] == ["services", "parts"]
        assert BillingService.preview(order)["deductible_amount"] == "0"
        assert sum(Decimal(i["amount"]) for i in itens) == Decimal("2000.00")

    def test_segurado_paga_franquia(self) -> None:
        order = self._order(
            9425,
            customer_type="insurer",
            insured_type=ServiceOrder.InsuredType.INSURED,
            deductible_amount=Decimal("500.00"),
        )
        itens = {i["category"]: Decimal(i["amount"]) for i in BillingService.preview(order)["items"]}
        assert itens == {
            "deductible": Decimal("500.00"),
            "services": Decimal("700.00"),
            "parts": Decimal("800.00"),
        }
