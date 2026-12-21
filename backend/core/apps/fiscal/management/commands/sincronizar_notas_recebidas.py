"""Busca as notas emitidas contra os CNPJs do grupo em todos os tenants (manifesto).

Uso (timer paddock-notas na VM, sem Celery):
    python manage.py sincronizar_notas_recebidas

Mesmo serviço do beat e do botão "Sincronizar" da tela. Empresa sem certificado vira
"pulado" e a próxima segue. Nunca imprime XML, certificado ou chave.
"""
import logging
from typing import Any

from django.core.management.base import BaseCommand
from django_tenants.utils import get_public_schema_name, schema_context

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    """Sincroniza NF-e/NFS-e recebidas de todas as empresas de todos os tenants."""

    help = "Sincroniza as notas recebidas (Distribuição DF-e + ADN) de todos os tenants."

    def handle(self, *args: Any, **opts: Any) -> None:
        from apps.fiscal.proprio.manifesto import sincronizar_empresas
        from apps.tenants.models import Company

        schemas = Company.objects.exclude(schema_name=get_public_schema_name()).values_list(
            "schema_name", flat=True
        )
        for schema in schemas:
            with schema_context(schema):
                resultados = sincronizar_empresas()
            novos = sum(r.novos for r in resultados)
            pulados = sum(1 for r in resultados if r.pulado)
            logger.info("[Fiscal] notas recebidas (%s): %d novas, %d pulados", schema, novos, pulados)
            self.stdout.write(f"{schema}: {novos} novas, {pulados} pulados")
