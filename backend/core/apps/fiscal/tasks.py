"""
Paddock Solutions — Fiscal — Celery Tasks
Ciclo 06B: skeleton poll_fiscal_document
Ciclo 06C: lógica completa — delega a FiscalService.consult()

poll_fiscal_document: polling de status da NFS-e no emissor próprio.
Agendado após emissão (countdown=10s). Retry fixo de 10s até 60 tentativas (10 min).
"""

import logging

from celery import shared_task

logger = logging.getLogger(__name__)

# Máximo de tentativas (60 * 10s = 10 min de janela)
POLL_MAX_ATTEMPTS: int = 60

# Estados terminais — polling deve parar ao atingir qualquer um destes
POLL_TERMINAL_STATUSES: frozenset[str] = frozenset({"authorized", "rejected", "cancelled"})


@shared_task(
    bind=True,
    max_retries=POLL_MAX_ATTEMPTS,
    default_retry_delay=10,
    retry_backoff=False,  # intervalo fixo de 10s para NFS-e
)
def poll_fiscal_document(self, document_id: str, tenant_schema: str) -> dict:  # type: ignore[type-arg]
    """Consulta status de documento fiscal no emissor próprio e atualiza FiscalDocument.

    Ciclo:
    1. Busca FiscalDocument por UUID
    2. Se status não é "pending" → encerra (já processado pelo FiscalService)
    3. FiscalService.consult(doc) → atualiza doc no banco
    4. Se ainda pending após consult → raise self.retry(countdown=10)
    5. Se authorized/rejected/cancelled → encerra

    Args:
        document_id: UUID string do FiscalDocument.
        tenant_schema: Schema do tenant (ex: "tenant_dscar") — FiscalDocument é tenant-aware.

    Returns:
        Dict com document_id, status e attempt.
    """
    # Imports lazy — evita import circular com FiscalService
    from django_tenants.utils import schema_context

    from apps.fiscal.exceptions import EmissorServerError
    from apps.fiscal.models import FiscalDocument
    from apps.fiscal.services.fiscal_service import FiscalService

    with schema_context(tenant_schema):
        try:
            doc = FiscalDocument.objects.get(pk=document_id)
        except FiscalDocument.DoesNotExist:
            logger.warning("poll_fiscal_document: doc %s não encontrado.", document_id)
            return {"document_id": document_id, "error": "not_found"}

        # Outra chamada já processou o documento
        if doc.status != FiscalDocument.Status.PENDING:
            logger.debug(
                "poll_fiscal_document: doc %s já em status '%s' — encerrando.",
                document_id,
                doc.status,
            )
            return {"document_id": document_id, "status": doc.status, "skipped": True}

        # Delegar consulta ao FiscalService
        try:
            doc = FiscalService.consult(doc)
        except EmissorServerError as exc:
            logger.warning(
                "poll_fiscal_document: erro retryable para doc %s: %s",
                document_id,
                type(exc).__name__,
            )
            raise self.retry(exc=exc, countdown=10)
        except Exception as exc:
            logger.error(
                "poll_fiscal_document: erro não retryable para doc %s: %s",
                document_id,
                exc,
            )
            return {"document_id": document_id, "error": str(type(exc).__name__)}

        # Ainda pendente → retry
        if doc.status == FiscalDocument.Status.PENDING:
            logger.debug(
                "poll_fiscal_document: doc %s ainda pending — agendando retry (attempt %d/%d).",
                document_id,
                self.request.retries + 1,
                POLL_MAX_ATTEMPTS,
            )
            raise self.retry(countdown=10)

        logger.info(
            "poll_fiscal_document: doc %s resolvido com status '%s'.",
            document_id,
            doc.status,
        )
        return {"document_id": document_id, "status": doc.status}



