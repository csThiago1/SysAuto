"""
Paddock Solutions — Fiscal — FiscalService
Ciclo 06B: skeleton funcional (_raise_for_http, get_config)
Ciclo 06C: emit_nfse, emit_manual_nfse, cancel, consult — implementação completa
Ciclo 07A: emit_nfe, emit_manual_nfe — NF-e de produto (Regime Normal)

Responsabilidades:
- Orquestrar os emissores próprios: NFS-e (NfseNacionalEmissor) e NF-e/NFC-e
  (NfeSefazEmissor, SEFAZ-AM)
- Persistir FiscalEvent (auditoria imutável)
- Traduzir http_status → exceção de domínio via _raise_for_http()
- Atualizar FiscalDocument conforme a resposta do emissor
"""

import logging
from datetime import timedelta
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import transaction
from django.db.models import Q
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
from apps.fiscal.proprio.danfe import gerar_danfe_pdf, regravar_danfe
from apps.fiscal.proprio.danfse import regravar_danfse
from apps.fiscal.proprio.nfe_sefaz import PRAZO_CANCELAMENTO, NfeSefazEmissor
from apps.fiscal.proprio.nfe_xml import (
    C_UF_AM,
    DadosEmissao,
    NfeXmlInvalido,
    gerar_chave,
    montar_nfe,
    novo_cnf,
)
from apps.fiscal.proprio.nfse_nacional import NfseNacionalEmissor, RespostaEmissor, _mascarar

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

# Rejeições em que o número já está usado na SEFAZ: a reemissão tira número novo
_NUMERO_QUEIMADO = frozenset({"CHAVE_DIFERENTE", "205", "206"})
# cStat 217 logo após o envio pode ser só atraso da SEFAZ: só rejeita depois disso
_ESPERA_217 = timedelta(minutes=5)

# Campos que _aplicar_resposta pode mudar (update_fields dos saves após a resposta)
_CAMPOS_RESPOSTA: tuple[str, ...] = (
    "key", "number", "series", "protocolo", "caminho_xml", "caminho_pdf", "mensagem_sefaz",
    "natureza_rejeicao", "authorized_at", "cancelled_at",
)


