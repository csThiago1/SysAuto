"""
Paddock Solutions — Accounts Receivable — testes da listagem.

Cobre o chao da tela de Contas a Receber: a busca acha pelo cliente, o filtro de
vencimento usa due_date_gte/lte e os totais dos cartoes somam todos os titulos
(nao so a primeira pagina).
"""

import hashlib
import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from django.utils import timezone
from apps.tests.base import TenantTestCase
from rest_framework.test import APIClient

from apps.accounts_receivable.models import (
    ReceivableDocument,
    ReceivableReceipt,
    ReceivableStatus,
)
from apps.authentication.models import GlobalUser

URL = "/api/v1/accounts-receivable/documents/"


class ARListTestCase(TenantTestCase):
    """Base: usuario MANAGER autenticado."""

    def setUp(self) -> None:
        super().setUp()
        email = "lista-ar@example.com"
        self.user = GlobalUser.objects.create_user(
            email=email,
            password="test123",
            name="Lista AR",
            email_hash=hashlib.sha256(email.encode()).hexdigest(),
        )
        self.today: date = timezone.localdate()

        self.client = APIClient()
        self.client.defaults["SERVER_NAME"] = self.domain.domain
        self.client.defaults["HTTP_HOST"] = self.domain.domain
        self.client.force_authenticate(user=self.user, token={"role": "MANAGER"})

    def _doc(self, **overrides: Any) -> ReceivableDocument:
        data: dict[str, Any] = {
            "customer_id": uuid.uuid4(),
            "customer_name": "Cliente Alfa",
            "description": "Titulo de teste",
            "amount": Decimal("100.00"),
            "due_date": self.today + timedelta(days=10),
            "competence_date": self.today,
            "status": ReceivableStatus.OPEN,
            "created_by": self.user,
        }
        data.update(overrides)
        return ReceivableDocument.objects.create(**data)