@shared_task(bind=True, max_retries=1)
def sincronizar_notas_recebidas(self, tenant_schema: str) -> int:  # type: ignore[no-untyped-def]
    """Baixa NF-e/NFS-e emitidas contra os CNPJs do grupo (e dá ciência automática).

    Args:
        tenant_schema: Schema do tenant (ex: "tenant_dscar").

    Returns:
        Quantidade de notas novas.
    """
    from django_tenants.utils import schema_context

    from apps.fiscal.proprio.manifesto import sincronizar_empresas

    with schema_context(tenant_schema):
        resultados = sincronizar_empresas()
    novos = sum(r.novos for r in resultados)
    logger.info("[Fiscal] notas recebidas (%s): %d novas", tenant_schema, novos)
    return novos


@shared_task(bind=True, max_retries=1)
def sincronizar_notas_recebidas_todos_tenants(self) -> None:  # type: ignore[no-untyped-def]
    """Enfileira ``sincronizar_notas_recebidas`` por tenant (ponto de entrada do beat)."""
    from apps.tenants.models import Company

    schemas = Company.objects.filter(schema_name__startswith="tenant_").values_list(
        "schema_name", flat=True
    )
    for schema in schemas:
        sincronizar_notas_recebidas.delay(schema)


# Varredura: nota pendente parada há mais disso é consultada (processo morto no envio)
# 5 min: o envio (fase B) pode durar ~3,5 min com TIMEOUT=(10, 60) e a consulta de adoção
PENDENTE_PARADA_HA_MINUTOS: int = 5
# Abandonada há mais disso não é consultada: a DPS sem chave sairia com a data antiga
PENDENTE_CRIADA_HA_DIAS: int = 7
PENDENTES_POR_EXECUCAO: int = 50


@shared_task
def consultar_nfe_pendentes(tenant_schema: str) -> int:
    """Consulta as NF-e/NFC-e (pela chave) e NFS-e (pelo ref) ``pending`` paradas de um tenant.

    Rede de segurança para processo morto entre gravar o documento e gravar a resposta da
    SEFAZ/Sefin. Um erro numa nota não para as outras. O nome ficou ``nfe`` por causa do beat.

    Args:
        tenant_schema: Schema do tenant (ex: "tenant_dscar").

    Returns:
        Quantidade de notas consultadas sem erro.
    """
    from datetime import timedelta

    from django.db.models import F, Q
    from django.utils import timezone
    from django_tenants.utils import schema_context

    from apps.fiscal.models import FiscalDocument
    from apps.fiscal.services.fiscal_service import FiscalService

    agora = timezone.now()
    limite = agora - timedelta(minutes=PENDENTE_PARADA_HA_MINUTOS)
    criada_desde = agora - timedelta(days=PENDENTE_CRIADA_HA_DIAS)
    consultadas = 0
    with schema_context(tenant_schema):
        # NF-e sem chave ou de outro ambiente nunca resolve: tomaria a vaga das outras.
        # A NFS-e é consultada pelo ref (o consult acha pela DPS), então vale sem chave.
        pendentes = (
            FiscalDocument.objects.filter(
                Q(
                    document_type__in=(
                        FiscalDocument.DocumentType.NFE,
                        FiscalDocument.DocumentType.NFCE,
                    ),
                    key__gt="",
                )
                | Q(document_type=FiscalDocument.DocumentType.NFSE),
                status=FiscalDocument.Status.PENDING,
                updated_at__lt=limite,
                created_at__gte=criada_desde,
                environment=F("config__environment"),
            )
            .select_related("config")
            .order_by("updated_at")[:PENDENTES_POR_EXECUCAO]
        )
        for doc in pendentes:
            try:
                FiscalService.consult(doc)
                consultadas += 1
            except Exception as exc:  # noqa: BLE001 - uma nota com erro não para as outras
                logger.warning(
                    "Varredura de notas pendentes: doc %s não consultado (%s)",
                    doc.pk,
                    type(exc).__name__,
                )
    return consultadas


@shared_task
def consultar_nfe_pendentes_todos_tenants() -> None:
    """Enfileira ``consultar_nfe_pendentes`` (NF-e, NFC-e e NFS-e) por tenant (beat)."""
    from apps.tenants.models import Company

    schemas = Company.objects.filter(schema_name__startswith="tenant_").values_list(
        "schema_name", flat=True
    )
    for schema in schemas:
        consultar_nfe_pendentes.delay(schema)
