"""
Paddock Solutions — Service Orders: Delivery Service
Logica de entrega da OS ao cliente.
"""

import logging
from typing import Any

from django.db import transaction
from rest_framework.exceptions import ValidationError

logger = logging.getLogger(__name__)


class ServiceOrderDeliveryService:
    """Logica de entrega da OS ao cliente."""

    @classmethod
    @transaction.atomic
    def deliver(
        cls,
        order: "ServiceOrder",
        data: dict[str, Any],
        delivered_by_id: str,
    ) -> "ServiceOrder":
        """
        Entrega a OS ao cliente.

        Regras:
        - OS deve estar no status 'ready'
        - Pode sair sem faturar: não exige nota nem cria título (o faturamento cria)
        - Cria BudgetSnapshot com trigger='delivery'
        - Cria ActivityLog com tipo 'delivery'
        - Registra mileage_out e notas se fornecidos

        Args:
            order: Instancia da ServiceOrder (deve estar em status 'ready').
            data: Payload validado (mileage_out, notes, nfe_key, nfse_number).
            delivered_by_id: UUID do usuario realizando a entrega.

        Raises:
            ValidationError: Se status invalido.

        Returns:
            ServiceOrder com status 'delivered'.
        """
        from django.utils import timezone

        from apps.service_orders.models import ActivityType, ServiceOrderActivityLog
        from apps.service_orders.services.order_service import _ServiceOrderCoreMixin

        if order.status != "ready":
            raise ValidationError(
                {
                    "detail": f"OS deve estar 'Pronto para Entrega' para ser entregue. Status atual: {order.status}"
                }
            )

        now = timezone.now()

        # Aplicar campos do payload
        if data.get("mileage_out"):
            order.mileage_out = data["mileage_out"]
        if data.get("notes"):
            order.notes = (order.notes + "\n" + data["notes"]).strip()
        nf_issued_now = False
        if data.get("nfe_key"):
            order.nfe_key = data["nfe_key"]
            if not order.invoice_issued:
                order.invoice_issued = True
                nf_issued_now = True
        if data.get("nfse_number"):
            order.nfse_number = data["nfse_number"]
            if not order.invoice_issued:
                order.invoice_issued = True
                nf_issued_now = True

        # Atualizar status e datas de entrega
        order.status = "delivered"
        if not order.client_delivery_date:
            order.client_delivery_date = now
        if not order.delivered_at:
            order.delivered_at = now

        order.save()

        # Agenda os retornos pós-entrega. Nunca interrompe a entrega: regra mal
        # cadastrada não pode impedir o carro de sair da oficina.
        try:
            from apps.followups.services import schedule_for_delivery

            schedule_for_delivery(order_id=str(order.pk), delivered_at=order.delivered_at)
        except Exception as exc:
            logger.warning("Falha ao agendar retornos da OS %s: %s", order.pk, type(exc).__name__)

        # Log de nota fiscal emitida na entrega
        if nf_issued_now:
            ServiceOrderActivityLog.objects.create(
                service_order=order,
                user_id=delivered_by_id,
                activity_type="invoice_issued",
                description=f"Nota fiscal registrada na entrega: {order.nfe_key or order.nfse_number}",
            )

        # Snapshot do orcamento final
        # Use the composed ServiceOrderService to access create_budget_snapshot
        from apps.service_orders.services import ServiceOrderService

        ServiceOrderService.create_budget_snapshot(
            order=order,
            trigger="delivery",
            created_by_id=delivered_by_id,
        )

        # Log de atividade
        from apps.authentication.models import GlobalUser

        user = GlobalUser.objects.filter(id=delivered_by_id).first()
        user_name = user.get_full_name() or user.email if user else "Usuario"

        ServiceOrderActivityLog.objects.create(
            service_order=order,
            user_id=delivered_by_id,
            activity_type=ActivityType.DELIVERY,
            description=f"{user_name} realizou a entrega do veículo ao cliente.",
            metadata={
                "mileage_out": order.mileage_out,
                "invoice_issued": order.invoice_issued,
                "delivered_at": now.isoformat(),
            },
        )

        # A entrega não cria título: o A Receber nasce só do "Faturar OS" (E01). OS entregue
        # sem faturar aparece como pendente de fechamento (is_invoiced/is_paid).

        logger.info(
            "OS #%d: entregue ao cliente por user_id=%s",
            order.number,
            delivered_by_id,
        )
        return order