class TestListDocuments(ARListTestCase):
    """GET /documents/ com busca e filtro de vencimento."""

    def test_search_matches_customer_name(self) -> None:
        """B2: ?search= acha pelo nome do cliente, nao so pela descricao."""
        self._doc(description="Funilaria porta")
        self._doc(customer_name="Cliente Beta", description="Pintura capo")
        resp = self.client.get(URL, {"search": "Beta"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["count"], 1)
        self.assertEqual(resp.data["results"][0]["customer_name"], "Cliente Beta")

    def test_due_date_filter_params(self) -> None:
        """B1: contrato do filtro de vencimento — due_date_gte / due_date_lte."""
        self._doc(description="Vence logo", due_date=self.today + timedelta(days=5))
        self._doc(description="Vence depois", due_date=self.today + timedelta(days=40))
        resp = self.client.get(
            URL,
            {
                "due_date_gte": str(self.today + timedelta(days=30)),
                "due_date_lte": str(self.today + timedelta(days=60)),
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["count"], 1)
        self.assertEqual(resp.data["results"][0]["description"], "Vence depois")

    def test_competence_date_filter_and_list_fields(self) -> None:
        """Filtro de competencia (competence_date_gte/lte) e os campos novos da lista."""
        os_id = uuid.uuid4()
        self._doc(description="Mes passado", competence_date=self.today - timedelta(days=40))
        self._doc(description="Deste mes", service_order_id=os_id)
        resp = self.client.get(
            URL,
            {
                "competence_date_gte": str(self.today - timedelta(days=5)),
                "competence_date_lte": str(self.today),
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["count"], 1)
        row = resp.data["results"][0]
        self.assertEqual(row["description"], "Deste mes")
        self.assertEqual(row["competence_date"], str(self.today))
        self.assertEqual(row["service_order_id"], str(os_id))


class TestSummary(ARListTestCase):
    """GET /documents/summary/ — totais dos cartoes."""

    def test_summary_sums_beyond_first_page(self) -> None:
        """B3: totais somados no banco, alem dos 25 titulos da primeira pagina."""
        for _ in range(30):
            self._doc()  # 30 x 100,00 em aberto
        self._doc(amount=Decimal("50.00"), due_date=self.today - timedelta(days=1))
        self._doc(amount=Decimal("70.00"), due_date=self.today)
        recebido = self._doc(
            amount=Decimal("200.00"),
            amount_received=Decimal("200.00"),
            due_date=self.today,
            status=ReceivableStatus.RECEIVED,
        )
        ReceivableReceipt.objects.create(
            document=recebido, receipt_date=self.today, amount=Decimal("200.00"),
            created_by=self.user,
        )
        self._doc(amount=Decimal("999.00"), status=ReceivableStatus.CANCELLED)

        resp = self.client.get(f"{URL}summary/")

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Decimal(resp.data["total_open"]), Decimal("3120.00"))
        self.assertEqual(Decimal(resp.data["total_overdue"]), Decimal("50.00"))
        self.assertEqual(Decimal(resp.data["settled_this_month"]), Decimal("200.00"))
        self.assertEqual(Decimal(resp.data["due_today"]), Decimal("70.00"))

    def test_summary_without_documents_returns_zeros(self) -> None:
        """B3: sem titulos, os quatro totais vem como "0.00" (nunca null)."""
        resp = self.client.get(f"{URL}summary/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            resp.data,
            {
                "total_open": "0.00",
                "total_overdue": "0.00",
                "settled_this_month": "0.00",
                "due_today": "0.00",
            },
        )


class TestSummaryPorDataEBaixa(ARListTestCase):
    """Fatia 8: cartões batem com a lista (vencido pela data, recebido pelas baixas)."""

    def _baixa(self, doc: ReceivableDocument, valor: str, quando: date, **kw: Any) -> None:
        ReceivableReceipt.objects.create(
            document=doc, receipt_date=quando, amount=Decimal(valor), created_by=self.user, **kw
        )

    def test_total_a_receber_inclui_vencido_ja_marcado_pela_tarefa(self) -> None:
        self._doc(amount=Decimal("100.00"))
        self._doc(
            amount=Decimal("40.00"),
            due_date=self.today - timedelta(days=3),
            status=ReceivableStatus.OVERDUE,
        )
        resp = self.client.get(f"{URL}summary/")
        self.assertEqual(Decimal(resp.data["total_open"]), Decimal("140.00"))
        self.assertEqual(Decimal(resp.data["total_overdue"]), Decimal("40.00"))

    def test_recebido_no_mes_soma_baixas_pela_data_do_recebimento(self) -> None:
        # vence mês que vem, recebido em parte hoje: entra
        parcial = self._doc(
            amount=Decimal("300.00"),
            amount_received=Decimal("120.00"),
            due_date=self.today + timedelta(days=40),
            status=ReceivableStatus.PARTIAL,
        )
        self._baixa(parcial, "120.00", self.today)
        # baixa estornada não entra
        self._baixa(parcial, "50.00", self.today, is_active=False)
        # baixa de 2 meses atrás não entra
        antigo = self._doc(amount=Decimal("80.00"), status=ReceivableStatus.RECEIVED)
        self._baixa(antigo, "80.00", self.today - timedelta(days=65))

        resp = self.client.get(f"{URL}summary/")
        self.assertEqual(Decimal(resp.data["settled_this_month"]), Decimal("120.00"))

    def test_filtro_vencido_usa_a_data(self) -> None:
        self._doc(description="parcial vencido", amount=Decimal("90.00"),
                  amount_received=Decimal("10.00"), status=ReceivableStatus.PARTIAL,
                  due_date=self.today - timedelta(days=2))
        self._doc(description="em dia")
        resp = self.client.get(URL, {"status": "overdue"})
        self.assertEqual([r["description"] for r in resp.data["results"]], ["parcial vencido"])
        resp = self.client.get(URL, {"status": "partial"})
        self.assertEqual(resp.data["count"], 0)


class TestListaComCarro(ARListTestCase):
    """Fatia 4 (F04): a lista mostra a OS, a placa, o veículo e a seguradora, e busca pelo carro."""

    def setUp(self) -> None:
        super().setUp()
        from apps.insurers.models import Insurer
        from apps.service_orders.models import ServiceOrder

        seguradora = Insurer.objects.create(
            name="Lista Seguros S.A.", trade_name="Lista Seguros",
            cnpj="11.222.333/0001-81", cnpjs=["11222333000181"],
        )
        self.os = ServiceOrder.objects.create(
            number=7781, plate="ABC1D23", make="Fiat", model="Argo",
            customer_name="Cliente Carro", customer_type="insurer", insurer=seguradora,
            created_by=self.user,
        )
        self._doc(description="Titulo da OS", service_order_id=self.os.pk,
                  payer_type="insurer", category="services")
        self._doc(description="Titulo manual")

    def test_lista_traz_dados_da_os(self) -> None:
        resp = self.client.get(URL, {"search": "Titulo da OS"})
        row = resp.data["results"][0]
        self.assertEqual(
            (row["os_number"], row["plate"], row["vehicle"], row["insurer_name"],
             row["payer_type"], row["category"]),
            (7781, "ABC1D23", "Fiat Argo", "Lista Seguros", "insurer", "services"),
        )

    def test_busca_pela_placa_com_hifen_e_pelo_numero(self) -> None:
        for termo in ("abc-1d23", "7781"):
            resp = self.client.get(URL, {"search": termo})
            self.assertEqual(
                [r["description"] for r in resp.data["results"]], ["Titulo da OS"], termo
            )


class TestFiltroPorPagador(ARListTestCase):
    """Fatia 5 (F07): 'só seguradora' e 'só franquia' na lista."""

    def test_filtra_por_pagador_e_categoria(self) -> None:
        self._doc(description="seguradora servicos", payer_type="insurer", category="services")
        self._doc(description="cliente franquia", payer_type="customer", category="deductible")
        self._doc(description="manual")
        por_pagador = self.client.get(URL, {"payer_type": "insurer"})
        self.assertEqual([r["description"] for r in por_pagador.data["results"]], ["seguradora servicos"])
        por_categoria = self.client.get(URL, {"category": "deductible"})
        self.assertEqual([r["description"] for r in por_categoria.data["results"]], ["cliente franquia"])


class TestTituloPorCnpj(ARListTestCase):
    """Multi-CNPJ: o título manual escolhe o CNPJ e a lista filtra por ele."""

    def test_cria_com_cnpj_e_filtra(self) -> None:
        from apps.pricing_profile.models import Empresa

        a = Empresa.objects.create(cnpj="44444444000144", nome_fantasia="A", razao_social="A")
        Empresa.objects.create(cnpj="55555555000155", nome_fantasia="B", razao_social="B")
        payload = {
            "customer_id": "00000000-0000-0000-0000-000000000001",
            "customer_name": "Cliente CNPJ",
            "description": "manual com cnpj",
            "amount": "100.00",
            "due_date": "2026-12-30",
            "competence_date": "2026-12-14",
        }
        sem_escolha = self.client.post(URL, payload, format="json")
        self.assertEqual(sem_escolha.status_code, 400, sem_escolha.data)
        self.assertIn("empresa_id", sem_escolha.data)

        criado = self.client.post(URL, {**payload, "empresa_id": str(a.pk)}, format="json")
        self.assertEqual(criado.status_code, 201, criado.data)
        self.assertEqual(criado.data["empresa_nome"], "A")
        self._doc(description="sem cnpj")
        filtrado = self.client.get(URL, {"empresa": str(a.pk)})
        self.assertEqual([r["description"] for r in filtrado.data["results"]], ["manual com cnpj"])

    def test_parcelamento_leva_o_cnpj(self) -> None:
        from apps.pricing_profile.models import Empresa

        unica = Empresa.objects.create(cnpj="66666666000166", nome_fantasia="U", razao_social="U")
        resp = self.client.post(
            URL + "installments/",
            {
                "customer_id": "00000000-0000-0000-0000-000000000002",
                "customer_name": "Parcelado",
                "description": "parcelado",
                "amount": "300.00",
                "due_date": "2026-12-30",
                "competence_date": "2026-12-14",
                "num_parcelas": 3,
                "interval_days": 30,
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual({r["empresa"] for r in resp.data}, {unica.pk})
