"""Contas a Pagar no jeito do findscar: lote, estorno, ja pago, categoria, fornecedor e parcelas."""

import hashlib
from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from rest_framework.test import APIClient

from apps.accounting.models import JournalEntry
from apps.accounting.models.chart_of_accounts import AccountType, ChartOfAccount, NatureType
from apps.accounts_payable.models import DocumentStatus, PayableCategory, PayablePayment
from apps.accounts_payable.services import (
    PayableDocumentService,
    add_months,
    supplier_from_name,
)
from apps.authentication.models import GlobalUser
from apps.persons.models import Person, PersonRole, RolePessoa
from apps.tests.base import TenantTestCase

HOJE = date.today()


class Base(TenantTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.user = GlobalUser.objects.create_user(
            email="ap-dia@dscar.com",
            email_hash=hashlib.sha256(b"ap-dia@dscar.com").hexdigest(),
            password="x",
        )
        self.supplier = Person.objects.create(full_name="FORTBRAS LTDA")
        PersonRole.objects.create(person=self.supplier, role=RolePessoa.FORNECEDOR)
        for code, name, kind, nature in (
            ("2.1.01.001", "Fornecedores Nacionais", AccountType.LIABILITY, NatureType.CREDIT),
            ("1.1.01.002", "Banco Bradesco C/C", AccountType.ASSET, NatureType.DEBIT),
            ("6.1.03.001", "Pecas", AccountType.EXPENSE, NatureType.DEBIT),
        ):
            ChartOfAccount.objects.create(
                code=code, name=name, account_type=kind, nature=nature,
                is_analytical=True, level=4,
            )
        self.despesa = ChartOfAccount.objects.get(code="6.1.03.001")

    def _doc(self, amount: str = "100.00", **kw):
        return PayableDocumentService.create_payable(
            supplier_id=str(self.supplier.id),
            description="Boleto",
            amount=Decimal(amount),
            due_date=kw.pop("due_date", HOJE + timedelta(days=5)),
            competence_date=HOJE,
            user=self.user,
            **kw,
        )


class DiaADiaTestCase(Base):
    def test_lote_tudo_ou_nada(self) -> None:
        a, b = self._doc(), self._doc()
        PayableDocumentService.record_payment(
            document_id=str(b.id), payment_date=HOJE, amount=b.amount, user=self.user
        )
        antes = PayablePayment.objects.count()
        with self.assertRaises(ValidationError):
            PayableDocumentService.record_payments_batch(
                document_ids=[str(a.id), str(b.id)], payment_date=HOJE, user=self.user
            )
        self.assertEqual(PayablePayment.objects.count(), antes)

    def test_lote_paga_pelo_saldo(self) -> None:
        a, b = self._doc("10.00"), self._doc("20.50")
        pagos = PayableDocumentService.record_payments_batch(
            document_ids=[str(a.id), str(b.id)], payment_date=HOJE, user=self.user
        )
        self.assertEqual(sum(p.amount for p in pagos), Decimal("30.50"))
        a.refresh_from_db()
        self.assertEqual(a.status, DocumentStatus.PAID)

    def test_estorno_reabre_e_estorna_lancamento(self) -> None:
        doc = self._doc(expense_account_id=str(self.despesa.id), due_date=HOJE - timedelta(days=1))
        pay = PayableDocumentService.record_payment(
            document_id=str(doc.id), payment_date=HOJE, amount=doc.amount, user=self.user
        )
        self.assertIsNotNone(pay.journal_entry_id)
        PayableDocumentService.reverse_payment(
            document_id=str(doc.id), payment_id=str(pay.id), reason="pago errado", user=self.user
        )
        doc.refresh_from_db()
        pay.refresh_from_db()
        self.assertEqual(doc.status, DocumentStatus.OVERDUE)
        self.assertEqual(doc.amount_paid, Decimal("0.00"))
        self.assertFalse(pay.is_active)
        self.assertTrue(JournalEntry.objects.get(id=pay.journal_entry_id).is_reversed)

    def test_reopen_batch(self) -> None:
        a, b = self._doc(), self._doc()
        PayableDocumentService.record_payments_batch(
            document_ids=[str(a.id), str(b.id)], payment_date=HOJE, user=self.user
        )
        PayableDocumentService.reopen_batch(
            document_ids=[str(a.id), str(b.id)], reason="engano", user=self.user
        )
        a.refresh_from_db()
        self.assertEqual(a.status, DocumentStatus.OPEN)
        with self.assertRaises(ValidationError):  # sem pagamento ativo
            PayableDocumentService.reopen_batch(
                document_ids=[str(a.id)], reason="de novo", user=self.user
            )

    def test_criar_ja_pago(self) -> None:
        doc = self._doc(paid_on=HOJE - timedelta(days=2))
        self.assertEqual(doc.status, DocumentStatus.PAID)
        pay = doc.payments.get()
        self.assertEqual((pay.payment_date, pay.payment_method), (HOJE - timedelta(days=2), "other"))

    def test_categoria_preenche_conta(self) -> None:
        cat = PayableCategory.objects.create(name="OFICINA", default_expense_account=self.despesa)
        doc = self._doc(category_id=cat.id)
        doc.refresh_from_db()
        self.assertEqual(doc.expense_account_id, self.despesa.id)
        self.assertEqual(doc.category_id, cat.id)

    def test_fornecedor_por_nome(self) -> None:
        self.assertEqual(supplier_from_name("  fortbras   ltda ").pk, self.supplier.pk)
        novo = supplier_from_name("lumi")
        self.assertEqual(novo.full_name, "LUMI")
        self.assertTrue(novo.roles.filter(role=RolePessoa.FORNECEDOR).exists())
        self.assertEqual(supplier_from_name("LUMI").pk, novo.pk)

    def test_cancelar_pago_so_importado(self) -> None:
        doc = self._doc()
        PayablePayment.objects.create(
            document=doc, payment_date=HOJE, amount=doc.amount, payment_method="other",
            imported=True,
        )
        PayableDocumentService._refresh_paid(doc)
        PayableDocumentService.cancel_payable(document_id=str(doc.id), reason="sumiu", user=self.user)
        doc.refresh_from_db()
        self.assertEqual(doc.status, DocumentStatus.CANCELLED)
        self.assertFalse(doc.payments.get().is_active)

    def test_nao_cancela_pago_no_erp(self) -> None:
        doc = self._doc(paid_on=HOJE)
        with self.assertRaises(ValidationError):
            PayableDocumentService.cancel_payable(document_id=str(doc.id), reason="x", user=self.user)


class SeriesTestCase(Base):
    def _base(self, amount: str, ndoc: str = "NF1") -> dict:
        return {
            "supplier_id": str(self.supplier.id), "description": "Compra",
            "amount": Decimal(amount), "due_date": date(2026, 1, 31),
            "competence_date": date(2026, 1, 31), "document_number": ndoc,
        }

    def test_add_months_fim_de_mes(self) -> None:
        self.assertEqual(add_months(date(2026, 1, 31), 1), date(2026, 2, 28))
        self.assertEqual(add_months(date(2026, 1, 31), 2), date(2026, 3, 31))
        self.assertEqual(add_months(date(2027, 12, 15), 1), date(2028, 1, 15))
        self.assertEqual(add_months(date(2028, 1, 31), 1), date(2028, 2, 29))

    def test_parcelado_total_centavos(self) -> None:
        docs = PayableDocumentService.create_series(self._base("100.00"), 3, "total", self.user)
        self.assertEqual([d.amount for d in docs], [Decimal("33.33"), Decimal("33.33"), Decimal("33.34")])
        self.assertEqual([d.document_number for d in docs], ["NF1 (1/3)", "NF1 (2/3)", "NF1 (3/3)"])
        self.assertEqual([d.due_date for d in docs], [date(2026, 1, 31), date(2026, 2, 28), date(2026, 3, 31)])

    def test_parcelado_por_parcela(self) -> None:
        docs = PayableDocumentService.create_series(self._base("50.00", ""), 4, "per_installment", self.user)
        self.assertEqual(sum(d.amount for d in docs), Decimal("200.00"))
        self.assertEqual(docs[0].document_number, "PARCELA 1/4")

    def test_assinatura_so_primeira_paga(self) -> None:
        base = {**self._base("80.00", ""), "paid_on": date(2026, 1, 31), "barcode": "1" * 47}
        docs = PayableDocumentService.create_series(base, 12, "subscription", self.user)
        self.assertEqual({d.document_number for d in docs}, {"ASSINATURA"})
        self.assertEqual([d.barcode for d in docs[:2]], ["1" * 47, ""])
        self.assertEqual([d.status for d in docs[:2]], [DocumentStatus.PAID, DocumentStatus.OVERDUE])


class ViewsTestCase(Base):
    def setUp(self) -> None:
        super().setUp()
        self.client = APIClient()
        self.client.defaults["SERVER_NAME"] = self.domain.domain
        self.client.defaults["HTTP_HOST"] = self.domain.domain
        self.client.force_authenticate(user=self.user, token={"role": "MANAGER"})

    def test_limites_das_parcelas(self) -> None:
        url = "/api/v1/accounts-payable/documents/installments/"
        base = {"supplier_name": "LUMI", "amount": "10.00", "due_date": "2026-01-10",
                "competence_date": "2026-01-10"}
        for n, mode in ((1, "total"), (361, "total"), (121, "subscription")):
            r = self.client.post(url, {**base, "num_parcelas": n, "mode": mode}, format="json")
            self.assertEqual(r.status_code, 400, (n, mode, r.content))

    def test_criar_com_nome_novo_e_lote_pela_api(self) -> None:
        r = self.client.post(
            "/api/v1/accounts-payable/documents/",
            {"supplier_name": "mavel", "amount": "45.00", "due_date": str(HOJE),
             "competence_date": str(HOJE), "barcode": "123"},
            format="json",
        )
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual((r.data["supplier_name"], r.data["description"]), ("MAVEL", "MAVEL"))
        r = self.client.post(
            "/api/v1/accounts-payable/documents/pay-batch/",
            {"document_ids": [r.data["id"]], "payment_date": str(HOJE)},
            format="json",
        )
        self.assertEqual((r.status_code, r.data["total"]), (201, "45.00"), r.content)

    def test_lote_exige_gerente(self) -> None:
        self.client.force_authenticate(user=self.user, token={"role": "CONSULTANT"})
        r = self.client.post(
            "/api/v1/accounts-payable/documents/reopen-batch/",
            {"document_ids": [str(self._doc().id)], "reason": "x"},
            format="json",
        )
        self.assertEqual(r.status_code, 403)

    def test_categoria_pela_api(self) -> None:
        url = "/api/v1/accounts-payable/categories/"
        self.assertEqual(self.client.post(url, {"name": " casa "}, format="json").data["name"], "CASA")
        self.assertEqual(self.client.post(url, {"name": "Casa"}, format="json").status_code, 400)

