"""
Paddock Solutions — Fiscal — FiscalService
Ciclo 06B: skeleton funcional (_raise_for_http, get_config)
Ciclo 06C: emit_nfse, emit_manual_nfse, cancel, consult — implementação completa
Ciclo 07A: emit_nfe, emit_manual_nfe — NF-e de produto (Regime Normal)

Responsabilidades:
- Orquestrar chamadas ao FocusNFeClient
- Persistir FiscalEvent (auditoria imutável)
- Traduzir http_status → exceção de domínio via _raise_for_http()
- Atualizar FiscalDocument conforme resposta da Focus
"""

import logging
from typing import TYPE_CHECKING, Any

from django.db import transaction
from django.utils import timezone

from apps.fiscal.clients.focus_nfe_client import FocusNFeClient, FocusResponse
from apps.fiscal.exceptions import (
    FiscalDocumentAlreadyAuthorized,
    FiscalInvalidStatus,
    FiscalValidationError,
    FocusAuthError,
    FocusConflict,
    FocusNotFoundError,
    FocusRateLimitError,
    FocusServerError,
    FocusValidationError,
    NfceBuilderError,
    NfeBuilderError,
    NfseBuilderError,
)
from apps.fiscal.proprio.nfse_nacional import NfseNacionalEmissor

if TYPE_CHECKING:
    from apps.fiscal.models import FiscalConfigModel, FiscalDocument

logger = logging.getLogger(__name__)

# Mapeamento status Focus → status local
_FOCUS_STATUS_MAP: dict[str, str] = {
    "autorizado": "authorized",
    "autorizado_fora_horario": "authorized",
    "processando_autorizacao": "pending",
    "em_homologacao": "pending",
    "erro_autorizacao": "rejected",
    "denegado": "rejected",
    "cancelado": "cancelled",
    "pendente": "pending",
}


