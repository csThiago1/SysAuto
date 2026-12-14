"""Respostas em cache de um tenant nunca aparecem para outro (chave leva o schema)."""

import hashlib

from django.core.cache import cache
from rest_framework.test import APIClient

from apps.authentication.models import GlobalUser
from apps.tests.base import TenantTestCase

VAZOU = {"vazou_de_outro_tenant": True}


class CachePorTenantTestCase(TenantTestCase):
    def setUp(self) -> None:
        super().setUp()
        email = "cache-tenant@dscar.com"
        self.user = GlobalUser.objects.create(
            email=email, email_hash=hashlib.sha256(email.encode()).hexdigest(), name="Cache"
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user, token={"role": "MANAGER"})
        self.client.defaults["SERVER_NAME"] = self.domain.domain

    def _envenena(self, *chaves: str) -> None:
        """Grava o valor de 'outro tenant' na chave antiga (sem schema) e na de outro schema."""
        for chave in chaves:
            cache.set(chave, VAZOU, timeout=300)

    def test_dashboard_do_gerente_nao_le_cache_de_outro_tenant(self) -> None:
        self._envenena("dashboard:manager", "dashboard:manager:outro_tenant")
        resp = self.client.get("/api/v1/service-orders/dashboard/stats/")
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("vazou_de_outro_tenant", resp.json())
        self.assertIsNotNone(cache.get("dashboard:manager:test"))

    def test_dashboard_do_consultor_nao_le_cache_de_outro_tenant(self) -> None:
        self.client.force_authenticate(user=self.user, token={"role": "CONSULTANT"})
        self._envenena(f"dashboard:consultant:{self.user.pk}")
        resp = self.client.get("/api/v1/service-orders/dashboard/stats/")
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("vazou_de_outro_tenant", resp.json())

    def test_catalogo_de_servicos_nao_le_cache_de_outro_tenant(self) -> None:
        self._envenena("service_catalog:active", "service_catalog:active:outro_tenant")
        resp = self.client.get("/api/v1/service-orders/service-catalog/")
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("vazou_de_outro_tenant", resp.json())

    def test_dashboard_de_compras_nao_le_cache_de_outro_tenant(self) -> None:
        self._envenena("dashboard:compras", "dashboard:compras:outro_tenant")
        resp = self.client.get("/api/v1/purchasing/dashboard-stats/")
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("vazou_de_outro_tenant", resp.json())
