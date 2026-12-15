"""Base de teste do projeto: tenant reaproveitado entre classes, com o ciclo do TestCase ligado."""

from django.db import connection
from django.test import TestCase
from django_tenants.test.cases import FastTenantTestCase
from django_tenants.utils import get_tenant_domain_model


class TenantTestCase(FastTenantTestCase):
    """Cria o schema ``test`` uma vez e o reaproveita em todas as classes.

    O ``TenantTestCase`` do django-tenants cria e migra o schema a cada classe (~45 s) e não
    chama ``super().setUpClass()``, então ``setUpTestData``, o atomic de classe e o
    ``override_settings`` de classe nunca rodavam. Aqui o tenant é criado (ou achado) fora do
    atomic e o ``TestCase.setUpClass`` roda depois, desfazendo tudo de cada classe no fim.
    """

    @classmethod
    def get_test_schema_name(cls) -> str:
        return "test"

    @classmethod
    def get_test_tenant_domain(cls) -> str:
        return "tenant.test.com"

    @classmethod
    def setUpClass(cls) -> None:
        FastTenantTestCase.setUpClass.__func__(cls)  # type: ignore[attr-defined]
        cls.domain = cls._domain_da_classe()
        TestCase.setUpClass.__func__(cls)  # type: ignore[attr-defined]

    def setUp(self) -> None:
        # Requisição que o middleware resolve para outro schema deixa a conexão lá; cada teste
        # volta a começar no schema do tenant.
        connection.set_tenant(self.tenant)
        super().setUp()

    @classmethod
    def tearDownClass(cls) -> None:
        TestCase.tearDownClass.__func__(cls)  # type: ignore[attr-defined]
        connection.set_schema_to_public()

    @classmethod
    def _domain_da_classe(cls):  # type: ignore[no-untyped-def]
        """Domínio pedido por esta classe (``setup_domain`` pode trocar o nome), criado se faltar.

        Fica fora do atomic de classe, como o tenant, porque é reaproveitado pelas outras classes.
        """
        domain_model = get_tenant_domain_model()
        domain = domain_model(tenant=cls.tenant, domain=cls.get_test_tenant_domain())
        cls.setup_domain(domain)
        existing = domain_model.objects.filter(domain=domain.domain).first()
        if existing is not None:
            return existing
        domain.is_primary = False
        domain.save()
        return domain