class FiscalService:
    """Serviço de emissão e gerenciamento de documentos fiscais.

    Todos os métodos de emissão são @transaction.atomic.
    _raise_for_http() é o único ponto de mapeamento HTTP → exceção de domínio.
    """

    @classmethod
    def get_config(cls, cnpj: str | None = None) -> "FiscalConfigModel":
        """Retorna a configuração fiscal ativa; com cnpj, a do emissor desse CNPJ.

        Raises:
            FiscalConfigModel.DoesNotExist: Nenhum emissor cadastrado (para o CNPJ).
        """
        from apps.fiscal.models import FiscalConfigModel

        ativas = FiscalConfigModel.objects.filter(is_active=True)
        if not cnpj:
            return ativas.get()
        config = ativas.filter(cnpj=cnpj).first()
        if config is None:
            raise FiscalConfigModel.DoesNotExist(
                f"Nenhum emissor fiscal ativo para o CNPJ {cnpj}."
            )
        return config

    @classmethod
    def _make_client(cls, config: "FiscalConfigModel") -> FocusNFeClient:
        """Cria FocusNFeClient com token e base_url da config (não das settings)."""
        base_url = (
            "https://api.focusnfe.com.br"
            if config.environment == "producao"
            else "https://homologacao.focusnfe.com.br"
        )
        token = config.focus_token or ""
        return FocusNFeClient(token=token, base_url=base_url)

    @classmethod
    def _make_nfse_client(
        cls, config: "FiscalConfigModel"
    ) -> FocusNFeClient | NfseNacionalEmissor:
        """Cliente de NFS-e do emissor: próprio se ``provedor_nfse == "proprio"``, senão Focus.

        Raises:
            CertificadoInvalido: Provedor próprio sem certificado válido do CNPJ do emissor.
        """
        if config.provedor_nfse == "proprio":
            return NfseNacionalEmissor(config)
        return cls._make_client(config)

    @classmethod
    def _make_client_for(
        cls, config: "FiscalConfigModel", doc: "FiscalDocument"
    ) -> FocusNFeClient | NfseNacionalEmissor:
        """Cliente do documento: NFS-e pelo provedor gravado nele; NF-e/NFC-e na Focus."""
        if doc.document_type == "nfse" and doc.provedor == "proprio":
            return NfseNacionalEmissor(config)
        return cls._make_client(config)

    @staticmethod
    def _dps_de_outra_nota(resp: FocusResponse) -> bool:
        """True se o emissor próprio devolveu 409 DPS_DE_OUTRA_NOTA."""
        if resp.status_code != 409:
            return False
        erros = (resp.data or {}).get("erros") or [{}]
        return isinstance(erros[0], dict) and erros[0].get("codigo") == "DPS_DE_OUTRA_NOTA"

    @classmethod
    def _rejeitar_dps_de_outra_nota(
        cls, doc: "FiscalDocument", resp: FocusResponse
    ) -> "FiscalDocument":
        """Grava o documento como REJECTED (sem exceção) para queimar o número da DPS.

        Levantar dentro do ``@transaction.atomic`` desfaria o documento e o incremento da
        sequência, e toda nova tentativa reusaria o mesmo número e daria 409 de novo.
        """
        erros = (resp.data or {}).get("erros") or [{}]
        erro = erros[0] if isinstance(erros[0], dict) else {}
        doc.status = doc.Status.REJECTED
        doc.mensagem_sefaz = str(erro.get("mensagem", ""))
        doc.natureza_rejeicao = str(erro.get("codigo", ""))
        doc.ultima_resposta = resp.data or {}
        doc.save(update_fields=["status", "mensagem_sefaz", "natureza_rejeicao",
                                "ultima_resposta"])
        return doc

    @staticmethod
    def _pendente_do_emissor_proprio(config: "FiscalConfigModel", resp: FocusResponse) -> bool:
        """True se o emissor próprio não soube dizer se a DPS virou nota (503).

        Nesse caso o documento fica PENDING e o polling resolve; não se levanta exceção
        para não desfazer o FiscalDocument nem o incremento da sequência (o número da DPS
        não pode ser reaproveitado, pois a Sefin pode já tê-la aceito).
        """
        return config.provedor_nfse == "proprio" and resp.status_code == 503

    @staticmethod
    def _payload_nfse_para(config: "FiscalConfigModel", payload: dict[str, Any]) -> dict[str, Any]:
        """Payload do provedor: a Focus não recebe o que só a DPS própria lê."""
        if config.provedor_nfse == "proprio":
            return payload
        return {k: v for k, v in payload.items() if k not in ("tributos", "numero_pedido")}

    @classmethod
    @transaction.atomic
    def emit_nfse(
        cls,
        service_order: Any,
        config: "FiscalConfigModel | None" = None,
        triggered_by: str = "USER",
        parts_as_service: bool = False,
        extra_payload: dict[str, Any] | None = None,
    ) -> "FiscalDocument":
        """Emite NFS-e a partir de uma OS. NFS-e = somente serviços.

        Idempotente:
        - Se já existe FiscalDocument(service_order=os, status=authorized) → FiscalDocumentAlreadyAuthorized
        - Se já existe FiscalDocument(service_order=os, status=pending) → retorna existente

        Args:
            service_order: OS com customer_type='private' e destinatario FK preenchida.
            config: emissor fiscal; se None, usa get_config().
            triggered_by: "USER" | "USER_MANUAL" | "CELERY" | "WEBHOOK".

        Returns:
            FiscalDocument criado ou existente (se idempotente).

        Raises:
            FiscalDocumentAlreadyAuthorized: OS já tem NFS-e autorizada.
            NfseBuilderError: dados insuficientes para construir o payload.
            FocusValidationError: payload inválido rejeitado pela Focus.
            FocusAuthError: token Focus inválido.
            FocusServerError: erro 5xx na Focus.
        """
        from apps.fiscal.models import FiscalDocument, FiscalEvent
        from apps.fiscal.services.manaus_nfse import ManausNfseBuilder
        from apps.fiscal.services.ref_generator import next_fiscal_ref

        if config is None:
            config = cls.get_config()

        # Verificar idempotência — já existe NFS-e para essa OS?
        existing = (
            FiscalDocument.objects.filter(
                service_order=service_order,
                document_type=FiscalDocument.DocumentType.NFSE,
            )
            .select_for_update()
            .order_by("-created_at")
            .first()
        )
        if existing:
            if existing.status == FiscalDocument.Status.AUTHORIZED:
                raise FiscalDocumentAlreadyAuthorized(
                    f"OS #{service_order.number} já possui NFS-e autorizada (doc pk={existing.pk})."
                )
            if existing.status == FiscalDocument.Status.PENDING:
                logger.info(
                    "emit_nfse idempotente: doc pk=%s já em pending para OS #%s",
                    existing.pk,
                    service_order.number,
                )
                return existing

        # Carregar destinatário
        person = cls._get_person_for_os(service_order)

        # Gerar ref de idempotência
        ref, _seq = next_fiscal_ref(config, "NFSE")

        # Construir payload
        service_order.destinatario = person  # injetar para o builder
        payload = ManausNfseBuilder.build(
            service_order, config, ref, parts_as_service=parts_as_service,
        )
        if extra_payload:
            payload.update(extra_payload)
        if parts_as_service:
            total_value = (service_order.services_total or 0) + (service_order.parts_total or 0)
        else:
            total_value = service_order.services_total or 0

        # Criar FiscalDocument ANTES da chamada HTTP (para garantir audit trail)
        doc = FiscalDocument.objects.create(
            document_type=FiscalDocument.DocumentType.NFSE,
            provedor=config.provedor_nfse,
            status=FiscalDocument.Status.PENDING,
            ref=ref,
            config=config,
            service_order=service_order,
            destinatario=person,
            payload_enviado=payload,
            total_value=total_value,
            series=str(payload.get("serie_dps", "")),
            environment=config.environment,
        )

        FiscalEvent.objects.create(
            document=doc,
            event_type=FiscalEvent.EventType.EMIT_REQUEST,
            payload=payload,
            triggered_by=triggered_by,
        )

        # Chamar Focus
        with cls._make_nfse_client(config) as client:
            resp = client.emit_nfse(ref, cls._payload_nfse_para(config, payload))

        FiscalEvent.objects.create(
            document=doc,
            event_type=FiscalEvent.EventType.EMIT_RESPONSE,
            http_status=resp.status_code,
            response=resp.data or {"raw": resp.raw_text},
            duration_ms=resp.duration_ms,
            triggered_by=triggered_by,
        )

        if config.provedor_nfse == "proprio" and cls._dps_de_outra_nota(resp):
            return cls._rejeitar_dps_de_outra_nota(doc, resp)
        if cls._pendente_do_emissor_proprio(config, resp):
            doc.key = (resp.data or {}).get("chave_nfse", "") or doc.key
        else:
            cls._raise_for_http(resp)

        # Atualizar snapshot de resposta
        doc.ultima_resposta = resp.data or {}
        if resp.data:
            focus_status = resp.data.get("status", "")
            new_status = _FOCUS_STATUS_MAP.get(focus_status, "")
            if new_status and new_status != "pending":
                doc.status = new_status
                cls._apply_focus_data(doc, resp.data)
        doc.save(update_fields=["ultima_resposta", "status", "key", "number",
                                 "caminho_xml", "caminho_pdf", "mensagem_sefaz",
                                 "natureza_rejeicao",
                                 "authorized_at", "cancelled_at"])

        # Agendar polling se ainda pendente
        if doc.status == FiscalDocument.Status.PENDING:
            from django.db import connection

            from apps.fiscal.tasks import poll_fiscal_document
            schema = getattr(connection.tenant, "schema_name", "public")
            poll_fiscal_document.apply_async(args=[str(doc.pk), schema], countdown=10)

        return doc

    @classmethod
    @transaction.atomic
    def emit_manual_nfse(
        cls,
        input_data: dict[str, Any],
        user: Any,
        config: "FiscalConfigModel | None" = None,
    ) -> "FiscalDocument":
        """Emite NFS-e manual (ad-hoc, sem OS vinculada).

        Args:
            input_data: validated_data de ManualNfseInputSerializer.
            user: usuário autenticado (GlobalUser) — salvo em created_by.
            config: emissor; se None, usa get_config().

        Returns:
            FiscalDocument criado.

        Raises:
            NfseBuilderError: Person sem documento ou endereço adequado.
            FiscalValidationError: manual_reason vazio.
        """
        from apps.fiscal.models import FiscalDocument, FiscalEvent
        from apps.fiscal.services.manaus_nfse import ManualNfseBuilder
        from apps.fiscal.services.ref_generator import next_fiscal_ref
        from apps.persons.models import Person

        if config is None:
            config = cls.get_config()

        manual_reason = input_data.get("manual_reason", "").strip()
        if not manual_reason:
            raise FiscalValidationError("manual_reason é obrigatório para emissão manual.")

        person = Person.objects.prefetch_related("documents", "addresses").get(
            pk=input_data["destinatario_id"]
        )

        ref, _seq = next_fiscal_ref(config, "NFSE")
        payload = ManualNfseBuilder.build(input_data, person, config, ref)

        from decimal import Decimal

        itens = input_data.get("itens", [])
        total_value = sum(
            Decimal(str(i.get("valor_unitario", 0))) * Decimal(str(i.get("quantidade", 1)))
            - Decimal(str(i.get("valor_desconto", 0)))
            for i in itens
        )

        doc = FiscalDocument.objects.create(
            document_type=FiscalDocument.DocumentType.NFSE,
            provedor=config.provedor_nfse,
            status=FiscalDocument.Status.PENDING,
            ref=ref,
            config=config,
            service_order=None,
            destinatario=person,
            manual_reason=manual_reason,
            payload_enviado=payload,
            total_value=total_value,
            series=str(payload.get("serie_dps", "")),
            environment=config.environment,
            created_by=user,
        )

        FiscalEvent.objects.create(
            document=doc,
            event_type=FiscalEvent.EventType.EMIT_REQUEST,
            payload=payload,
            triggered_by=FiscalEvent.TriggeredBy.USER_MANUAL,
        )

        with cls._make_nfse_client(config) as client:
            resp = client.emit_nfse(ref, cls._payload_nfse_para(config, payload))

        FiscalEvent.objects.create(
            document=doc,
            event_type=FiscalEvent.EventType.EMIT_RESPONSE,
            http_status=resp.status_code,
            response=resp.data or {"raw": resp.raw_text},
            duration_ms=resp.duration_ms,
            triggered_by=FiscalEvent.TriggeredBy.USER_MANUAL,
        )

        if config.provedor_nfse == "proprio" and cls._dps_de_outra_nota(resp):
            return cls._rejeitar_dps_de_outra_nota(doc, resp)
        if cls._pendente_do_emissor_proprio(config, resp):
            doc.key = (resp.data or {}).get("chave_nfse", "") or doc.key
        else:
            cls._raise_for_http(resp)

        doc.ultima_resposta = resp.data or {}
        if resp.data:
            focus_status = resp.data.get("status", "")
            new_status = _FOCUS_STATUS_MAP.get(focus_status, "")
            if new_status and new_status != "pending":
                doc.status = new_status
                cls._apply_focus_data(doc, resp.data)
        doc.save(update_fields=["ultima_resposta", "status", "key", "number",
                                 "caminho_xml", "caminho_pdf", "mensagem_sefaz",
                                 "natureza_rejeicao",
                                 "authorized_at", "cancelled_at"])

        if doc.status == FiscalDocument.Status.PENDING:
            from django.db import connection

            from apps.fiscal.tasks import poll_fiscal_document
            schema = getattr(connection.tenant, "schema_name", "public")
            poll_fiscal_document.apply_async(args=[str(doc.pk), schema], countdown=10)

        return doc

    @classmethod
    @transaction.atomic
    def consult(cls, doc: "FiscalDocument") -> "FiscalDocument":
        """Consulta status de documento fiscal na Focus e atualiza o FiscalDocument.

        Mapeamento Focus → local:
        - "autorizado" / "autorizado_fora_horario" → authorized
        - "processando_autorizacao" / "em_homologacao" → pending (sem alteração)
        - "erro_autorizacao" / "denegado" → rejected
        - "cancelado" → cancelled

        Returns:
            FiscalDocument atualizado.
        """
        from apps.fiscal.models import FiscalEvent

        config = doc.config or cls.get_config()
        with cls._make_client_for(config, doc) as client:
            if doc.document_type == "nfce":
                resp = client.consult_nfce(doc.ref)
            elif doc.document_type == "nfe":
                resp = client.consult_nfe(doc.ref)
            else:
                resp = client.consult_nfse(doc.ref)

        FiscalEvent.objects.create(
            document=doc,
            event_type=FiscalEvent.EventType.CONSULT,
            http_status=resp.status_code,
            response=resp.data or {"raw": resp.raw_text},
            duration_ms=resp.duration_ms,
            triggered_by=FiscalEvent.TriggeredBy.CELERY,
        )

        if (
            doc.provedor == "proprio"
            and doc.status == doc.Status.PENDING
            and (
                cls._dps_de_outra_nota(resp)
                or (
                    400 <= resp.status_code < 500
                    and (resp.data or {}).get("status") == "erro_autorizacao"
                )
            )
        ):
            return cls._rejeitar_dps_de_outra_nota(doc, resp)

        if resp.status_code == 404:
            # Documento ainda não chegou à Focus — manter pending
            return doc

        cls._raise_for_http(resp)

        data = resp.data or {}
        focus_status = data.get("status", "")
        new_status = _FOCUS_STATUS_MAP.get(focus_status, "")

        if new_status and new_status != doc.status:
            doc.status = new_status
            cls._apply_focus_data(doc, data)
            doc.ultima_resposta = data
            doc.save(update_fields=["status", "key", "number", "caminho_xml", "caminho_pdf",
                                     "mensagem_sefaz", "natureza_rejeicao",
                                     "authorized_at", "cancelled_at", "ultima_resposta"])

        return doc

    @classmethod
    @transaction.atomic
    def cancel(cls, doc: "FiscalDocument", justificativa: str) -> "FiscalDocument":
        """Cancela documento fiscal autorizado.

        Args:
            doc: FiscalDocument com status=authorized.
            justificativa: mínimo 15 caracteres.

        Raises:
            FiscalInvalidStatus: documento não está em status=authorized.
            FiscalValidationError: justificativa muito curta.
            FocusServerError: erro 5xx na Focus.
        """
        from apps.fiscal.models import FiscalDocument, FiscalEvent

        if doc.status != FiscalDocument.Status.AUTHORIZED:
            raise FiscalInvalidStatus(
                f"Cancelamento inválido: status atual é '{doc.status}', esperado 'authorized'."
            )
        if not justificativa or len(justificativa) < 15:
            raise FiscalValidationError(
                "justificativa deve ter pelo menos 15 caracteres."
            )

        FiscalEvent.objects.create(
            document=doc,
            event_type=FiscalEvent.EventType.CANCEL_REQUEST,
            payload={"justificativa": justificativa},
            triggered_by=FiscalEvent.TriggeredBy.USER,
        )

        config = doc.config or cls.get_config()
        with cls._make_client_for(config, doc) as client:
            if doc.document_type == "nfce":
                resp = client.cancel_nfce(doc.ref, justificativa)
            elif doc.document_type == "nfe":
                resp = client.cancel_nfe(doc.ref, justificativa)
            else:
                resp = client.cancel_nfse(doc.ref, justificativa)

        FiscalEvent.objects.create(
            document=doc,
            event_type=FiscalEvent.EventType.CANCEL_REQUEST,
            http_status=resp.status_code,
            response=resp.data or {"raw": resp.raw_text},
            duration_ms=resp.duration_ms,
            triggered_by=FiscalEvent.TriggeredBy.USER,
        )

        cls._raise_for_http(resp)

        doc.status = FiscalDocument.Status.CANCELLED
        doc.cancelled_at = timezone.now()
        doc.ultima_resposta = resp.data or {}
        doc.save(update_fields=["status", "cancelled_at", "ultima_resposta"])

        return doc

    # ── CCe — Carta de Correção Eletrônica (Sprint S3) ──────────────────────

    @classmethod
    def carta_correcao(cls, doc: "FiscalDocument", texto: str) -> dict:
        """Emite Carta de Correção Eletrônica para NF-e autorizada."""
        from apps.fiscal.models import FiscalDocument, FiscalEvent
        from django.db.models import F

        config = doc.config or cls.get_config()
        client = cls._make_client(config)
        try:
            sequencia = doc.cce_count + 1
            resp = client.cce(doc.ref, sequencia, texto)
            cls._raise_for_http(resp)

            # Atualizar contador
            FiscalDocument.objects.filter(pk=doc.pk).update(cce_count=F("cce_count") + 1)

            # Criar evento de auditoria
            FiscalEvent.objects.create(
                document=doc,
                event_type="CCE",
                triggered_by="USER",
                payload={"sequencia": sequencia, "texto": texto},
                response=resp.data or {},
                http_status=resp.status_code,
                duration_ms=resp.duration_ms,
            )

            return {
                "status": "ok",
                "sequencia": sequencia,
                "data": resp.data,
            }
        finally:
            client.close()

    # ── NF-e de Produto (Ciclo 07A) ──────────────────────────────────────────

    @classmethod
    @transaction.atomic
    def emit_nfe(
        cls,
        service_order: Any,
        tax_config: Any = None,  # NFeTaxConfig | None
        config: "FiscalConfigModel | None" = None,
        forma_pagamento: str = "01",
    ) -> "FiscalDocument":
        """Emite NF-e de produto a partir de uma OS.

        Monta itens a partir das peças da OS (ServiceOrderPart).
        NCM obrigatório em cada PecaCanonica — lança NfeBuilderError se ausente.

        Idempotente: mesmo comportamento de emit_nfse (pending retorna existente;
        authorized lança FiscalDocumentAlreadyAuthorized).
        """
        from apps.fiscal.models import FiscalDocument, FiscalEvent
        from apps.fiscal.services.nfe_builder import NFeBuilder, NFeItem
        from apps.fiscal.services.ref_generator import next_fiscal_ref

        if config is None:
            config = cls.get_config()

        # Idempotência
        existing = (
            FiscalDocument.objects.filter(
                service_order=service_order,
                document_type=FiscalDocument.DocumentType.NFE,
            )
            .select_for_update()
            .order_by("-created_at")
            .first()
        )
        if existing:
            if existing.status == FiscalDocument.Status.AUTHORIZED:
                raise FiscalDocumentAlreadyAuthorized(
                    f"OS #{service_order.number} já possui NF-e autorizada (doc pk={existing.pk})."
                )
            if existing.status == FiscalDocument.Status.PENDING:
                return existing

        person = cls._get_person_for_os(service_order)
        items = cls._items_from_os(service_order)

        if tax_config is None:
            tax_config = NFeBuilder.tax_config_from_fiscal_config(config)

        ref, _seq = next_fiscal_ref(config, "NFE")
        payload = NFeBuilder.build(items, config, person, tax_config, ref,
                                   forma_pagamento=forma_pagamento)

        from decimal import Decimal
        total_value = sum(
            item.quantidade * item.valor_unitario - item.valor_desconto
            for item in items
        )

        doc = FiscalDocument.objects.create(
            document_type=FiscalDocument.DocumentType.NFE,
            status=FiscalDocument.Status.PENDING,
            ref=ref,
            config=config,
            service_order=service_order,
            destinatario=person,
            payload_enviado=payload,
            total_value=total_value,
            environment=config.environment,
        )

        FiscalEvent.objects.create(
            document=doc,
            event_type=FiscalEvent.EventType.EMIT_REQUEST,
            payload=payload,
            triggered_by=FiscalEvent.TriggeredBy.USER,
        )

        with cls._make_client(config) as client:
            resp = client.emit_nfe(ref, payload)

        FiscalEvent.objects.create(
            document=doc,
            event_type=FiscalEvent.EventType.EMIT_RESPONSE,
            http_status=resp.status_code,
            response=resp.data or {"raw": resp.raw_text},
            duration_ms=resp.duration_ms,
            triggered_by=FiscalEvent.TriggeredBy.USER,
        )

        cls._raise_for_http(resp)

        doc.ultima_resposta = resp.data or {}
        if resp.data:
            focus_status = resp.data.get("status", "")
            new_status = _FOCUS_STATUS_MAP.get(focus_status, "")
            if new_status and new_status != "pending":
                doc.status = new_status
                cls._apply_focus_data(doc, resp.data)
        doc.save(update_fields=["ultima_resposta", "status", "key", "number",
                                 "caminho_xml", "caminho_pdf", "mensagem_sefaz",
                                 "natureza_rejeicao",
                                 "authorized_at", "cancelled_at"])

        if doc.status == FiscalDocument.Status.PENDING:
            from django.db import connection

            from apps.fiscal.tasks import poll_fiscal_document
            schema = getattr(connection.tenant, "schema_name", "public")
            poll_fiscal_document.apply_async(args=[str(doc.pk), schema], countdown=10)

        return doc

    @classmethod
    @transaction.atomic
    def emit_manual_nfe(
        cls,
        input_data: dict[str, Any],
        user: Any,
        config: "FiscalConfigModel | None" = None,
    ) -> "FiscalDocument":
        """Emite NF-e de produto manual (ad-hoc, sem OS vinculada).

        Args:
            input_data: validated_data de ManualNfeInputSerializer.
            user: usuário autenticado — salvo em created_by.
            config: emissor; se None, usa get_config().
        """
        from apps.fiscal.models import FiscalDocument, FiscalEvent
        from apps.fiscal.services.nfe_builder import NFeBuilder, NFeItem, NFeTaxConfig
        from apps.fiscal.services.ref_generator import next_fiscal_ref
        from apps.persons.models import Person

        if config is None:
            config = cls.get_config()

        manual_reason = input_data.get("manual_reason", "").strip()
        if not manual_reason:
            raise FiscalValidationError("manual_reason é obrigatório para emissão manual.")

        person = Person.objects.prefetch_related("documents", "addresses").get(
            pk=input_data["destinatario_id"]
        )

        # Monta NFeTaxConfig: respeita override do usuário, senão usa config defaults
        from decimal import Decimal
        tax_config = NFeTaxConfig(
            cst_icms=input_data.get("cst_icms") or config.cst_icms_saida,
            icms_aliquota=Decimal(str(input_data["icms_aliquota"])) if input_data.get("icms_aliquota") else config.icms_aliquota_intraestadual,
            icms_modalidade_base_calculo=config.icms_modalidade_base_calculo,
            cst_pis=config.cst_pis_saida,
            pis_aliquota=config.aliquota_pis,
            cst_cofins=config.cst_cofins_saida,
            cofins_aliquota=config.aliquota_cofins,
        )

        items = [
            NFeItem(
                codigo_produto=it.get("codigo_produto", ""),
                descricao=it["descricao"],
                ncm=it["ncm"],
                unidade=it.get("unidade", "UN"),
                quantidade=Decimal(str(it["quantidade"])),
                valor_unitario=Decimal(str(it["valor_unitario"])),
                valor_desconto=Decimal(str(it.get("valor_desconto", 0))),
            )
            for it in input_data.get("itens", [])
        ]

        ref, _seq = next_fiscal_ref(config, "NFE")
        payload = NFeBuilder.build(
            items, config, person, tax_config, ref,
            forma_pagamento=input_data.get("forma_pagamento", "01"),
            observacoes=input_data.get("observacoes", ""),
        )

        total_value = sum(
            item.quantidade * item.valor_unitario - item.valor_desconto
            for item in items
        )

        doc = FiscalDocument.objects.create(
            document_type=FiscalDocument.DocumentType.NFE,
            status=FiscalDocument.Status.PENDING,
            ref=ref,
            config=config,
            service_order=None,
            destinatario=person,
            manual_reason=manual_reason,
            payload_enviado=payload,
            total_value=total_value,
            environment=config.environment,
            created_by=user,
        )

        FiscalEvent.objects.create(
            document=doc,
            event_type=FiscalEvent.EventType.EMIT_REQUEST,
            payload=payload,
            triggered_by=FiscalEvent.TriggeredBy.USER_MANUAL,
        )

        with cls._make_client(config) as client:
            resp = client.emit_nfe(ref, payload)

        FiscalEvent.objects.create(
            document=doc,
            event_type=FiscalEvent.EventType.EMIT_RESPONSE,
            http_status=resp.status_code,
            response=resp.data or {"raw": resp.raw_text},
            duration_ms=resp.duration_ms,
            triggered_by=FiscalEvent.TriggeredBy.USER_MANUAL,
        )

        cls._raise_for_http(resp)

        doc.ultima_resposta = resp.data or {}
        if resp.data:
            focus_status = resp.data.get("status", "")
            new_status = _FOCUS_STATUS_MAP.get(focus_status, "")
            if new_status and new_status != "pending":
                doc.status = new_status
                cls._apply_focus_data(doc, resp.data)
        doc.save(update_fields=["ultima_resposta", "status", "key", "number",
                                 "caminho_xml", "caminho_pdf", "mensagem_sefaz",
                                 "natureza_rejeicao",
                                 "authorized_at", "cancelled_at"])

        if doc.status == FiscalDocument.Status.PENDING:
            from django.db import connection

            from apps.fiscal.tasks import poll_fiscal_document
            schema = getattr(connection.tenant, "schema_name", "public")
            poll_fiscal_document.apply_async(args=[str(doc.pk), schema], countdown=10)

        return doc

    # ── NFC-e Cupom Fiscal (Modelo 65) ──────────────────────────────────────

    @classmethod
    @transaction.atomic
    def emit_nfce(
        cls,
        items_data: list[dict],
        config: "FiscalConfigModel | None" = None,
        forma_pagamento: str = "01",
        cpf_destinatario: str = "",
        nome_destinatario: str = "",
        observacoes: str = "",
        triggered_by: str = "USER",
    ) -> "FiscalDocument":
        """Emite NFC-e (cupom fiscal eletrônico).

        NFC-e é processada de forma síncrona pela SEFAZ — Focus retorna 201
        com dados de autorização imediatos (sem polling).

        Args:
            items_data: lista de dicts com campos do item (descricao, ncm, quantidade, etc.).
            config: emissor fiscal; se None, usa get_config().
            forma_pagamento: código Focus (01=dinheiro, 03=crédito, 04=débito, 05=pix).
            cpf_destinatario: CPF do consumidor (opcional para vendas < R$200).
            nome_destinatario: nome do consumidor (opcional).
            observacoes: texto livre.
            triggered_by: origem da emissão ("USER", "USER_MANUAL").

        Returns:
            FiscalDocument criado.

        Raises:
            NfceBuilderError: dados insuficientes para construir payload.
            FocusValidationError: payload inválido rejeitado pela Focus.
            FocusAuthError: token Focus inválido.
            FocusServerError: erro 5xx na Focus.
        """
        from decimal import Decimal

        from apps.fiscal.models import FiscalDocument, FiscalEvent
        from apps.fiscal.services.nfce_builder import NfceBuilder, NfceItem, NfceTaxConfig
        from apps.fiscal.services.ref_generator import next_fiscal_ref

        if config is None:
            config = cls.get_config()

        ref, _seq = next_fiscal_ref(config, "NFCE")

        # Montar NfceTaxConfig a partir do FiscalConfigModel
        tax_config = NfceBuilder.tax_config_from_fiscal_config(config)

        # Construir itens tipados
        items = [
            NfceItem(
                codigo_produto=it.get("codigo_produto", ""),
                descricao=it["descricao"],
                ncm=it["ncm"],
                unidade=it.get("unidade", "UN"),
                quantidade=Decimal(str(it["quantidade"])),
                valor_unitario=Decimal(str(it["valor_unitario"])),
                valor_desconto=Decimal(str(it.get("valor_desconto", 0))),
            )
            for it in items_data
        ]

        payload = NfceBuilder.build(
            items=items,
            config=config,
            tax_config=tax_config,
            ref=ref,
            forma_pagamento=forma_pagamento,
            cpf_destinatario=cpf_destinatario,
            nome_destinatario=nome_destinatario,
            observacoes=observacoes,
        )

        # Calcular total
        total_value = sum(
            Decimal(str(it["valor_unitario"])) * Decimal(str(it["quantidade"]))
            - Decimal(str(it.get("valor_desconto", 0)))
            for it in items_data
        )

        doc = FiscalDocument.objects.create(
            document_type=FiscalDocument.DocumentType.NFCE,
            status=FiscalDocument.Status.PENDING,
            ref=ref,
            config=config,
            service_order=None,
            payload_enviado=payload,
            total_value=total_value,
            environment=config.environment,
            manual_reason="NFC-e emissão direta",
        )

        FiscalEvent.objects.create(
            document=doc,
            event_type=FiscalEvent.EventType.EMIT_REQUEST,
            payload=payload,
            triggered_by=triggered_by,
        )

        with cls._make_client(config) as client:
            resp = client.emit_nfce(ref, payload)

        FiscalEvent.objects.create(
            document=doc,
            event_type=FiscalEvent.EventType.EMIT_RESPONSE,
            http_status=resp.status_code,
            response=resp.data or {"raw": resp.raw_text},
            duration_ms=resp.duration_ms,
            triggered_by=triggered_by,
        )

        cls._raise_for_http(resp)

        doc.ultima_resposta = resp.data or {}
        if resp.data:
            focus_status = resp.data.get("status", "")
            new_status = _FOCUS_STATUS_MAP.get(focus_status, "")
            if new_status and new_status != "pending":
                doc.status = new_status
                cls._apply_focus_data(doc, resp.data)
        doc.save(update_fields=["ultima_resposta", "status", "key", "number",
                                 "caminho_xml", "caminho_pdf", "mensagem_sefaz",
                                 "natureza_rejeicao",
                                 "authorized_at", "cancelled_at"])

        # NFC-e é síncrona — se 201, já está autorizada. Consultar para confirmar.
        if doc.status == FiscalDocument.Status.PENDING and resp.status_code == 201:
            cls.consult(doc)

        return doc

    @classmethod
    @transaction.atomic
    def emit_manual_nfce(
        cls,
        input_data: dict,
        user: Any,
        config: "FiscalConfigModel | None" = None,
    ) -> "FiscalDocument":
        """Emite NFC-e manual (ad-hoc, venda avulsa ao consumidor).

        Args:
            input_data: dict com campos: itens (obrigatório), forma_pagamento, cpf_destinatario,
                        nome_destinatario, observacoes.
            user: usuário autenticado — salvo em created_by.
            config: emissor; se None, usa get_config().

        Returns:
            FiscalDocument criado.

        Raises:
            NfceBuilderError: dados insuficientes para construir payload.
            FiscalValidationError: itens vazio.
        """
        doc = cls.emit_nfce(
            items_data=input_data["itens"],
            config=config,
            forma_pagamento=input_data.get("forma_pagamento", "01"),
            cpf_destinatario=input_data.get("cpf_destinatario", ""),
            nome_destinatario=input_data.get("nome_destinatario", ""),
            observacoes=input_data.get("observacoes", ""),
            triggered_by="USER_MANUAL",
        )
        if user:
            doc.created_by = user
            doc.save(update_fields=["created_by"])
        return doc

    # ── Helpers ──────────────────────────────────────────────────────────────

    @staticmethod
    def _get_person_for_os(service_order: Any) -> Any:
        """Resolve Person a partir da OS.

        Usa destinatario FK se já preenchida; caso contrário tenta via customer_uuid.

        Raises:
            NfseBuilderError: não foi possível resolver Person.
        """
        from apps.persons.models import Person

        # FK direta (06C+)
        if hasattr(service_order, "destinatario_id") and service_order.destinatario_id:
            return (
                Person.objects.prefetch_related("documents", "addresses")
                .get(pk=service_order.destinatario_id)
            )

        # Fluxo novo de OS: ServiceOrder.customer já é Person.
        if getattr(service_order, "customer_id", None):
            return (
                Person.objects.prefetch_related("documents", "addresses")
                .get(pk=service_order.customer_id)
            )

        # Fallback: customer_uuid → UnifiedCustomer → Person via CPF hash
        if service_order.customer_uuid:
            try:
                from apps.customers.models import UnifiedCustomer
                from apps.persons.models import PersonDocument
                from apps.persons.utils import sha256_lookup_candidates

                uc = UnifiedCustomer.objects.get(id=service_order.customer_uuid)
                if uc.cpf:
                    doc_qs = (
                        PersonDocument.objects.filter(
                            value_hash__in=sha256_lookup_candidates(str(uc.cpf)),
                            is_primary=True,
                        )
                        .select_related("person")
                    )
                    if doc_qs.exists():
                        person_pk = doc_qs.first().person_id
                        return (
                            Person.objects.prefetch_related("documents", "addresses")
                            .get(pk=person_pk)
                        )
            except Exception as exc:
                logger.warning("_get_person_for_os: falha ao resolver via customer_uuid: %s", exc)

        raise NfseBuilderError(
            f"OS #{service_order.number} não tem destinatario vinculado. "
            f"Vincule um Person ao cliente desta OS ou emita a NF-e pela página manual."
        )

    @staticmethod
    def _apply_focus_data(doc: "FiscalDocument", data: dict[str, Any]) -> None:
        """Aplica campos da resposta Focus ao FiscalDocument (sem salvar).

        Campos Focus variam entre NF-e e NFS-e:
          NF-e:  chave_nfe, caminho_danfe, caminho_xml_nota_fiscal, mensagem_sefaz
          NFS-e: numero_nfse, url_danfse / url, caminho_xml_nota_fiscal, erros[]
        """
        # Chave: NF-e usa chave_nfe (pode ter prefixo "NFe"), NFS-e usa numero_nfse
        chave_raw = data.get("chave_nfe", "") or ""
        if chave_raw.startswith("NFe"):
            chave_raw = chave_raw[3:]
        # Chave de 50 dígitos só do emissor próprio; Focus mantém o formato anterior.
        chave_nfse = data.get("chave_nfse", "") if doc.provedor == "proprio" else ""
        doc.key = chave_nfse or chave_raw[:44] or data.get("numero_nfse", "") or ""

        doc.number = data.get("numero_nfse", "") or data.get("numero", "") or ""

        # XML: mesmo campo para ambos
        doc.caminho_xml = data.get("caminho_xml_nota_fiscal", "") or ""

        # PDF: NF-e usa caminho_danfe, NFS-e usa url_danfse ou url
        doc.caminho_pdf = (
            data.get("caminho_danfe", "")
            or data.get("url_danfse", "")
            or data.get("url", "")
            or data.get("caminho_pdf", "")
            or ""
        )

        # Mensagem SEFAZ: NF-e usa mensagem_sefaz, NFS-e usa erros[].mensagem
        doc.mensagem_sefaz = data.get("mensagem_sefaz", "") or ""
        if not doc.mensagem_sefaz:
            erros = data.get("erros", [])
            if erros and isinstance(erros, list):
                doc.mensagem_sefaz = erros[0].get("mensagem", "") if isinstance(erros[0], dict) else str(erros[0])

        # Natureza rejeição: código do erro
        erros = data.get("erros", [])
        if erros and isinstance(erros, list) and isinstance(erros[0], dict):
            doc.natureza_rejeicao = erros[0].get("codigo", "")
        elif not doc.natureza_rejeicao:
            doc.natureza_rejeicao = ""

        if doc.status == "authorized" and not doc.authorized_at:
            doc.authorized_at = timezone.now()
        if doc.status == "cancelled" and not doc.cancelled_at:
            doc.cancelled_at = timezone.now()

    @staticmethod
    def _items_from_os(service_order: Any) -> list:
        """Monta lista de NFeItem a partir das peças da OS.

        Tenta puxar NCM de PecaCanonica; se ausente, ncm="".
        A validação de NCM vazio é responsabilidade do NFeBuilder.

        Raises:
            NfeBuilderError: OS sem peças cadastradas.
        """
        from apps.fiscal.services.nfe_builder import NFeItem
        from decimal import Decimal

        # ServiceOrderPart está em service_orders — import lazy
        try:
            from apps.service_orders.models import ServiceOrderPart
        except ImportError:
            raise NfeBuilderError("Modelo ServiceOrderPart não encontrado.")

        parts = ServiceOrderPart.objects.filter(
            service_order=service_order, is_active=True
        ).select_related("product")

        if not parts.exists():
            raise NfeBuilderError(
                f"OS #{service_order.number} não tem peças cadastradas para emitir NF-e."
            )

        items = []
        for part in parts:
            # NCM fiscal: somente catálogo ou campo fiscal da peça.
            # Nunca usar part_number como fallback: código comercial não é NCM.
            ncm = ""
            if part.product_id:
                ncm = getattr(part.product, "ncm", "") or ""
            if not ncm:
                ncm = getattr(part, "ncm", "") or ""

            # Unidade vem do Product vinculado, se houver
            unidade = "UN"
            if part.product_id:
                unidade = getattr(part.product, "unit", "UN") or "UN"

            items.append(
                NFeItem(
                    codigo_produto=part.part_number or str(part.pk)[:8],
                    descricao=part.description or "Peça automotiva",
                    ncm=ncm,
                    unidade=unidade,
                    quantidade=Decimal(str(part.quantity or 1)),
                    valor_unitario=Decimal(str(part.unit_price or 0)),
                    valor_desconto=Decimal(str(part.discount or 0)),
                )
            )

        return items

    @staticmethod
    def _raise_for_http(resp: FocusResponse) -> None:
        """Traduz http_status_code em exceção de domínio.

        Chamado após cada resposta HTTP da Focus.
        2xx: retorna normalmente (sem exceção).
        4xx/5xx: levanta a exceção adequada com o payload de erro.

        Args:
            resp: FocusResponse retornado pelo FocusNFeClient.

        Raises:
            FocusAuthError: 401 ou 403 — token inválido/sem permissão.
            FocusNotFoundError: 404 — ref não encontrada na Focus.
            FocusConflict: 409 — conflito de ref.
            FocusRateLimitError: 429 — rate limit excedido.
            FocusValidationError: 400/415/422 — payload inválido (não fazer retry).
            FocusServerError: 5xx — erro interno Focus/SEFAZ (fazer retry).
        """
        sc = resp.status_code
        if 200 <= sc < 300:
            return

        error_payload: Any = resp.data or {"raw": resp.raw_text}

        if sc in (401, 403):
            raise FocusAuthError(error_payload)
        if sc == 404:
            raise FocusNotFoundError(error_payload)
        if sc == 409:
            raise FocusConflict(error_payload)
        if sc == 429:
            raise FocusRateLimitError(error_payload)
        if 400 <= sc < 500:
            raise FocusValidationError(error_payload)
        if sc >= 500:
            raise FocusServerError(error_payload)

        # Status desconhecido — tratar como erro de servidor
        logger.warning("FiscalService: status_code inesperado %d", sc)
        raise FocusServerError(error_payload)
