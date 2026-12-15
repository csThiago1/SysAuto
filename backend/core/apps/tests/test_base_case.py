"""A base de teste reaproveita o tenant e liga setUpTestData, override de classe e isolamento."""

from django.conf import settings
from django.db import connection
from django.test import override_settings

from apps.authentication.models import GlobalUser
from apps.tests.base import TenantTestCase

USERNAME_ISOLAMENTO = "isolamento-entre-classes"


class TestSetUpTestData(TenantTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.marcador = "rodou"

    def test_setup_test_data_roda(self) -> None:
        self.assertEqual(self.marcador, "rodou")

    def test_schema_do_tenant(self) -> None:
        self.assertEqual(connection.schema_name, "test")
        self.assertEqual(self.domain.tenant_id, self.tenant.pk)


@override_settings(PAGINATION_SENTINELA_BASE=123)
class TestOverrideDeClasse(TenantTestCase):
    def test_override_settings_de_classe_vale(self) -> None:
        self.assertEqual(settings.PAGINATION_SENTINELA_BASE, 123)


class TestIsolamentoA(TenantTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        GlobalUser.objects.create(
            username=USERNAME_ISOLAMENTO, email="isolamento@test.local", name="Isolamento"
        )

    def test_a_ve_o_proprio_usuario(self) -> None:
        self.assertTrue(GlobalUser.objects.filter(username=USERNAME_ISOLAMENTO).exists())


class TestIsolamentoB(TenantTestCase):
    def test_b_nao_ve_o_usuario_de_a(self) -> None:
        self.assertFalse(GlobalUser.objects.filter(username=USERNAME_ISOLAMENTO).exists())

    def test_mesmo_schema_reaproveitado(self) -> None:
        from apps.tenants.models import Company

        self.assertEqual(Company.objects.filter(schema_name="test").count(), 1)


class TestDominioProprio(TenantTestCase):
    @classmethod
    def setup_domain(cls, domain) -> None:  # type: ignore[no-untyped-def]
        domain.domain = "dominio-proprio.test.com"

    def test_dominio_da_classe_existe(self) -> None:
        self.assertEqual(self.domain.domain, "dominio-proprio.test.com")
        self.assertEqual(self.domain.tenant_id, self.tenant.pk)


class TestSchemaVoltaAoTenant(TenantTestCase):
    """Um teste que deixa a conexão no schema público não contamina o seguinte."""

    def test_1_deixa_no_publico(self) -> None:
        connection.set_schema_to_public()
        self.assertEqual(connection.schema_name, "public")

    def test_2_comeca_no_tenant(self) -> None:
        self.assertEqual(connection.schema_name, self.tenant.schema_name)
