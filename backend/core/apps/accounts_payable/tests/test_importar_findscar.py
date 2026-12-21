"""Importação reexecutável do Contas a Pagar do findscar."""

import hashlib
from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone

from apps.accounting.models import JournalEntry
from apps.accounts_payable.findscar import importar
from apps.accounts_payable.models import (
    DocumentStatus,
    PayableCategory,
    PayableDocument,
    PayablePayment,
)
from apps.accounts_payable.services import PayableDocumentService
from apps.authentication.models import GlobalUser
from apps.tests.base import TenantTestCase

FUTURO = (date.today() + timedelta(days=10)).isoformat()


def linha(ref: str, **kw) -> dict:
    base = {
        "id": ref, "fornecedor": "fortbras", "data": FUTURO, "ndoc": "NF 1", "valor": "150.00",
        "status": "aberto", "datapgto": "", "categoria": "OFICINA", "obs": "",
        "codigo_barras": "",
    }
    return {**base, **kw}


class ImportarFindscarTest(TenantTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.linhas = [
            linha("u1"),
            linha("u2", status="pago", datapgto="2026-03-05", valor="99.90"),
            linha("u3", fornecedor="Condominio", categoria="CASA", valor="1200"),
        ]

    def test_primeira_importacao(self) -> None:
        rel = importar(self.linhas)
        self.assertEqual(rel.criadas, 3)
        docs = PayableDocument.objects.filter(origin="IMP")
        self.assertEqual(docs.count(), 3)
        pago = docs.get(external_ref="u2")
        self.assertEqual(pago.status, DocumentStatus.PAID)
        pay = pago.payments.get()
        self.assertEqual((pay.imported, pay.payment_date), (True, date(2026, 3, 5)))
        self.assertEqual(docs.get(external_ref="u3").category.name, "CASA")
        self.assertEqual(docs.get(external_ref="u1").supplier.full_name, "FORTBRAS")
        self.assertFalse(JournalEntry.objects.exists())
        self.assertEqual(rel.somas_findscar, rel.somas_erp)
        self.assertEqual(rel.somas_erp["pago"], (1, Decimal("99.90")))

    def test_reimportar_igual_nao_muda(self) -> None:
        importar(self.linhas)
        rel = importar(self.linhas)
        self.assertEqual((rel.criadas, rel.pagas_agora, rel.reabertas, rel.canceladas), (0, 0, 0, 0))
        self.assertEqual(rel.conflitos, [])
        self.assertEqual(PayableDocument.objects.count(), 3)
        self.assertEqual(PayablePayment.objects.count(), 1)
        self.assertEqual(PayableCategory.objects.count(), 2)

    def test_paga_no_findscar_ganha_pagamento(self) -> None:
        importar(self.linhas)
        self.linhas[0]["status"], self.linhas[0]["datapgto"] = "pago", "2026-04-01"
        rel = importar(self.linhas)
        self.assertEqual(rel.pagas_agora, 1)
        self.assertEqual(PayableDocument.objects.get(external_ref="u1").status, DocumentStatus.PAID)

    def test_aberta_no_findscar_reabre(self) -> None:
        importar(self.linhas)
        self.linhas[1]["status"], self.linhas[1]["data"] = "aberto", FUTURO
        rel = importar(self.linhas)
        doc = PayableDocument.objects.get(external_ref="u2")
        self.assertEqual((rel.reabertas, doc.status, doc.amount_paid), (1, "open", Decimal("0.00")))
        self.assertFalse(doc.payments.get().is_active)

    def test_sumiu_do_findscar_cancela(self) -> None:
        importar(self.linhas)
        rel = importar(self.linhas[:1])  # u2 (paga) e u3 sumiram
        self.assertEqual(rel.canceladas, 2)
        self.assertEqual(
            PayableDocument.objects.get(external_ref="u2").status, DocumentStatus.CANCELLED
        )

    def test_conflito_pago_no_erp(self) -> None:
        importar(self.linhas)
        doc = PayableDocument.objects.get(external_ref="u1")
        user = GlobalUser.objects.create_user(
            email="f@d.com", email_hash=hashlib.sha256(b"f@d.com").hexdigest(), password="x"
        )
        PayableDocumentService.record_payment(
            document_id=str(doc.id), payment_date=date.today(), amount=doc.amount, user=user
        )
        self.linhas[0]["valor"] = "999.00"
        rel = importar(self.linhas)
        self.assertEqual(len(rel.conflitos), 1)
        doc.refresh_from_db()
        self.assertEqual(doc.amount, Decimal("150.00"))

    def test_editada_no_erp_nao_e_sobrescrita(self) -> None:
        importar(self.linhas)
        PayableDocument.objects.filter(external_ref="u3").update(
            updated_at=timezone.now() + timedelta(minutes=5), notes="ajustado"
        )
        self.linhas[2]["obs"] = "mudou la"
        rel = importar(self.linhas)
        self.assertIn("u3", rel.conflitos[0])
        self.assertEqual(PayableDocument.objects.get(external_ref="u3").notes, "ajustado")

    def test_dry_run_nao_grava(self) -> None:
        rel = importar(self.linhas, dry_run=True)
        self.assertEqual(rel.criadas, 3)
        self.assertEqual(rel.somas_erp["aberto"][0], 2)
        self.assertFalse(PayableDocument.objects.exists())

    def test_datapgto_vazia_usa_data(self) -> None:
        importar([linha("u9", status="pago", data="2026-02-10")])
        self.assertEqual(PayablePayment.objects.get().payment_date, date(2026, 2, 10))

    def test_linha_invalida_vira_conflito(self) -> None:
        rel = importar([linha("u7", valor="0"), linha("u8", data="31/12/2026")])
        self.assertEqual((rel.criadas, len(rel.conflitos)), (0, 2))
