"""
Paddock Solutions — Fiscal — FiscalService
Ciclo 06B: skeleton funcional (_raise_for_http, get_config)
Ciclo 06C: emit_nfse, emit_manual_nfse, cancel, consult — implementação completa
Ciclo 07A: emit_nfe, emit_manual_nfe — NF-e de produto (Regime Normal)

Responsabilidades:
- Orquestrar o emissor próprio de NFS-e (NfseNacionalEmissor)
- Persistir FiscalEvent (auditoria imutável)
- Traduzir http_status → exceção de domínio via _raise_for_http()
- Atualizar FiscalDocument conforme a resposta do emissor

NF-e e NFC-e ainda não têm emissão própria: respondem com FiscalValidationError.
"""

import logging
from typing import TYPE_CHECKING, Any

from django.db import transaction
from django.utils import timezone

from apps.fiscal.exceptions import (
    FiscalDocumentAlreadyAuthorized,
    FiscalInvalidStatus,
    FiscalValidationError,
    EmissorAuthError,
    EmissorConflict,
    EmissorNotFoundError,
    EmissorRateLimitError,
    EmissorServerError,
    EmissorValidationError,
    NfceBuilderError,
    NfeBuilderError,
    NfseBuilderError,
)
from apps.fiscal.proprio.danfse import regravar_danfse
from apps.fiscal.proprio.nfse_nacional import NfseNacionalEmissor, RespostaEmissor

if TYPE_CHECKING:
    from apps.fiscal.models import FiscalConfigModel, FiscalDocument

logger = logging.getLogger(__name__)

