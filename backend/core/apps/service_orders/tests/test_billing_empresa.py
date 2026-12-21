"""Faturamento multi-CNPJ: cada título (e a nota dele) sai pelo CNPJ escolhido."""

import hashlib
from decimal import Decimal

from django.utils import timezone

from apps.accounts_receivable.models import ReceivableDocument
from apps.authentication.models import GlobalUser
from apps.pricing_profile.models import Empresa
from apps.service_orders.billing import BillingResult, BillingService
from apps.service_orders.models import ServiceOrder, ServiceOrderStatus
from apps.tests.base import TenantTestCase


class BillingEmpresaTestCase(TenantTestCase):
    """Seguradora por um CNPJ, particular por outro, na mesma OS."""

    def setUp(self) -> None:
        super().setUp()
        self.user = GlobalUser.objects.create_user(
            email="billing-cnpj@dscar.com",
            email_hash=hashlib.sha256(b"billing-cnpj@dscar.com").hexdigest(),
            password="x",
        )
        self.sinistro = Empresa.objects.create(
            cnpj="11111111000111", nome_fantasia="DS Sinistro", razao_social="DS Sinistro LTDA",
            padrao_seguradora=True,
        )
        self.balcao = Empresa.objects.create(
            cnpj="22222222000122", nome_fantasia="DS Balcão", razao_social="DS Balcão LTDA",
            padrao_particular=True,
        )
        self.order = ServiceOrder.objects.create(
            number=9431, plate="CNP1J23", customer_name="Segurado", customer_type="insurer",
            insured_type=ServiceOrder.InsuredType.INSURED, deductible_amount=Decimal("500.00"),
            parts_total=Decimal("800.00"), services_total=Decimal("1200.00"),
            status=ServiceOrderStatus.REPAIR, created_by=self.user,
        )

    def _faturar(self, pedido: list[dict]) -> dict[str, Empresa | None]:
        itens = BillingService._items_from_preview(self.order, pedido)
        emissoes = BillingService._create_receivables(
            self.order, itens, self.user, timezone.localdate(), BillingResult()
        )
        BillingService._emit_fiscal(self.order, emissoes, BillingResult())
        return {
            t.category: t.empresa
            for t in ReceivableDocument.objects.filter(service_order_id=self.order.pk)
        }

    def test_preview_sugere_o_cnpj_de_cada_pagador(self) -> None:
        preview = BillingService.preview(self.order)
        padroes = {i["category"]: i["default_empresa_id"] for i in preview["items"]}
        assert padroes == {
            "deductible": str(self.balcao.pk),
            "services": str(self.sinistro.pk),
            "parts": str(self.sinistro.pk),
        }
        assert {e["cnpj"] for e in preview["empresas"]} == {"11111111000111", "22222222000122"}

    def test_titulos_saem_pelo_cnpj_padrao_do_pagador(self) -> None:
        assert self._faturar([]) == {
            "deductible": self.balcao,
            "services": self.sinistro,
            "parts": self.sinistro,
        }

    def test_escolha_da_tela_vence_o_padrao(self) -> None:
        pedido = [{"recipient_type": "insurer", "category": "parts",
                   "empresa_id": str(self.balcao.pk)}]
        assert self._faturar(pedido)["parts"] == self.balcao

    def test_sem_padrao_com_varias_empresas_pede_escolha(self) -> None:
        Empresa.objects.update(padrao_seguradora=False, padrao_particular=False)
        with self.assertRaisesMessage(ValueError, "Escolha o CNPJ"):
            BillingService._items_from_preview(self.order, [])

    def test_cnpj_inativo_recusa(self) -> None:
        self.balcao.is_active = False
        self.balcao.save(update_fields=["is_active"])
        pedido = [{"recipient_type": "customer", "category": "deductible",
                   "empresa_id": str(self.balcao.pk)}]
        with self.assertRaisesMessage(ValueError, "CNPJ não encontrado"):
            BillingService._items_from_preview(self.order, pedido)

    def test_sem_empresa_cadastrada_fatura_como_antes(self) -> None:
        Empresa.objects.all().delete()
        assert set(self._faturar([]).values()) == {None}


class EmpresaPadraoTestCase(TenantTestCase):
    """Com um CNPJ só, ele é o padrão de todo mundo."""

    def test_unica_empresa_e_o_padrao(self) -> None:
        unica = Empresa.objects.create(cnpj="33333333000133", nome_fantasia="Única",
                                       razao_social="Única LTDA")
        assert Empresa.padrao_para("insurer") == unica
        assert Empresa.escolher(None, "customer") == unica