class FiscalService:
    """Serviço de emissão e gerenciamento de documentos fiscais.

    Emissão (NFS-e, NF-e, NFC-e) sem transação em volta do envio: o documento e o número
    (DPS ou chave) são gravados e confirmados antes, e o envio roda sem transação aberta.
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
    def _travar_os(service_order: Any) -> None:
        """Trava a linha da OS até o fim da transação (``select_for_update``).

        Sem isso, duas primeiras emissões simultâneas da mesma OS passam pela checagem de
        documento existente (ainda não há linha para travar) e tiram dois números.
        """
        list(
            type(service_order)._default_manager.select_for_update()
            .filter(pk=service_order.pk)
            .values_list("pk", flat=True)
        )

    @classmethod
    def _make_nfe_client(cls, config: "FiscalConfigModel", modelo: str) -> NfeSefazEmissor:
        """Emissor próprio de NF-e (``"55"``) ou NFC-e (``"65"``) do CNPJ do emissor.

        Raises:
            CertificadoInvalido: Sem certificado válido do CNPJ do emissor.
        """
        return NfeSefazEmissor(config, modelo)

    @staticmethod
    def _exigir_producao_liberada(config: "FiscalConfigModel") -> None:
        """Recusa NF-e/NFC-e própria em produção enquanto ``FISCAL_NFE_PRODUCAO_LIBERADA`` é falso.

        Raises:
            FiscalValidationError: produção ainda não liberada (nada foi numerado nem enviado).
        """
        if config.environment == "producao" and not getattr(
            settings, "FISCAL_NFE_PRODUCAO_LIBERADA", False
        ):
            raise FiscalValidationError("NF-e/NFC-e própria ainda não liberada em produção.")

    @classmethod
    def _cliente_do_documento(cls, doc: "FiscalDocument") -> NfeSefazEmissor:
        """Emissor da NF-e/NFC-e já emitida, no ambiente em que ela foi emitida.

        Raises:
            FiscalValidationError: o emissor mudou de ambiente desde a emissão.
        """
        config = doc.config or cls.get_config()
        cls._exigir_producao_liberada(config)
        if doc.environment != config.environment:
            raise FiscalValidationError(
                "O emissor mudou de ambiente desde a emissão desta nota."
            )
        return cls._make_nfe_client(config, "65" if doc.document_type == "nfce" else "55")

    @classmethod
    def _raise_evento(cls, resp: RespostaEmissor) -> None:
        """Evento/inutilização recusado (400 local ou 422 da SEFAZ) vira mensagem ao usuário.

        Raises:
            FiscalValidationError: recusa, com a mensagem (já mascarada) do emissor.
            EmissorServerError: sem resposta da SEFAZ (503).
        """
        if resp.status_code in (400, 422):
            mensagem = cls._primeiro_erro(resp).get("mensagem") or "A SEFAZ recusou o pedido."
            raise FiscalValidationError(str(mensagem))
        cls._raise_for_http(resp)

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

    @classmethod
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

        Sem transação própria: a decisão final (com a OS travada) é refeita em
        ``_emitir_nfse_proprio``, junto da numeração. Rejeição definitiva deixa o documento
        ``rejected`` e o número da DPS pulado; a reemissão cria outro documento.

        Args:
            service_order: OS com customer_type='private' e destinatario FK preenchida.
            config: emissor fiscal; se None, usa get_config().
            triggered_by: "USER" | "USER_MANUAL" | "CELERY" | "WEBHOOK".

        Returns:
            FiscalDocument criado ou existente (se idempotente).

        Raises:
            FiscalDocumentAlreadyAuthorized: OS já tem NFS-e autorizada.
            NfseBuilderError: dados insuficientes para construir o payload.
            EmissorValidationError: DPS inválida (nada gravado) ou rejeitada (``rejected``).
        """
        from apps.fiscal.models import FiscalDocument
        from apps.fiscal.services.manaus_nfse import ManausNfseBuilder

        if config is None:
            config = cls.get_config()

        # prévia sem trava: não monta nota para OS já resolvida
        existing = cls._nota_da_os(service_order, FiscalDocument.DocumentType.NFSE)
        if existing is not None and existing.status == FiscalDocument.Status.PENDING:
            logger.info(
                "emit_nfse idempotente: doc pk=%s já em pending para OS #%s",
                existing.pk,
                service_order.number,
            )
            return existing

        # Carregar destinatário
        person = cls._get_person_for_os(service_order)

        # Payload fora de transação: a consulta de retenção pode ir à rede.
        service_order.destinatario = person  # injetar para o builder
        payload = ManausNfseBuilder.build(
            service_order, config, "", parts_as_service=parts_as_service,
        )
        if extra_payload:
            payload.update(extra_payload)
        if parts_as_service:
            total_value = (service_order.services_total or 0) + (service_order.parts_total or 0)
        else:
            total_value = service_order.services_total or 0

        return cls._emitir_nfse_proprio(
            config,
            payload,
            triggered_by,
            service_order=service_order,
            destinatario=person,
            total_value=total_value,
        )

    @classmethod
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
        Envio fora de transação, como em ``emit_nfse``.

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
            EmissorValidationError: DPS inválida ou rejeitada (documento fica ``rejected``).
        """
        from apps.fiscal.models import FiscalDocument, FiscalEvent
        from apps.fiscal.services.manaus_nfse import ManualNfseBuilder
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

        # Payload fora de transação: a consulta de retenção pode ir à rede.
        payload = ManualNfseBuilder.build(input_data, person, config, "")
        if extra_payload:
            payload.update(extra_payload)

        return cls._emitir_nfse_proprio(
            config,
            payload,
            FiscalEvent.TriggeredBy.USER_MANUAL,
            destinatario=person,
            manual_reason=manual_reason,
            total_value=total_value,
            created_by=user,
        )

    @classmethod
    def _emitir_nfse_proprio(
        cls,
        config: "FiscalConfigModel",
        payload: dict[str, Any],
        triggered_by: str,
        service_order: Any = None,
        **campos: Any,
    ) -> "FiscalDocument":
        """Valida, numera e grava a NFS-e ANTES do envio; envia sem transação aberta.

        - Fase 0 (sem transação, nada gravado): monta a DPS e confere XSD e prestador com o
          número provisório (o atual da ``seq_nfse``). Recusa local levanta sem numerar.
        - Fase A (transação curta): trava a OS (se houver) e refaz a busca da NFS-e dela;
          tira o número da DPS e grava o documento ``pending`` e o ``EMIT_REQUEST``. O commit
          deixa o número durável antes do envio.
        - Fase B (sem transação): envia à Sefin.
        - Fase C (transação curta): grava a resposta, sem regredir documento que uma consulta
          paralela já resolveu. 503 deixa ``pending`` e agenda a consulta depois do commit;
          409 DPS_DE_OUTRA_NOTA rejeita sem exceção.

        Rejeição definitiva (4xx da Sefin ou recusa local tardia): o documento fica
        ``rejected`` e o número da DPS é pulado (antes a transação desfazia tudo e o número
        voltava). Inofensivo: a DPS não tem inutilização e o número só precisa ser único por
        série; a reemissão cria outro documento, como já acontece depois do 409.

        Raises:
            FiscalDocumentAlreadyAuthorized: OS já tem NFS-e autorizada.
            EmissorValidationError: recusa local (fase 0: nada gravado) ou rejeição (documento
                ``rejected``).
            Exception: falha inesperada no envio; o documento fica ``pending`` (pode ter
                chegado à Sefin) e a varredura de pendentes o consulta.
        """
        from apps.fiscal.models import FiscalDocument, FiscalEvent
        from apps.fiscal.services.ref_generator import next_fiscal_ref

        with cls._make_nfse_client(config) as client:
            # Fase 0: recusa local antes de numerar
            recusa = client.validar({**payload, "numero_dps": str(config.seq_nfse)})
            if recusa is not None:
                cls._raise_for_http(recusa)

            # Fase A: numera e grava; o commit deixa o número da DPS durável antes do envio
            with transaction.atomic():
                if service_order is not None:
                    existente = cls._nota_da_os(
                        service_order, FiscalDocument.DocumentType.NFSE, travar=True
                    )
                    if existente is not None and existente.status == FiscalDocument.Status.PENDING:
                        return existente
                ref, seq = next_fiscal_ref(config, "NFSE")
                payload = {**payload, "numero_dps": str(seq)}
                doc = FiscalDocument.objects.create(
                    document_type=FiscalDocument.DocumentType.NFSE,
                    status=FiscalDocument.Status.PENDING,
                    ref=ref,
                    config=config,
                    service_order=service_order,
                    payload_enviado=payload,
                    series=str(payload.get("serie_dps", "")),
                    environment=config.environment,
                    **campos,
                )
                FiscalEvent.objects.create(
                    document=doc,
                    event_type=FiscalEvent.EventType.EMIT_REQUEST,
                    payload=payload,
                    triggered_by=triggered_by,
                )

            # Fase B: envio sem transação aberta
            try:
                resp = client.emit_nfse(ref, payload)
            except Exception as exc:
                logger.error(
                    "NFS-e ref=%s: falha no envio (%s); fica pendente para consulta",
                    ref,
                    type(exc).__name__,
                )
                raise

        # Fase C: grava a resposta
        sc = resp.status_code
        # 401/403/429 o emissor já converte em 503; 409 é DPS existente na Sefin
        rejeitada = 400 <= sc < 500 and sc not in (401, 403, 409, 429)
        with transaction.atomic():
            doc = FiscalDocument.objects.select_for_update().get(pk=doc.pk)
            FiscalEvent.objects.create(
                document=doc,
                event_type=FiscalEvent.EventType.EMIT_RESPONSE,
                http_status=sc,
                response=resp.data or {"raw": resp.raw_text},
                duration_ms=resp.duration_ms,
                triggered_by=triggered_by,
            )
            if doc.status != FiscalDocument.Status.PENDING:
                return doc  # uma consulta paralela já resolveu: não regride
            if cls._dps_de_outra_nota(resp):
                return cls._rejeitar_dps_de_outra_nota(doc, resp)

            data = resp.data or {}
            if rejeitada:
                erro = cls._primeiro_erro(resp)
                doc.status = FiscalDocument.Status.REJECTED
                doc.natureza_rejeicao = str(erro.get("codigo") or f"HTTP_{sc}")
                doc.mensagem_sefaz = _mascarar(str(erro.get("mensagem", "")))
                doc.ultima_resposta = data
                doc.save(update_fields=[
                    "status", "natureza_rejeicao", "mensagem_sefaz", "ultima_resposta",
                ])
            elif sc == 503 or 200 <= sc < 300:
                # 503: a Sefin pode ter aceito a DPS; fica pendente, o número nunca volta
                if sc == 503:
                    doc.key = data.get("chave_nfse", "") or doc.key
                    doc.mensagem_sefaz = str(cls._primeiro_erro(resp).get("mensagem", ""))
                doc.ultima_resposta = data
                novo_status = _STATUS_MAP.get(data.get("status", ""), "")
                if novo_status and novo_status != "pending":
                    doc.status = novo_status
                    cls._aplicar_resposta(doc, data)
                doc.save(update_fields=["ultima_resposta", "status", *_CAMPOS_RESPOSTA])

                if doc.status == FiscalDocument.Status.PENDING:
                    from django.db import connection

                    from apps.fiscal.tasks import poll_fiscal_document

                    schema = getattr(connection.tenant, "schema_name", "public")
                    doc_id = str(doc.pk)
                    # depois do commit: Redis fora do ar não pode desfazer uma nota já enviada
                    transaction.on_commit(
                        lambda: poll_fiscal_document.apply_async(
                            args=[doc_id, schema], countdown=10
                        )
                    )
            # outro código: fica pendente (pode ter sido enviada); a varredura consulta
        if sc != 503:
            cls._raise_for_http(resp)
        return doc

    @classmethod
    def consult(cls, doc: "FiscalDocument") -> "FiscalDocument":
        """Consulta o status da nota no emissor próprio e atualiza o FiscalDocument.

        A consulta (que na NFS-e pode reenviar a DPS) roda sem transação aberta; a resposta
        é gravada depois, numa transação curta que trava o documento. Se outra chamada
        mudou o status enquanto a consulta estava na rede, a resposta não sobrescreve.

        Mapeamento da resposta → local:
        - "autorizado" / "autorizado_fora_horario" → authorized
        - "processando_autorizacao" / "em_homologacao" → pending (sem alteração)
        - "erro_autorizacao" / "denegado" → rejected
        - "cancelado" → cancelled

        Returns:
            FiscalDocument atualizado.

        Raises:
            EmissorError: resposta não 2xx que não seja 404 nem rejeição tratada acima
                (o evento CONSULT fica gravado).
        """
        from apps.fiscal.models import FiscalDocument, FiscalEvent

        nfse = doc.document_type == "nfse"
        status_antes = doc.status
        # Fase B: consulta sem transação aberta
        if nfse:
            config = doc.config or cls.get_config()
            with cls._make_nfse_client(config) as client:
                resp = client.consult_nfse(doc.ref)
        else:
            with cls._cliente_do_documento(doc) as client:
                resp = client.consultar(doc.key)

        # Fase C: grava a resposta
        falhou = False
        with transaction.atomic():
            doc = FiscalDocument.objects.select_for_update().get(pk=doc.pk)
            FiscalEvent.objects.create(
                document=doc,
                event_type=FiscalEvent.EventType.CONSULT,
                http_status=resp.status_code,
                response=resp.data or {"raw": resp.raw_text},
                duration_ms=resp.duration_ms,
                triggered_by=FiscalEvent.TriggeredBy.CELERY,
            )
            if doc.status != status_antes:
                return doc  # outra chamada já mudou a nota: não sobrescreve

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
                if (
                    not nfse
                    and doc.status == doc.Status.PENDING
                    and timezone.now() - doc.updated_at > _ESPERA_217
                ):
                    # cStat 217: a nota não existe na SEFAZ; a reemissão reusa número e chave
                    return cls._rejeitar_dps_de_outra_nota(doc, resp)
                # Documento ainda não chegou ao emissor — manter pending
                return doc

            if not 200 <= resp.status_code < 300:
                falhou = True
            else:
                data = resp.data or {}
                new_status = _STATUS_MAP.get(data.get("status", ""), "")
                if new_status and new_status != doc.status:
                    doc.status = new_status
                    cls._aplicar_resposta(doc, data)
                    doc.ultima_resposta = data
                    doc.save(update_fields=["status", *_CAMPOS_RESPOSTA, "ultima_resposta"])

        if falhou:
            cls._raise_for_http(resp)
        return doc

    @classmethod
    def cancel(cls, doc: "FiscalDocument", justificativa: str) -> "FiscalDocument":
        """Cancela documento fiscal autorizado.

        O pedido à SEFAZ/Receita vai sem transação aberta e o resultado é gravado depois,
        numa transação curta que trava o documento: um rollback não desfaz um
        cancelamento que já vale no fisco, e os eventos ficam mesmo se o fisco recusar.

        Args:
            doc: FiscalDocument com status=authorized.
            justificativa: mínimo 15 caracteres.

        Raises:
            FiscalInvalidStatus: documento não está em status=authorized.
            FiscalValidationError: justificativa muito curta ou cancelamento recusado.
            EmissorError: sem resposta do fisco (5xx/503) ou falha de autenticação.
        """
        from apps.fiscal.models import FiscalDocument, FiscalEvent

        nfse = doc.document_type == "nfse"
        if doc.importada:
            raise FiscalInvalidStatus(
                "Nota emitida fora do ERP: cancele no Emissor Nacional da NFS-e."
            )
        if doc.status != FiscalDocument.Status.AUTHORIZED:
            raise FiscalInvalidStatus(
                f"Cancelamento inválido: status atual é '{doc.status}', esperado 'authorized'."
            )
        if not justificativa or len(justificativa) < 15:
            raise FiscalValidationError(
                "justificativa deve ter pelo menos 15 caracteres."
            )
        if not nfse and (
            doc.authorized_at is None
            or timezone.now() - doc.authorized_at > PRAZO_CANCELAMENTO
        ):
            raise FiscalValidationError("Prazo de cancelamento encerrado (24 h da autorização).")

        FiscalEvent.objects.create(
            document=doc,
            event_type=FiscalEvent.EventType.CANCEL_REQUEST,
            payload={"justificativa": justificativa},
            triggered_by=FiscalEvent.TriggeredBy.USER,
        )

        # Fase B: pedido sem transação aberta
        if nfse:
            config = doc.config or cls.get_config()
            with cls._make_nfse_client(config) as client:
                resp = client.cancel_nfse(doc.ref, justificativa)
        else:
            with cls._cliente_do_documento(doc) as client:
                resp = client.cancelar(
                    doc.key, doc.protocolo, justificativa, autorizada_em=doc.authorized_at
                )

        # Fase C: grava o resultado
        aceito = 200 <= resp.status_code < 300
        with transaction.atomic():
            doc = FiscalDocument.objects.select_for_update().get(pk=doc.pk)
            FiscalEvent.objects.create(
                document=doc,
                event_type=FiscalEvent.EventType.CANCEL_REQUEST,
                http_status=resp.status_code,
                response=resp.data or {"raw": resp.raw_text},
                duration_ms=resp.duration_ms,
                triggered_by=FiscalEvent.TriggeredBy.USER,
            )
            if doc.status == FiscalDocument.Status.CANCELLED:
                return doc  # outro pedido já cancelou: a recusa por duplicidade não é erro
            if aceito:
                doc.status = FiscalDocument.Status.CANCELLED
                doc.cancelled_at = timezone.now()
                doc.ultima_resposta = resp.data or {}
                if nfse:
                    regravar_danfse(doc, "cancelada")
                else:
                    caminho = (resp.data or {}).get("caminho_xml_cancelamento", "")
                    doc.caminho_xml_cancelamento = caminho or doc.caminho_xml_cancelamento
                    regravar_danfe(doc, "cancelada")
                doc.save(update_fields=["status", "cancelled_at", "ultima_resposta",
                                        "caminho_pdf", "caminho_xml_cancelamento"])

        if nfse:
            sc = resp.status_code
            if 400 <= sc < 500 and sc not in (401, 403, 429):
                # recusa da Receita: vira mensagem ao usuário, como a recusa da SEFAZ na NF-e
                mensagem = _mascarar(str(cls._primeiro_erro(resp).get("mensagem", "")))
                raise FiscalValidationError(mensagem or "A Receita recusou o cancelamento.")
            cls._raise_for_http(resp)
        else:
            cls._raise_evento(resp)
        return doc

    # ── CCe — Carta de Correção Eletrônica (Sprint S3) ──────────────────────

    @classmethod
    def carta_correcao(cls, doc: "FiscalDocument", texto: str) -> dict[str, Any]:
        """Registra a Carta de Correção (evento 110110) de uma NF-e autorizada.

        Sem ``@transaction.atomic``: o ``FiscalEvent`` fica mesmo se a SEFAZ recusar.

        Returns:
            ``{"status": "ok", "sequencia": n, "data": resposta do emissor}``.

        Raises:
            FiscalValidationError: não é NF-e, ou a SEFAZ/validação local recusou.
            FiscalInvalidStatus: nota não autorizada.
            EmissorServerError: SEFAZ sem resposta.
        """
        from django.db.models import F

        from apps.fiscal.models import FiscalDocument, FiscalEvent

        if doc.document_type != FiscalDocument.DocumentType.NFE:
            raise FiscalValidationError("Carta de correção só existe para NF-e.")
        if doc.status != FiscalDocument.Status.AUTHORIZED:
            raise FiscalInvalidStatus("Carta de correção só para NF-e autorizada.")

        sequencia = doc.cce_count + 1
        with cls._cliente_do_documento(doc) as client:
            resp = client.carta_correcao(doc.key, texto, sequencia)

        FiscalEvent.objects.create(
            document=doc,
            event_type=FiscalEvent.EventType.CCE,
            triggered_by=FiscalEvent.TriggeredBy.USER,
            payload={"sequencia": sequencia, "texto": texto},
            response=resp.data or {"raw": resp.raw_text},
            http_status=resp.status_code,
            duration_ms=resp.duration_ms,
        )
        consumida = (resp.data or {}).get("sequencia_consumida")
        if consumida:  # 573: a sequência já existe na SEFAZ; o texto novo não foi registrado
            FiscalDocument.objects.filter(pk=doc.pk, cce_count__lt=consumida).update(
                cce_count=consumida
            )
            doc.refresh_from_db(fields=["cce_count"])
        cls._raise_evento(resp)

        FiscalDocument.objects.filter(pk=doc.pk).update(cce_count=F("cce_count") + 1)
        doc.refresh_from_db(fields=["cce_count"])
        return {"status": "ok", "sequencia": sequencia, "data": resp.data}

    # ── NF-e de Produto (Ciclo 07A) ──────────────────────────────────────────

    @classmethod
    def emit_nfe(
        cls,
        service_order: Any,
        tax_config: Any = None,  # NFeTaxConfig | None
        config: "FiscalConfigModel | None" = None,
        forma_pagamento: str = "01",
    ) -> "FiscalDocument":
        """Emite NF-e de produto (peças) de uma OS no emissor próprio (SEFAZ-AM).

        Idempotente como ``emit_nfse``: autorizada → ``FiscalDocumentAlreadyAuthorized``;
        pendente → devolve a existente. Rejeitada → reaproveita o mesmo documento (série e
        número), para não deixar buraco na numeração. Sem transação própria: a decisão final
        (com a OS travada) é refeita em ``_emitir_nfe_proprio``, junto da numeração.

        Raises:
            FiscalDocumentAlreadyAuthorized: OS já tem NF-e autorizada.
            NfeBuilderError: dados insuficientes (NCM, endereço, peças).
            EmissorValidationError: nota recusada antes do envio.
        """
        from apps.fiscal.models import FiscalDocument
        from apps.fiscal.services.nfe_builder import NFeBuilder

        if config is None:
            config = cls.get_config()

        # prévia sem trava: não monta nota para OS já resolvida
        existing = cls._nota_da_os(service_order, FiscalDocument.DocumentType.NFE)
        if existing is not None and existing.status == FiscalDocument.Status.PENDING:
            return existing

        person = cls._get_person_for_os(service_order)
        items = cls._items_from_os(service_order)
        if tax_config is None:
            tax_config = NFeBuilder.tax_config_from_fiscal_config(config)
        payload = NFeBuilder.build(
            items, config, person, tax_config, "", forma_pagamento=forma_pagamento
        )
        total_value = sum(i.quantidade * i.valor_unitario - i.valor_desconto for i in items)

        return cls._emitir_nfe_proprio(
            FiscalDocument.DocumentType.NFE,
            config,
            payload,
            reaproveitar=existing if cls._reaproveitavel(existing, config) else None,
            triggered_by="USER",
            service_order=service_order,
            destinatario=person,
            total_value=total_value,
        )

    @classmethod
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

        Raises:
            FiscalValidationError: manual_reason vazio.
            NfeBuilderError: dados insuficientes.
        """
        from decimal import Decimal

        from apps.fiscal.models import FiscalDocument
        from apps.fiscal.services.nfe_builder import NFeBuilder, NFeItem, NFeTaxConfig
        from apps.persons.models import Person

        if config is None:
            config = cls.get_config()

        manual_reason = input_data.get("manual_reason", "").strip()
        if not manual_reason:
            raise FiscalValidationError("manual_reason é obrigatório para emissão manual.")

        person = Person.objects.prefetch_related("documents", "addresses").get(
            pk=input_data["destinatario_id"]
        )
        aliquota = input_data.get("icms_aliquota")
        tax_config = NFeTaxConfig(
            cst_icms=input_data.get("cst_icms") or config.cst_icms_saida,
            icms_aliquota=(
                Decimal(str(aliquota)) if aliquota else config.icms_aliquota_intraestadual
            ),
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
        payload = NFeBuilder.build(
            items, config, person, tax_config, "",
            forma_pagamento=input_data.get("forma_pagamento", "01"),
            observacoes=input_data.get("observacoes", ""),
        )
        total_value = sum(i.quantidade * i.valor_unitario - i.valor_desconto for i in items)

        return cls._emitir_nfe_proprio(
            FiscalDocument.DocumentType.NFE,
            config,
            payload,
            triggered_by="USER_MANUAL",
            destinatario=person,
            manual_reason=manual_reason,
            total_value=total_value,
            created_by=user,
        )

    # ── NFC-e Cupom Fiscal (Modelo 65) ──────────────────────────────────────

    @classmethod
    def emit_nfce(
        cls,
        items_data: list[dict],
        config: "FiscalConfigModel | None" = None,
        forma_pagamento: str = "01",
        cpf_destinatario: str = "",
        nome_destinatario: str = "",
        observacoes: str = "",
        triggered_by: str = "USER",
        created_by: Any = None,
    ) -> "FiscalDocument":
        """Emite NFC-e (cupom fiscal eletrônico) no emissor próprio (SEFAZ-AM).

        Args:
            items_data: lista de dicts com campos do item (descricao, ncm, quantidade, etc.).
            config: emissor fiscal; se None, usa get_config().
            forma_pagamento: código de pagamento (01=dinheiro, 03=crédito, 04=débito, 17=pix).
            cpf_destinatario: CPF do consumidor (opcional para vendas < R$200).
            nome_destinatario: nome do consumidor (opcional).
            observacoes: texto livre.
            triggered_by: origem da emissão ("USER", "USER_MANUAL").
            created_by: usuário autor (gravado já na criação do documento).

        Returns:
            FiscalDocument criado.

        Raises:
            NfceBuilderError: dados insuficientes para construir payload.
            EmissorValidationError: nota recusada antes do envio.
        """
        from decimal import Decimal

        from apps.fiscal.models import FiscalDocument
        from apps.fiscal.services.nfce_builder import NfceBuilder, NfceItem

        if config is None:
            config = cls.get_config()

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
            tax_config=NfceBuilder.tax_config_from_fiscal_config(config),
            ref="",
            forma_pagamento=forma_pagamento,
            cpf_destinatario=cpf_destinatario,
            nome_destinatario=nome_destinatario,
            observacoes=observacoes,
        )
        total_value = sum(i.quantidade * i.valor_unitario - i.valor_desconto for i in items)

        return cls._emitir_nfe_proprio(
            FiscalDocument.DocumentType.NFCE,
            config,
            payload,
            triggered_by=triggered_by,
            manual_reason="NFC-e emissão direta",
            total_value=total_value,
            created_by=created_by,
        )

    @classmethod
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
            created_by=user,
        )
        return doc

    # ── NF-e/NFC-e próprias: numeração, envio, inutilização e prévia ────────

    @staticmethod
    def _dados_emissao(
        config: "FiscalConfigModel", modelo: str, serie: str, numero: int, cnf: str = ""
    ) -> DadosEmissao:
        """Numeração e chave de uma emissão agora (cNF novo se não vier)."""
        emissao = timezone.now()
        cnf = cnf or novo_cnf(numero)
        chave = gerar_chave(C_UF_AM, emissao, config.cnpj, modelo, serie, numero, "1", cnf)
        return DadosEmissao(modelo, serie, numero, chave, cnf, config.environment, emissao)

    @staticmethod
    def _numero_inutilizado(
        config: "FiscalConfigModel", modelo: str, serie: str, numero: int
    ) -> bool:
        """True se o número está numa inutilização aceita pela SEFAZ."""
        from apps.fiscal.models import FiscalEvent

        return FiscalEvent.objects.filter(
            event_type=FiscalEvent.EventType.INUTILIZACAO,
            http_status=200,
            payload__cnpj=config.cnpj,
            payload__ambiente=config.environment,
            payload__modelo=modelo,
            payload__serie=int(serie),
            payload__numero_inicial__lte=numero,
            payload__numero_final__gte=numero,
        ).exists()

    @classmethod
    def _reaproveitavel(
        cls, doc: "FiscalDocument | None", config: "FiscalConfigModel"
    ) -> bool:
        """True se a NF-e rejeitada pode ser reenviada com o mesmo número e série.

        Não reaproveita nota denegada, número usado por outra chave (539), já denegado (205)
        ou já inutilizado na SEFAZ (206, mesmo fora do ERP), de outro emissor ou ambiente, nem
        número com inutilização registrada aqui.
        """
        if doc is None or doc.status != doc.Status.REJECTED or not doc.number.isdigit():
            return False
        modelo = "65" if doc.document_type == "nfce" else "55"
        return (
            doc.config_id == config.pk
            and doc.environment == config.environment
            and bool(doc.series)
            and (doc.ultima_resposta or {}).get("status") != "denegado"
            and doc.natureza_rejeicao not in _NUMERO_QUEIMADO
            and not cls._numero_inutilizado(config, modelo, doc.series, int(doc.number))
        )

    @classmethod
    def _nota_da_os(
        cls, service_order: Any, document_type: str, *, travar: bool = False
    ) -> "FiscalDocument | None":
        """Última nota do tipo da OS; com ``travar``, trava a OS e a nota até o fim da transação.

        Raises:
            FiscalDocumentAlreadyAuthorized: OS já tem a nota (NF-e/NFS-e) autorizada.
        """
        from apps.fiscal.models import FiscalDocument

        notas = FiscalDocument.objects.filter(
            service_order=service_order, document_type=document_type
        ).order_by("-created_at")
        if travar:
            cls._travar_os(service_order)
            notas = notas.select_for_update()
        existing = notas.first()
        if existing is not None and existing.status == FiscalDocument.Status.AUTHORIZED:
            rotulo = "NFS-e" if document_type == FiscalDocument.DocumentType.NFSE else "NF-e"
            raise FiscalDocumentAlreadyAuthorized(
                f"OS #{service_order.number} já possui {rotulo} autorizada "
                f"(doc pk={existing.pk})."
            )
        return existing

    @classmethod
    def _emitir_nfe_proprio(
        cls,
        document_type: str,
        config: "FiscalConfigModel",
        payload: dict[str, Any],
        *,
        triggered_by: str,
        reaproveitar: "FiscalDocument | None" = None,
        **campos: Any,
    ) -> "FiscalDocument":
        """Valida, numera e grava o documento com a chave ANTES do envio; envia sem transação.

        - Fase 0 (sem transação, nada gravado): monta, assina e valida no XSD com numeração
          provisória (a atual da sequência, ou a do documento a reaproveitar). Recusa local
          levanta sem numerar.
        - Fase A (transação curta): trava a OS (se houver) e refaz a busca da NF-e dela;
          numera (próxima ``seq_nfe``/``seq_nfce``, série do emissor) ou reaproveita a NF-e
          rejeitada da OS (mesmo número e série; a chave só muda se mudou o mês, AAMM); grava o
          documento ``pending`` e o ``EMIT_REQUEST``. O commit deixa a chave durável.
        - Fase B (sem transação): envia à SEFAZ-AM.
        - Fase C (transação curta): grava a resposta, sem regredir documento que uma consulta
          paralela já resolveu. 202 deixa ``pending`` e agenda a consulta pela chave.

        Raises:
            EmissorValidationError: recusada localmente (na fase 0 nada foi gravado; depois da
                fase A o documento fica ``rejected`` e o número volta a ser reaproveitável).
            EmissorServerError: XML não pôde ser guardado (nada foi enviado; documento
                ``rejected``, número reaproveitável).
            Exception: falha inesperada no envio; o documento fica ``pending`` (pode ter
                chegado à SEFAZ) e a varredura de pendentes o consulta.
        """
        from apps.fiscal.models import FiscalDocument, FiscalEvent
        from apps.fiscal.services.ref_generator import next_fiscal_ref

        cls._exigir_producao_liberada(config)
        nfce = document_type == FiscalDocument.DocumentType.NFCE
        modelo = "65" if nfce else "55"
        with cls._make_nfe_client(config, modelo) as client:
            # Fase 0: recusa local antes de numerar
            if reaproveitar is not None:
                serie, numero = reaproveitar.series, int(reaproveitar.number)
            else:
                serie = config.serie_nfce if nfce else config.serie_nfe
                numero = config.seq_nfce if nfce else config.seq_nfe
            provisorio = cls._dados_emissao(config, modelo, serie, numero)
            recusa = client.validar({**payload, "cnf": provisorio.cnf}, provisorio)
            if recusa is not None:
                cls._raise_for_http(recusa)

            # Fase A: numera e grava; o commit deixa a chave durável antes do envio
            with transaction.atomic():
                service_order = campos.get("service_order")
                if service_order is not None:
                    existente = cls._nota_da_os(
                        service_order, FiscalDocument.DocumentType.NFE, travar=True
                    )
                    if existente is not None and existente.status == FiscalDocument.Status.PENDING:
                        return existente
                    reaproveitar = existente if cls._reaproveitavel(existente, config) else None
                if reaproveitar is not None:
                    doc = reaproveitar
                    dados = cls._dados_emissao(config, modelo, doc.series, int(doc.number))
                    if doc.key[2:6] == dados.chave[2:6]:  # mesmo AAMM: mesma chave
                        cnf = str((doc.payload_enviado or {}).get("cnf", ""))
                        dados = cls._dados_emissao(
                            config, modelo, doc.series, int(doc.number), cnf
                        )
                    payload = {**payload, "cnf": dados.cnf}
                    doc.key = dados.chave
                    doc.payload_enviado = payload
                    doc.status = FiscalDocument.Status.PENDING
                    doc.mensagem_sefaz = ""
                    doc.natureza_rejeicao = ""
                    for campo, valor in campos.items():
                        setattr(doc, campo, valor)
                    doc.save()
                else:
                    ref, seq = next_fiscal_ref(config, "NFCE" if nfce else "NFE")
                    serie = config.serie_nfce if nfce else config.serie_nfe
                    dados = cls._dados_emissao(config, modelo, serie, seq)
                    payload = {**payload, "cnf": dados.cnf}
                    doc = FiscalDocument.objects.create(
                        document_type=document_type,
                        status=FiscalDocument.Status.PENDING,
                        ref=ref,
                        config=config,
                        number=str(seq),
                        series=serie,
                        key=dados.chave,
                        payload_enviado=payload,
                        environment=config.environment,
                        **campos,
                    )
                FiscalEvent.objects.create(
                    document=doc,
                    event_type=FiscalEvent.EventType.EMIT_REQUEST,
                    payload=payload,
                    triggered_by=triggered_by,
                )

            # Fase B: envio sem transação aberta
            try:
                resp = client.emitir(payload, dados)
            except Exception as exc:
                logger.error(
                    "NF-e %s nº %s: falha no envio (%s); fica pendente para consulta",
                    modelo,
                    doc.number,
                    type(exc).__name__,
                )
                raise

        # Fase C: grava a resposta
        with transaction.atomic():
            doc = FiscalDocument.objects.select_for_update().get(pk=doc.pk)
            FiscalEvent.objects.create(
                document=doc,
                event_type=FiscalEvent.EventType.EMIT_RESPONSE,
                http_status=resp.status_code,
                response=resp.data or {"raw": resp.raw_text},
                duration_ms=resp.duration_ms,
                triggered_by=triggered_by,
            )
            if doc.status != FiscalDocument.Status.PENDING:
                return doc  # uma consulta paralela já resolveu: não regride

            data = resp.data or {}
            if resp.status_code in (400, 503):
                # nada foi enviado: rejeitada, o número volta a ser reaproveitável
                erro = cls._primeiro_erro(resp)
                doc.status = FiscalDocument.Status.REJECTED
                doc.natureza_rejeicao = str(erro.get("codigo") or "NAO_ENVIADA")
                doc.mensagem_sefaz = _mascarar(str(erro.get("mensagem", "")))
                doc.ultima_resposta = data
                doc.save(update_fields=[
                    "status", "natureza_rejeicao", "mensagem_sefaz", "ultima_resposta",
                ])
            elif resp.status_code in (200, 202):  # 202: SEFAZ sem resposta → consultar
                doc.ultima_resposta = data
                novo_status = _STATUS_MAP.get(data.get("status", ""), "")
                if novo_status and novo_status != "pending":
                    doc.status = novo_status
                    cls._aplicar_resposta(doc, data)
                else:
                    doc.mensagem_sefaz = str(data.get("mensagem_sefaz", ""))
                doc.save(update_fields=["ultima_resposta", "status", *_CAMPOS_RESPOSTA])

                if doc.status == FiscalDocument.Status.PENDING:
                    from django.db import connection

                    from apps.fiscal.tasks import poll_fiscal_document

                    schema = getattr(connection.tenant, "schema_name", "public")
                    doc_id = str(doc.pk)
                    # depois do commit: Redis fora do ar não pode desfazer uma nota já enviada
                    transaction.on_commit(
                        lambda: poll_fiscal_document.apply_async(
                            args=[doc_id, schema], countdown=10
                        )
                    )
            # outro código: fica pendente (pode ter sido enviada); a varredura consulta
        cls._raise_for_http(resp)
        return doc

    @staticmethod
    def _conferir_faixa_inutilizacao(
        config: "FiscalConfigModel", modelo: str, serie: str, inicio: int, fim: int
    ) -> None:
        """Recusa faixa que queimaria número futuro ou cobriria nota viva.

        Raises:
            FiscalValidationError: faixa invertida, grande demais, ainda não alcançada pela
                numeração ou com número de nota autorizada, pendente, cancelada ou denegada.
        """
        from apps.fiscal.models import FiscalDocument

        if inicio > fim:
            raise FiscalValidationError("O número inicial é maior que o final.")
        if fim - inicio + 1 > 1000:
            raise FiscalValidationError("A faixa de inutilização é de no máximo 1000 números.")
        proximo = config.seq_nfce if modelo == "65" else config.seq_nfe
        if fim >= proximo:
            raise FiscalValidationError(
                f"O número {fim} ainda não foi usado (o próximo é o {proximo}); "
                "inutilizar agora queimaria numeração futura."
            )
        viva = (
            FiscalDocument.objects.filter(
                config=config,
                document_type="nfce" if modelo == "65" else "nfe",
                series=str(serie),
                number__in=[str(n) for n in range(inicio, fim + 1)],
            )
            .filter(
                Q(status__in=["authorized", "pending", "cancelled"])
                | Q(ultima_resposta__status="denegado")
            )
            .exists()
        )
        if viva:
            raise FiscalValidationError(
                "A faixa tem número de nota autorizada, pendente, cancelada ou denegada; "
                "só se inutiliza número que não virou nota."
            )

    @classmethod
    def inutilizar(
        cls,
        config: "FiscalConfigModel",
        modelo: str,
        serie: str,
        inicio: int,
        fim: int,
        justificativa: str,
    ) -> dict[str, Any]:
        """Inutiliza a faixa de numeração na SEFAZ-AM e grava o ``FiscalEvent`` INUTILIZACAO.

        Sem ``@transaction.atomic``: o evento fica mesmo se a SEFAZ recusar.

        Returns:
            ``data`` da resposta (protocolo e caminho do ``procInutNFe``).

        Raises:
            FiscalValidationError: recusada aqui ou pela SEFAZ.
            EmissorServerError: SEFAZ sem resposta.
        """
        from apps.fiscal.models import FiscalEvent

        cls._exigir_producao_liberada(config)
        cls._conferir_faixa_inutilizacao(config, modelo, serie, inicio, fim)
        ano = timezone.now().astimezone(ZoneInfo("America/Manaus")).year
        with cls._make_nfe_client(config, modelo) as client:
            resp = client.inutilizar(serie, inicio, fim, justificativa, ano)
        FiscalEvent.objects.create(
            event_type=FiscalEvent.EventType.INUTILIZACAO,
            triggered_by=FiscalEvent.TriggeredBy.USER,
            payload={
                "cnpj": config.cnpj,
                "ambiente": config.environment,
                "modelo": modelo,
                "serie": int(serie),
                "numero_inicial": inicio,
                "numero_final": fim,
                "justificativa": justificativa,
            },
            response=resp.data or {"raw": resp.raw_text},
            http_status=resp.status_code,
            duration_ms=resp.duration_ms,
        )
        cls._raise_evento(resp)
        return resp.data or {}

    @classmethod
    def previa_danfe(
        cls, payload: dict[str, Any], config: "FiscalConfigModel | None" = None
    ) -> bytes:
        """PDF do DANFE de um payload de NF-e, sem enviar (sem protocolo: "SEM VALOR FISCAL").

        Usa o próximo número da série sem consumi-lo.

        Raises:
            FiscalValidationError: payload incompleto ou inválido.
        """
        if config is None:
            config = cls.get_config()
        dados = cls._dados_emissao(config, "55", config.serie_nfe, config.seq_nfe)
        try:
            return gerar_danfe_pdf(montar_nfe(payload, dados, config))
        except NfeXmlInvalido:
            raise
        except (KeyError, ValueError, TypeError, AttributeError) as exc:
            logger.info("previa_danfe: payload incompleto (%s)", type(exc).__name__)
            raise FiscalValidationError("Dados insuficientes para a prévia do DANFE.") from exc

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

        Campos lidos: chave_nfse / chave_nfe, numero_nfse / numero, serie, protocolo,
        caminho_xml_nota_fiscal, url_danfse / url / caminho_danfe, mensagem_sefaz e erros[].
        Campo ausente na resposta mantém o valor do documento (a NF-e rejeitada guarda
        número, série e chave para a reemissão).
        """
        # Chave de 50 dígitos da NFS-e nacional (sem ela, o número) ou 44 da NF-e/NFC-e.
        doc.key = (
            data.get("chave_nfse") or data.get("chave_nfe") or data.get("numero_nfse")
            or doc.key or ""
        )
        doc.number = data.get("numero_nfse") or data.get("numero") or doc.number or ""
        doc.series = data.get("serie") or doc.series or ""
        doc.protocolo = data.get("protocolo") or doc.protocolo or ""

        doc.caminho_xml = data.get("caminho_xml_nota_fiscal") or doc.caminho_xml or ""

        doc.caminho_pdf = (
            data.get("url_danfse")
            or data.get("url")
            or data.get("caminho_pdf")
            or data.get("caminho_danfe")
            or doc.caminho_pdf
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