# Mapeamento status da resposta do emissor → status local
_STATUS_MAP: dict[str, str] = {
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
    def _make_nfse_client(cls, config: "FiscalConfigModel") -> NfseNacionalEmissor:
        """Emissor próprio de NFS-e do CNPJ do emissor fiscal.

        Raises:
            CertificadoInvalido: Sem certificado válido do CNPJ do emissor.
        """
        return NfseNacionalEmissor(config)

    @staticmethod
    def _nao_disponivel(tipo: str) -> FiscalValidationError:
        """Erro padrão dos documentos sem emissão própria (NF-e e NFC-e)."""
        if tipo == "nfce":
            return FiscalValidationError("Emissão de NFC-e própria ainda não disponível.")
        return FiscalValidationError("Emissão de NF-e própria ainda não disponível.")

    @staticmethod
    def _dps_de_outra_nota(resp: RespostaEmissor) -> bool:
        """True se o emissor próprio devolveu 409 DPS_DE_OUTRA_NOTA."""
        if resp.status_code != 409:
            return False
        erros = (resp.data or {}).get("erros") or [{}]
        return isinstance(erros[0], dict) and erros[0].get("codigo") == "DPS_DE_OUTRA_NOTA"

    @staticmethod
    def _primeiro_erro(resp: RespostaEmissor) -> dict[str, Any]:
        """Primeiro item de ``erros`` da resposta (``{}`` se não houver)."""
        erros = (resp.data or {}).get("erros") or [{}]
        return erros[0] if isinstance(erros[0], dict) else {}

    @classmethod
    def _rejeitar_dps_de_outra_nota(
        cls, doc: "FiscalDocument", resp: RespostaEmissor
    ) -> "FiscalDocument":
        """Grava o documento como REJECTED (sem exceção) para queimar o número da DPS.

        Levantar dentro do ``@transaction.atomic`` desfaria o documento e o incremento da
        sequência, e toda nova tentativa reusaria o mesmo número e daria 409 de novo.
        """
        erro = cls._primeiro_erro(resp)
        doc.status = doc.Status.REJECTED
        doc.mensagem_sefaz = str(erro.get("mensagem", ""))
        doc.natureza_rejeicao = str(erro.get("codigo", ""))
        doc.ultima_resposta = resp.data or {}
        doc.save(update_fields=["status", "mensagem_sefaz", "natureza_rejeicao",
                                "ultima_resposta"])
        return doc

    @staticmethod
    def _pendente_do_emissor_proprio(resp: RespostaEmissor) -> bool:
        """True se o emissor próprio não soube dizer se a DPS virou nota (503).

        Nesse caso o documento fica PENDING e o polling resolve; não se levanta exceção
        para não desfazer o FiscalDocument nem o incremento da sequência (o número da DPS
        não pode ser reaproveitado, pois a Sefin pode já tê-la aceito).
        """
        return resp.status_code == 503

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
            EmissorValidationError: DPS inválida rejeitada.
            EmissorServerError: erro 5xx do emissor.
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

        # Payload ANTES de travar a sequência: a consulta de retenção pode ir à rede.
        service_order.destinatario = person  # injetar para o builder
        payload = ManausNfseBuilder.build(
            service_order, config, "", parts_as_service=parts_as_service,
        )

        # Gerar ref de idempotência (trava a linha do emissor até o fim da transação)
        ref, seq = next_fiscal_ref(config, "NFSE")
        payload["numero_dps"] = str(seq)
        if extra_payload:
            payload.update(extra_payload)
        if parts_as_service:
            total_value = (service_order.services_total or 0) + (service_order.parts_total or 0)
        else:
            total_value = service_order.services_total or 0

        # Criar FiscalDocument ANTES da chamada HTTP (para garantir audit trail)
        doc = FiscalDocument.objects.create(
            document_type=FiscalDocument.DocumentType.NFSE,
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

        # Chamar o emissor
        with cls._make_nfse_client(config) as client:
            resp = client.emit_nfse(ref, payload)

        FiscalEvent.objects.create(
            document=doc,
            event_type=FiscalEvent.EventType.EMIT_RESPONSE,
            http_status=resp.status_code,
            response=resp.data or {"raw": resp.raw_text},
            duration_ms=resp.duration_ms,
            triggered_by=triggered_by,
        )

        if cls._dps_de_outra_nota(resp):
            return cls._rejeitar_dps_de_outra_nota(doc, resp)
        if cls._pendente_do_emissor_proprio(resp):
            doc.key = (resp.data or {}).get("chave_nfse", "") or doc.key
            doc.mensagem_sefaz = str(cls._primeiro_erro(resp).get("mensagem", ""))
        else:
            cls._raise_for_http(resp)

        # Atualizar snapshot de resposta
        doc.ultima_resposta = resp.data or {}
        if resp.data:
            status_emissor = resp.data.get("status", "")
            new_status = _STATUS_MAP.get(status_emissor, "")
            if new_status and new_status != "pending":
                doc.status = new_status
                cls._aplicar_resposta(doc, resp.data)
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
        extra_payload: dict[str, Any] | None = None,
    ) -> "FiscalDocument":
        """Emite NFS-e manual (ad-hoc, sem OS vinculada).

        Se já existe NFS-e PENDING do mesmo emissor, destinatário e valor, consulta essa e
        a devolve em vez de tirar outro número de DPS (a primeira pode existir na Receita).

        Args:
            input_data: validated_data de ManualNfseInputSerializer.
            user: usuário autenticado (GlobalUser) — salvo em created_by.
            config: emissor; se None, usa get_config().
            extra_payload: campos extras da DPS (ex.: substituição).

        Returns:
            FiscalDocument criado (ou o pendente consultado).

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

        from decimal import Decimal

        itens = input_data.get("itens", [])
        total_value = sum(
            Decimal(str(i.get("valor_unitario", 0))) * Decimal(str(i.get("quantidade", 1)))
            - Decimal(str(i.get("valor_desconto", 0)))
            for i in itens
        )

        # Substituição (extra_payload) é outra nota: nunca devolve um pendente no lugar dela.
        # Só o mesmo ambiente: um pendente de homologação não resolve depois da troca.
        pendente = (
            None
            if extra_payload
            else FiscalDocument.objects.filter(
                document_type=FiscalDocument.DocumentType.NFSE,
                status=FiscalDocument.Status.PENDING,
                config=config,
                environment=config.environment,
                destinatario=person,
                total_value=total_value,
            )
            .order_by("-created_at")
            .first()
        )
        if pendente is not None:
            logger.info("emit_manual_nfse: consultando o pendente pk=%s", pendente.pk)
            return cls.consult(pendente)

        # Payload ANTES de travar a sequência: a consulta de retenção pode ir à rede.
        payload = ManualNfseBuilder.build(input_data, person, config, "")
        ref, seq = next_fiscal_ref(config, "NFSE")
        payload["numero_dps"] = str(seq)
        if extra_payload:
            payload.update(extra_payload)

        doc = FiscalDocument.objects.create(
            document_type=FiscalDocument.DocumentType.NFSE,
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
            resp = client.emit_nfse(ref, payload)

        FiscalEvent.objects.create(
            document=doc,
            event_type=FiscalEvent.EventType.EMIT_RESPONSE,
            http_status=resp.status_code,
            response=resp.data or {"raw": resp.raw_text},
            duration_ms=resp.duration_ms,
            triggered_by=FiscalEvent.TriggeredBy.USER_MANUAL,
        )

        if cls._dps_de_outra_nota(resp):
            return cls._rejeitar_dps_de_outra_nota(doc, resp)
        if cls._pendente_do_emissor_proprio(resp):
            doc.key = (resp.data or {}).get("chave_nfse", "") or doc.key
            doc.mensagem_sefaz = str(cls._primeiro_erro(resp).get("mensagem", ""))
        else:
            cls._raise_for_http(resp)

        doc.ultima_resposta = resp.data or {}
        if resp.data:
            status_emissor = resp.data.get("status", "")
            new_status = _STATUS_MAP.get(status_emissor, "")
            if new_status and new_status != "pending":
                doc.status = new_status
                cls._aplicar_resposta(doc, resp.data)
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
        """Consulta o status da NFS-e no emissor próprio e atualiza o FiscalDocument.

        Mapeamento da resposta → local:
        - "autorizado" / "autorizado_fora_horario" → authorized
        - "processando_autorizacao" / "em_homologacao" → pending (sem alteração)
        - "erro_autorizacao" / "denegado" → rejected
        - "cancelado" → cancelled

        Returns:
            FiscalDocument atualizado.
        """
        from apps.fiscal.models import FiscalEvent

        if doc.document_type != "nfse":
            raise cls._nao_disponivel(doc.document_type)
        config = doc.config or cls.get_config()
        with cls._make_nfse_client(config) as client:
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
            doc.status == doc.Status.PENDING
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
            # Documento ainda não chegou ao emissor — manter pending
            return doc

        cls._raise_for_http(resp)

        data = resp.data or {}
        status_emissor = data.get("status", "")
        new_status = _STATUS_MAP.get(status_emissor, "")

        if new_status and new_status != doc.status:
            doc.status = new_status
            cls._aplicar_resposta(doc, data)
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
            EmissorServerError: erro 5xx do emissor.
        """
        from apps.fiscal.models import FiscalDocument, FiscalEvent

        if doc.document_type != "nfse":
            raise cls._nao_disponivel(doc.document_type)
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
        with cls._make_nfse_client(config) as client:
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
        regravar_danfse(doc, "cancelada")
        doc.save(update_fields=["status", "cancelled_at", "ultima_resposta", "caminho_pdf"])

        return doc

    # ── CCe — Carta de Correção Eletrônica (Sprint S3) ──────────────────────

    @classmethod
    def carta_correcao(cls, doc: "FiscalDocument", texto: str) -> dict:
        """Carta de Correção Eletrônica: depende da NF-e própria, ainda não disponível."""
        raise cls._nao_disponivel("nfe")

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

        Ainda sem emissão própria: sempre levanta FiscalValidationError.
        """
        raise cls._nao_disponivel("nfe")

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
        raise cls._nao_disponivel("nfe")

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

        Ainda sem emissão própria: sempre levanta FiscalValidationError.

        Args:
            items_data: lista de dicts com campos do item (descricao, ncm, quantidade, etc.).
            config: emissor fiscal; se None, usa get_config().
            forma_pagamento: código de pagamento (01=dinheiro, 03=crédito, 04=débito, 05=pix).
            cpf_destinatario: CPF do consumidor (opcional para vendas < R$200).
            nome_destinatario: nome do consumidor (opcional).
            observacoes: texto livre.
            triggered_by: origem da emissão ("USER", "USER_MANUAL").

        Returns:
            FiscalDocument criado.

        Raises:
            FiscalValidationError: emissão própria de NFC-e ainda não disponível.
        """
        raise cls._nao_disponivel("nfce")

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
    def _aplicar_resposta(doc: "FiscalDocument", data: dict[str, Any]) -> None:
        """Aplica campos da resposta do emissor ao FiscalDocument (sem salvar).

        Campos lidos: chave_nfse, numero_nfse, caminho_xml_nota_fiscal, url_danfse / url,
        mensagem_sefaz e erros[].
        """
        # Chave de 50 dígitos da NFS-e nacional; sem ela, cai no número da nota.
        doc.key = data.get("chave_nfse", "") or data.get("numero_nfse", "") or ""

        doc.number = data.get("numero_nfse", "") or data.get("numero", "") or ""

        doc.caminho_xml = data.get("caminho_xml_nota_fiscal", "") or ""

        doc.caminho_pdf = (
            data.get("url_danfse", "")
            or data.get("url", "")
            or data.get("caminho_pdf", "")
            or ""
        )

        # Mensagem: mensagem_sefaz ou erros[].mensagem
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
    def _raise_for_http(resp: RespostaEmissor) -> None:
        """Traduz http_status_code em exceção de domínio.

        Chamado após cada resposta do emissor.
        2xx: retorna normalmente (sem exceção).
        4xx/5xx: levanta a exceção adequada com o payload de erro.

        Args:
            resp: RespostaEmissor retornado pelo emissor.

        Raises:
            EmissorAuthError: 401 ou 403 — token inválido/sem permissão.
            EmissorNotFoundError: 404 — ref não encontrada.
            EmissorConflict: 409 — conflito de ref.
            EmissorRateLimitError: 429 — rate limit excedido.
            EmissorValidationError: 400/415/422 — payload inválido (não fazer retry).
            EmissorServerError: 5xx — erro interno do emissor/Sefin (fazer retry).
        """
        sc = resp.status_code
        if 200 <= sc < 300:
            return

        error_payload: Any = resp.data or {"raw": resp.raw_text}

        if sc in (401, 403):
            raise EmissorAuthError(error_payload)
        if sc == 404:
            raise EmissorNotFoundError(error_payload)
        if sc == 409:
            raise EmissorConflict(error_payload)
        if sc == 429:
            raise EmissorRateLimitError(error_payload)
        if 400 <= sc < 500:
            raise EmissorValidationError(error_payload)
        if sc >= 500:
            raise EmissorServerError(error_payload)

        # Status desconhecido — tratar como erro de servidor
        logger.warning("FiscalService: status_code inesperado %d", sc)
        raise EmissorServerError(error_payload)
