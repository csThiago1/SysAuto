"""
Paddock Solutions — Fiscal — Views DRF
Motor de Orçamentos (MO) — Sprint MO-5: NF-e Entrada
Ciclo 06C: NfseEmitView, NfseEmitManualView, FiscalDocumentViewSet
NFC-e: NfceEmitView — cupom fiscal eletrônico (modelo 65)

RBAC:
  - Leitura: CONSULTANT+
  - Criação/reconciliação: MANAGER+
  - Geração de estoque: MANAGER+
  - Emissão NFS-e automática: CONSULTANT+
  - Emissão NFS-e manual: ADMIN+
  - Emissão NFC-e: CONSULTANT+
  - Cancelamento: MANAGER+
"""

import logging
import threading

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.files.storage import default_storage
from django.db import connection
from django.db.models import Count, F, Q, Sum
from django.http import HttpResponse
from django.utils.dateparse import parse_date
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from drf_spectacular.utils import extend_schema
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.authentication.permissions import (
    IsAdminOrAbove,
    IsConsultantOrAbove,
    IsManagerOrAbove,
    PermissionsByActionMixin,
)
from apps.fiscal.models import (
    CertificadoDigital,
    EstadoDistribuicao,
    FiscalConfigModel,
    FiscalDocument,
    FiscalEvent,
    NFeEntrada,
    NFeEntradaItem,
    NotaRecebida,
)
from apps.fiscal.serializers import (
    CertificadoDigitalSerializer,
    CertificadoUploadSerializer,
    DetailResponseSerializer,
    FiscalDocumentListSerializer,
    FiscalDocumentSerializer,
    EstadoDistribuicaoSerializer,
    GerarFinanceiroRequestSerializer,
    ManifestarNotaRequestSerializer,
    ManualNfeInputSerializer,
    ManualNfseInputSerializer,
    NFeEntradaCreateSerializer,
    NFeEntradaDetailSerializer,
    NFeEntradaItemReconciliarSerializer,
    NFeEntradaItemSerializer,
    NFeEntradaListSerializer,
    NfceEmitRequestSerializer,
    NfeEmitRequestSerializer,
    NfeInutilizacaoRequestSerializer,
    NfeInutilizacaoResponseSerializer,
    NfseEmitRequestSerializer,
    NfseSubstituirRequestSerializer,
    NotaRecebidaSerializer,
    PropostaFinanceiraSerializer,
    ResultadoSincronizacaoSerializer,
    SincronizarNotasRequestSerializer,
    ResumoFiscalResponseSerializer,
    TotaisDocumentosSerializer,
)
from apps.fiscal.proprio.certificado import CertificadoInvalido, salvar_certificado
from apps.fiscal.proprio.danfe import gerar_danfe_pdf
from apps.fiscal.proprio.danfse import gerar_danfse_pdf, regravar_danfse
from apps.fiscal.proprio.leitura_recebidas import DocumentoIlegivel, ler_nfse, ler_proc_nfe
from apps.fiscal.proprio.manifestacao import ManifestacaoRecusada, manifestar
from apps.fiscal.proprio.manifesto import sincronizar_empresas
from apps.fiscal.services.ingestao import EstoqueJaGerado, NFeIngestaoService

logger = logging.getLogger(__name__)

# Sincronizações manuais em andamento: (schema do tenant, cnpj ou "") — evita threads empilhadas.
_SINCRONIZANDO: set[tuple[str, str]] = set()
_SINCRONIZANDO_LOCK = threading.Lock()


class NFeEntradaViewSet(PermissionsByActionMixin, viewsets.ModelViewSet):
    """CRUD de NF-e de Entrada + ações: reconciliar item e gerar estoque."""


    def get_queryset(self):  # type: ignore[override]
        qs = (
            NFeEntrada.objects.filter(is_active=True)
            .prefetch_related("itens")
            .order_by("-created_at")
        )

        status_filter = self.request.query_params.get("status")
        if status_filter:
            qs = qs.filter(status=status_filter)

        emitente = self.request.query_params.get("emitente")
        if emitente:
            qs = qs.filter(emitente_nome__icontains=emitente)

        return qs

    def get_serializer_class(self):  # type: ignore[override]
        if self.action == "retrieve":
            return NFeEntradaDetailSerializer
        if self.action in ("create",):
            return NFeEntradaCreateSerializer
        return NFeEntradaListSerializer

    write_actions = (
        "create",
        "update",
        "partial_update",
        "destroy",
        "reconciliar_item",
        "gerar_estoque",
        "link_po",
    )

    @action(detail=True, methods=["post"], url_path=r"itens/(?P<item_pk>[^/.]+)/reconciliar")
    def reconciliar_item(
        self, request: Request, pk: str | None = None, item_pk: str | None = None
    ) -> Response:
        """Reconcilia um NFeEntradaItem com peça ou material canônico."""
        nfe = self.get_object()
        try:
            item = nfe.itens.get(pk=item_pk)
        except NFeEntradaItem.DoesNotExist:
            return Response({"detail": "Item não encontrado."}, status=status.HTTP_404_NOT_FOUND)

        ser = NFeEntradaItemReconciliarSerializer(data=request.data)
        ser.is_valid(raise_exception=True)

        item.status_reconciliacao = ser.validated_data["status_reconciliacao"]
        if "peca_canonica_id" in ser.validated_data:
            item.peca_canonica_id = ser.validated_data.get("peca_canonica_id")
        if "material_canonico_id" in ser.validated_data:
            item.material_canonico_id = ser.validated_data.get("material_canonico_id")
        if "codigo_fornecedor_id" in ser.validated_data:
            item.codigo_fornecedor_id = ser.validated_data.get("codigo_fornecedor_id")
        item.save()

        return Response(NFeEntradaItemSerializer(item).data)

    @action(detail=True, methods=["post"], url_path="gerar-estoque")
    def gerar_estoque(self, request: Request, pk: str | None = None) -> Response:
        """Gera registros de estoque (UnidadeFisica / LoteInsumo) para a NF-e.

        Idempotente: retorna erro se estoque já foi gerado (P10).
        """
        nfe = self.get_object()
        # pela chave também: nota cancelada antes de chegar o XML não fica ligada à entrada
        ligada = Q(nfe_entrada=nfe) | (Q(chave=nfe.chave_acesso) if nfe.chave_acesso else Q())
        if NotaRecebida.objects.filter(
            ligada,
            situacao__in=(NotaRecebida.Situacao.CANCELADA, NotaRecebida.Situacao.DENEGADA),
        ).exists():
            return Response(
                {"detail": "NF-e cancelada pelo emitente; não gera estoque."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            resultado = NFeIngestaoService.criar_registros_estoque(
                str(nfe.pk), realizado_por_id=str(request.user.pk)
            )
        except EstoqueJaGerado:
            return Response(
                {"detail": "Estoque já gerado para esta NF-e."},
                status=status.HTTP_409_CONFLICT,
            )
        except Exception as exc:
            logger.error("Erro ao gerar estoque para NF-e %s: %s", pk, type(exc).__name__)
            return Response(
                {"detail": "Erro ao gerar estoque."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        return Response(resultado, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["get"], url_path="match-po")
    def match_po(self, request: Request, pk: str | None = None) -> Response:
        """GET /api/v1/fiscal/nfe-entrada/{id}/match-po/
        Returns list of matching PurchaseOrders for this NFeEntrada.
        """
        nfe = self.get_object()
        from apps.fiscal.services.matching import PurchaseOrderMatchingService

        matches = PurchaseOrderMatchingService.find_matches(nfe)
        return Response([
            {
                "id": str(po.pk),
                "number": getattr(po, "number", ""),
                "supplier_name": po.supplier.name if po.supplier else "",
                "total": str(getattr(po, "total", 0)),
                "status": po.status,
                "created_at": po.created_at.isoformat() if po.created_at else "",
            }
            for po in matches
        ])

    @action(detail=True, methods=["post"], url_path="link-po")
    def link_po(self, request: Request, pk: str | None = None) -> Response:
        """POST /api/v1/fiscal/nfe-entrada/{id}/link-po/
        Body: { "purchase_order_id": "uuid" }
        """
        nfe = self.get_object()
        po_id = request.data.get("purchase_order_id")
        if not po_id:
            raise ValidationError({"purchase_order_id": "ID do pedido é obrigatório."})
        from apps.fiscal.services.matching import PurchaseOrderMatchingService

        success = PurchaseOrderMatchingService.link(nfe, po_id)
        if success:
            return Response({"status": "linked"})
        return Response({"detail": "Erro ao vincular."}, status=status.HTTP_400_BAD_REQUEST)


# ─── 06C: Emissão NFS-e ──────────────────────────────────────────────────────


class NfseEmitView(APIView):
    """Emite NFS-e a partir de uma OS.

    Body: {"service_order_id": "uuid"}
    Retorna: FiscalDocumentSerializer
    RBAC: CONSULTANT+
    """

    permission_classes = [IsAuthenticated, IsConsultantOrAbove]

    @extend_schema(
        request=NfseEmitRequestSerializer,
        responses={200: FiscalDocumentSerializer, 400: DetailResponseSerializer},
    )
    def post(self, request: Request) -> Response:
        from apps.fiscal.exceptions import FiscalDocumentAlreadyAuthorized
        from apps.fiscal.services.fiscal_service import FiscalService
        from apps.service_orders.models import ServiceOrder

        service_order_id = request.data.get("service_order_id")
        if not service_order_id:
            return Response(
                {"detail": "service_order_id obrigatório."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            order = ServiceOrder.objects.prefetch_related(
                "fiscal_documents"
            ).get(pk=service_order_id, is_active=True)
        except ServiceOrder.DoesNotExist:
            return Response({"detail": "OS não encontrada."}, status=status.HTTP_404_NOT_FOUND)

        if order.customer_type != "private":
            return Response(
                {"detail": "NFS-e só aplicável a OS de cliente particular."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            doc = FiscalService.emit_nfse(order)
        except FiscalDocumentAlreadyAuthorized:
            return Response(
                {"detail": "OS já possui NFS-e autorizada."},
                status=status.HTTP_409_CONFLICT,
            )
        except Exception as exc:
            from apps.fiscal.exceptions import EmissorError, NfseBuilderError, FiscalValidationError
            if isinstance(exc, (NfseBuilderError, FiscalValidationError)):
                return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
            if isinstance(exc, EmissorError):
                logger.error("NfseEmitView: erro do emissor para OS %s: %s", service_order_id, exc)
                return Response({"detail": "Erro na comunicação com o serviço fiscal."}, status=status.HTTP_400_BAD_REQUEST)
            logger.error("NfseEmitView: erro ao emitir NFS-e para OS %s: %s", service_order_id, exc)
            return Response(
                {"detail": "Erro ao emitir NFS-e."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        return Response(FiscalDocumentSerializer(doc).data, status=status.HTTP_201_CREATED)


class NfseSubstituirView(APIView):
    """Substitui uma NFS-e autorizada emitindo uma nova em seu lugar.

    POST /api/v1/fiscal/nfse/substituir/
    Body: {
        "chave_nfse_substituida": "<chave_acesso_da_nota_original>",
        "service_order_id": "<uuid>",           (obrigatório por ora)
        "codigo_justificativa": "01"–"05"|"99"  (default "01")
    }
    Códigos: 01-Erro cadastral, 02-Erro descrição, 03-Erro tributação,
             04-Erro valor, 05-Outros, 99-Não especificado.
    RBAC: ADMIN+
    """

    permission_classes = [IsAuthenticated, IsAdminOrAbove]

    @extend_schema(
        request=NfseSubstituirRequestSerializer,
        responses={200: DetailResponseSerializer, 400: DetailResponseSerializer},
    )
    def post(self, request: Request) -> Response:
        from apps.fiscal.exceptions import (
            FiscalDocumentAlreadyAuthorized,
            EmissorError,
            FiscalValidationError,
            NfseBuilderError,
        )
        from apps.fiscal.services.fiscal_service import FiscalService

        chave = request.data.get("chave_nfse_substituida")
        if not chave:
            raise ValidationError(
                {"chave_nfse_substituida": "Chave da NFS-e a substituir é obrigatória."}
            )

        codigo = request.data.get("codigo_justificativa", "01")
        if codigo not in ("01", "02", "03", "04", "05", "99"):
            raise ValidationError({"codigo_justificativa": "Código inválido. Use 01–05 ou 99."})

        # Localizar documento original
        try:
            original = FiscalDocument.objects.get(
                key=chave, status="authorized", document_type="nfse"
            )
        except FiscalDocument.DoesNotExist:
            raise ValidationError(
                {"detail": "NFS-e original não encontrada ou não está autorizada."}
            )

        if original.importada:
            raise ValidationError(
                {"detail": "Nota emitida fora do ERP: substitua no Emissor Nacional da NFS-e."}
            )

        service_order_id = request.data.get("service_order_id")
        if not service_order_id:
            raise ValidationError(
                {"detail": "Substituição manual ainda não implementada. Use service_order_id."}
            )

        try:
            from apps.service_orders.models import ServiceOrder

            so = ServiceOrder.objects.get(pk=service_order_id, is_active=True)
        except ServiceOrder.DoesNotExist:
            return Response({"detail": "OS não encontrada."}, status=status.HTTP_404_NOT_FOUND)

        try:
            result = FiscalService.emit_nfse(
                so,
                extra_payload={
                    "chave_nfse_substituida": chave,
                    "codigo_justificativa_substituicao": codigo,
                },
            )
        except FiscalDocumentAlreadyAuthorized as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except (NfseBuilderError, FiscalValidationError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except EmissorError as exc:
            logger.error("NfseSubstituirView: erro do emissor para OS %s: %s", service_order_id, exc)
            return Response(
                {"detail": "Erro na comunicação com o serviço fiscal."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception as exc:
            logger.error("NfseSubstituirView: erro inesperado: %s", exc)
            return Response(
                {"detail": "Erro ao substituir NFS-e."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        # Marcar original como substituída
        original.substituida_por = result
        regravar_danfse(original, "substituida")
        original.save(update_fields=["substituida_por", "caminho_pdf"])

        return Response(
            {"status": "ok", "nova_ref": result.ref},
            status=status.HTTP_201_CREATED,
        )


class NfseEmitManualView(APIView):
    """Emite NFS-e manual (ad-hoc, sem OS vinculada).

    RBAC: ADMIN+
    """

    permission_classes = [IsAuthenticated, IsAdminOrAbove]

    @extend_schema(
        request=ManualNfseInputSerializer,
        responses={200: FiscalDocumentSerializer, 400: DetailResponseSerializer},
    )
    def post(self, request: Request) -> Response:
        from apps.fiscal.exceptions import FiscalValidationError, NfseBuilderError
        from apps.fiscal.services.fiscal_service import FiscalService

        ser = ManualNfseInputSerializer(data=request.data)
        if not ser.is_valid():
            return Response(ser.errors, status=status.HTTP_400_BAD_REQUEST)

        try:
            doc = FiscalService.emit_manual_nfse(ser.validated_data, user=request.user)
        except (NfseBuilderError, FiscalValidationError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as exc:
            from apps.fiscal.exceptions import EmissorError
            if isinstance(exc, EmissorError):
                logger.error("NfseEmitManualView: erro do emissor: %s", exc)
                return Response({"detail": "Erro na comunicação com o serviço fiscal."}, status=status.HTTP_400_BAD_REQUEST)
            logger.error("NfseEmitManualView: erro ao emitir NFS-e manual: %s", exc)
            return Response(
                {"detail": "Erro ao emitir NFS-e manual."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        return Response(FiscalDocumentSerializer(doc).data, status=status.HTTP_201_CREATED)


# ─── 07A: Emissão NF-e de Produto ────────────────────────────────────────────


def _resposta_erro_emissor(origem: str, exc: Exception) -> Response:
    """Recusa local do emissor (400) mostra a mensagem dele (já mascarada); resto genérico."""
    from apps.fiscal.exceptions import EmissorValidationError

    dados = exc.args[0] if exc.args and isinstance(exc.args[0], dict) else {}
    erros = dados.get("erros") or [{}]
    erro = erros[0] if isinstance(erros[0], dict) else {}
    logger.error("%s: erro do emissor %s (codigo %s)", origem, type(exc).__name__,
                 erro.get("codigo", "?"))
    if isinstance(exc, EmissorValidationError) and erro.get("mensagem"):
        return Response({"detail": str(erro["mensagem"])}, status=status.HTTP_400_BAD_REQUEST)
    return Response(
        {"detail": "Erro na comunicação com o serviço fiscal."},
        status=status.HTTP_400_BAD_REQUEST,
    )



class NfeEmitView(APIView):
    """Emite NF-e de produto a partir de uma OS.

    Body: {"service_order_id": "uuid", "forma_pagamento": "01"}
    Retorna: FiscalDocumentSerializer
    RBAC: CONSULTANT+
    """

    permission_classes = [IsAuthenticated, IsConsultantOrAbove]

    @extend_schema(
        request=NfeEmitRequestSerializer,
        responses={200: FiscalDocumentSerializer, 400: DetailResponseSerializer},
    )
    def post(self, request: Request) -> Response:
        from apps.fiscal.exceptions import (
            FiscalDocumentAlreadyAuthorized,
            NfeBuilderError,
        )
        from apps.fiscal.services.fiscal_service import FiscalService
        from apps.service_orders.models import ServiceOrder

        service_order_id = request.data.get("service_order_id")
        if not service_order_id:
            return Response(
                {"detail": "service_order_id obrigatório."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            order = ServiceOrder.objects.get(pk=service_order_id, is_active=True)
        except ServiceOrder.DoesNotExist:
            return Response({"detail": "OS não encontrada."}, status=status.HTTP_404_NOT_FOUND)

        forma_pagamento = request.data.get("forma_pagamento", "01")

        try:
            doc = FiscalService.emit_nfe(order, forma_pagamento=forma_pagamento)
        except FiscalDocumentAlreadyAuthorized:
            return Response(
                {"detail": "OS já possui NF-e autorizada."},
                status=status.HTTP_409_CONFLICT,
            )
        except NfeBuilderError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as exc:
            from apps.fiscal.exceptions import EmissorError, FiscalValidationError
            if isinstance(exc, FiscalValidationError):
                return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
            if isinstance(exc, EmissorError):
                return _resposta_erro_emissor("NfeEmitView", exc)
            logger.error("NfeEmitView: erro ao emitir NF-e para OS %s: %s", service_order_id, exc)
            return Response(
                {"detail": "Erro ao emitir NF-e."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        return Response(FiscalDocumentSerializer(doc).data, status=status.HTTP_201_CREATED)


class NfeEmitManualView(APIView):
    """Emite NF-e de produto manual (ad-hoc, sem OS vinculada).

    RBAC: ADMIN+
    """

    permission_classes = [IsAuthenticated, IsAdminOrAbove]

    @extend_schema(
        request=ManualNfeInputSerializer,
        responses={200: FiscalDocumentSerializer, 400: DetailResponseSerializer},
    )
    def post(self, request: Request) -> Response:
        from apps.fiscal.exceptions import FiscalValidationError, NfeBuilderError
        from apps.fiscal.serializers import ManualNfeInputSerializer
        from apps.fiscal.services.fiscal_service import FiscalService

        ser = ManualNfeInputSerializer(data=request.data)
        if not ser.is_valid():
            return Response(ser.errors, status=status.HTTP_400_BAD_REQUEST)

        try:
            doc = FiscalService.emit_manual_nfe(ser.validated_data, user=request.user)
        except (NfeBuilderError, FiscalValidationError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as exc:
            from apps.fiscal.exceptions import EmissorError
            if isinstance(exc, EmissorError):
                logger.error("NfeEmitManualView: erro do emissor: %s", exc)
                return Response({"detail": "Erro na comunicação com o serviço fiscal."}, status=status.HTTP_502_BAD_GATEWAY)
            logger.error("NfeEmitManualView: erro ao emitir NF-e manual: %s", exc)
            return Response(
                {"detail": "Erro ao emitir NF-e manual."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        return Response(FiscalDocumentSerializer(doc).data, status=status.HTTP_201_CREATED)


# ─── NFC-e: Cupom Fiscal Eletrônico ──────────────────────────────────────────


class NfceEmitView(APIView):
    """Emite NFC-e (cupom fiscal) para venda ao consumidor final.

    POST /api/v1/fiscal/nfce/emit/
    Body: {
        "itens": [{"descricao": "...", "ncm": "12345678", "quantidade": 1, "valor_unitario": 50.00}],
        "forma_pagamento": "01",
        "cpf_destinatario": "",
        "nome_destinatario": "",
        "observacoes": ""
    }
    RBAC: CONSULTANT+
    """

    permission_classes = [IsAuthenticated, IsConsultantOrAbove]

    @extend_schema(
        request=NfceEmitRequestSerializer,
        responses={200: FiscalDocumentSerializer, 400: DetailResponseSerializer},
    )
    def post(self, request: Request) -> Response:
        from apps.fiscal.exceptions import EmissorError, FiscalValidationError, NfceBuilderError
        from apps.fiscal.services.fiscal_service import FiscalService

        itens = request.data.get("itens", [])
        if not itens:
            raise ValidationError({"itens": "Informe ao menos 1 item."})

        for i, item in enumerate(itens):
            if not item.get("descricao"):
                raise ValidationError({f"itens[{i}].descricao": "Descrição obrigatória."})
            ncm = str(item.get("ncm", "")).replace(".", "")
            if not ncm or len(ncm) < 8:
                raise ValidationError({f"itens[{i}].ncm": "NCM deve ter 8 dígitos."})

        try:
            doc = FiscalService.emit_manual_nfce(request.data, user=request.user)
        except (NfceBuilderError, FiscalValidationError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except EmissorError as exc:
            return _resposta_erro_emissor("NfceEmitView", exc)
        except Exception as exc:
            logger.error("NfceEmitView: erro ao emitir NFC-e: %s", exc)
            return Response(
                {"detail": "Erro ao emitir NFC-e."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        return Response(FiscalDocumentSerializer(doc).data, status=status.HTTP_201_CREATED)


class FiscalDocumentViewSet(viewsets.ReadOnlyModelViewSet):
    """Lista e detalhe de documentos fiscais.

    DELETE (action cancel): MANAGER+ cancela documento autorizado.
    """

    permission_classes = [IsAuthenticated, IsConsultantOrAbove]

    def get_queryset(self):  # type: ignore[override]
        qs = (
            FiscalDocument.objects.filter(is_active=True)
            .select_related("config", "service_order", "created_by", "destinatario")
            .order_by("-created_at", "-pk")
        )

        os_id = self.request.query_params.get("service_order")
        if os_id:
            qs = qs.filter(service_order_id=os_id)

        doc_type = self.request.query_params.get("document_type")
        if doc_type:
            qs = qs.filter(document_type=doc_type)

        doc_status = self.request.query_params.get("status")
        if doc_status:
            qs = qs.filter(status=doc_status)

        p = self.request.query_params
        if p.get("de") and (de := parse_date(p["de"])):
            qs = qs.filter(created_at__date__gte=de)
        if p.get("ate") and (ate := parse_date(p["ate"])):
            qs = qs.filter(created_at__date__lte=ate)
        if busca := p.get("busca", "").strip():
            qs = qs.filter(
                Q(destinatario_nome__icontains=busca)
                | Q(destinatario__full_name__icontains=busca)
                | Q(number=busca)
                | Q(key=busca)
            )
        return qs

    @extend_schema(responses=TotaisDocumentosSerializer)
    @action(detail=False, methods=["get"], pagination_class=None)
    def totais(self, request: Request) -> Response:
        """Quantidade por status e valor das autorizadas, com os mesmos filtros da lista."""
        dados = self.get_queryset().order_by().aggregate(
            pending=Count("pk", filter=Q(status="pending")),
            authorized=Count("pk", filter=Q(status="authorized")),
            rejected=Count("pk", filter=Q(status="rejected")),
            cancelled=Count("pk", filter=Q(status="cancelled")),
            valor_autorizado=Sum("total_value", filter=Q(status="authorized"), default=0),
        )
        return Response(TotaisDocumentosSerializer(dados).data)

    def get_serializer_class(self):  # type: ignore[override]
        if self.action == "retrieve":
            return FiscalDocumentSerializer
        return FiscalDocumentListSerializer

    @action(
        detail=True,
        methods=["post"],
        url_path="send-email",
        permission_classes=[IsAuthenticated, IsConsultantOrAbove],
    )
    def send_email(self, request: Request, pk: str | None = None) -> Response:
        """POST /api/v1/fiscal/documents/{pk}/send-email/

        Body: { "emails": ["addr@example.com", ...] }
        Max 10 emails.
        """
        doc = self.get_object()
        emails = request.data.get("emails", [])
        if not emails or not isinstance(emails, list):
            raise ValidationError({"emails": "Informe ao menos um email."})
        if len(emails) > 10:
            raise ValidationError({"emails": "Máximo 10 emails por envio."})
        if doc.status != "authorized":
            raise ValidationError({"detail": "Só é possível enviar documentos autorizados."})
        if doc.importada:
            raise ValidationError({"detail": "Nota emitida fora do ERP: baixe o PDF e envie."})

        from django.core.exceptions import ValidationError as DjangoValidationError
        from django.core.validators import validate_email

        for addr in emails:
            try:
                validate_email(addr)
            except (DjangoValidationError, TypeError):
                raise ValidationError({"emails": "Há um email inválido na lista."})

        return self._enviar_email_proprio(doc, emails)

    @staticmethod
    def _enviar_email_proprio(doc: FiscalDocument, emails: list[str]) -> Response:
        """Envia a NFS-e, NF-e ou NFC-e por e-mail com XML e PDF anexados do storage."""
        from django.core.files.storage import default_storage
        from django.core.mail import EmailMessage
        from django.utils import timezone

        razao = " ".join((doc.config.razao_social if doc.config else "").split())
        tipo = {"nfe": "NF-e", "nfce": "NFC-e"}.get(doc.document_type, "NFS-e")
        msg = EmailMessage(
            subject=f"{tipo} {doc.number} — {razao}",
            body=f"Segue em anexo a {tipo} {doc.number} emitida por {razao}.",
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=emails,
        )
        anexos = [(doc.caminho_xml, "application/xml", "xml"), (doc.caminho_pdf, "application/pdf", "pdf")]
        for caminho, mimetype, ext in anexos:
            if not _caminho_proprio_valido(caminho) or not default_storage.exists(caminho):
                continue
            with default_storage.open(caminho, "rb") as fh:
                nome = f"{doc.document_type}-{doc.number or doc.pk}.{ext}"
                msg.attach(nome, fh.read(), mimetype)
        if not msg.attachments:
            raise ValidationError({"detail": "Documento sem arquivos para enviar."})
        try:
            msg.send(fail_silently=False)
        except Exception as exc:
            logger.error("send_email proprio: falha no envio do doc %s: %s", doc.pk, type(exc).__name__)
            return Response({"detail": "Erro ao enviar email."}, status=status.HTTP_502_BAD_GATEWAY)

        FiscalEvent.objects.create(
            document=doc,
            event_type="CONSULT",
            triggered_by="USER",
            payload={"emails": emails},
            response={},
            http_status=200,
            duration_ms=0,
        )
        doc.email_sent_at = timezone.now()
        doc.save(update_fields=["email_sent_at"])
        return Response({"status": "ok", "emails": emails})

    def destroy(self, request: Request, *args, **kwargs) -> Response:  # type: ignore[override]
        """Cancela documento fiscal autorizado (MANAGER+)."""
        if not IsManagerOrAbove().has_permission(request, self):
            return Response(status=status.HTTP_403_FORBIDDEN)

        from apps.fiscal.exceptions import (
            EmissorError,
            FiscalInvalidStatus,
            FiscalValidationError,
        )
        from apps.fiscal.services.fiscal_service import FiscalService

        doc = self.get_object()
        justificativa = request.data.get("justificativa", "")

        try:
            doc = FiscalService.cancel(doc, justificativa)
        except FiscalInvalidStatus as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except FiscalValidationError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except EmissorError as exc:
            logger.error("destroy: erro do emissor ao cancelar doc %s: %s", doc.pk, type(exc).__name__)
            return Response(
                {"detail": "Sem resposta da Receita/SEFAZ. Tente novamente."},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        except Exception as exc:
            logger.error("FiscalDocumentViewSet.destroy: erro ao cancelar doc %s: %s", doc.pk, exc)
            return Response(
                {"detail": "Erro ao cancelar documento."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        return Response(FiscalDocumentSerializer(doc).data)

    @action(
        detail=True,
        methods=["post"],
        url_path="cce",
        permission_classes=[IsAuthenticated, IsManagerOrAbove],
    )
    def carta_correcao(self, request: Request, pk: str | None = None) -> Response:
        """POST /api/v1/fiscal/documents/{pk}/cce/

        Body: { "correcao": "texto 15-1000 chars" }
        """
        doc = self.get_object()
        correcao = request.data.get("correcao", "")
        if not correcao or len(correcao) < 15 or len(correcao) > 1000:
            raise ValidationError({"correcao": "Texto deve ter entre 15 e 1000 caracteres."})
        if doc.status != "authorized":
            raise ValidationError({"detail": "Só é possível emitir CCe para NF-e autorizadas."})
        if doc.document_type != "nfe":
            raise ValidationError({"detail": "CCe só é permitida para NF-e (não NFS-e/NFC-e)."})
        if doc.cce_count >= 20:
            raise ValidationError({"detail": "Limite de 20 Cartas de Correção atingido."})

        from apps.fiscal.exceptions import EmissorError, FiscalValidationError
        from apps.fiscal.services.fiscal_service import FiscalService

        try:
            result = FiscalService.carta_correcao(doc, correcao)
        except FiscalValidationError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except EmissorError as exc:
            logger.error(
                "carta_correcao: erro do emissor no doc %s: %s", doc.pk, type(exc).__name__
            )
            return Response(
                {"detail": "Sem resposta da SEFAZ. Tente novamente."},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        return Response(result, status=status.HTTP_200_OK)


PREFIXO_ARQUIVO_PROPRIO = "fiscal-proprio/"


def _caminho_proprio_valido(path: str) -> bool:
    """True se o caminho é de arquivo da emissão própria e não escapa do prefixo."""
    return bool(path) and path.startswith(PREFIXO_ARQUIVO_PROPRIO) and ".." not in path


class FiscalFileProxyView(APIView):
    """Serve o PDF/XML do documento a partir do storage.

    GET /fiscal/documents/{pk}/file/pdf/
    GET /fiscal/documents/{pk}/file/xml/
    """

    permission_classes = [IsAuthenticated, IsConsultantOrAbove]

    @extend_schema(exclude=True)
    def get(self, request: Request, pk: str, file_type: str) -> Response:
        if file_type not in ("pdf", "xml"):
            return Response({"detail": "file_type deve ser 'pdf' ou 'xml'."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            doc = FiscalDocument.objects.get(pk=pk, is_active=True)
        except FiscalDocument.DoesNotExist:
            return Response({"detail": "Documento não encontrado."}, status=status.HTTP_404_NOT_FOUND)

        if doc.importada and file_type == "pdf":
            return self._danfse_importada(doc)

        path = doc.caminho_pdf if file_type == "pdf" else doc.caminho_xml
        if not path:
            return Response({"detail": f"Documento sem {file_type.upper()} disponível."}, status=status.HTTP_404_NOT_FOUND)

        return self._servir_proprio(doc, path, file_type)

    @staticmethod
    def _danfse_importada(doc: FiscalDocument) -> Response | HttpResponse:
        """DANFSe gerado na hora a partir do XML da nota importada."""
        situacao = "autorizada"
        if doc.status == FiscalDocument.Status.CANCELLED:
            situacao = "substituida" if doc.substituida_por_id else "cancelada"
        try:
            with default_storage.open(doc.caminho_xml, "rb") as fh:
                pdf = gerar_danfse_pdf(fh.read(), situacao=situacao)
        except Exception as exc:  # noqa: BLE001 - XML de outro emissor ou storage fora
            logger.error("NFS-e importada %s: PDF falhou: %s", doc.pk, type(exc).__name__)
            return Response(
                {"detail": "Não foi possível gerar o PDF."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
        resp = HttpResponse(pdf, content_type="application/pdf")
        resp["Content-Disposition"] = f'inline; filename="nfse-{doc.number}.pdf"'
        return resp

    @staticmethod
    def _servir_proprio(doc: FiscalDocument, path: str, file_type: str):  # type: ignore[no-untyped-def]
        """Serve o arquivo do documento a partir do ``default_storage``."""
        from django.core.files.storage import default_storage
        from django.http import HttpResponse

        nao_achou = Response({"detail": "Arquivo não encontrado."}, status=status.HTTP_404_NOT_FOUND)
        if not _caminho_proprio_valido(path):
            return nao_achou
        try:
            if not default_storage.exists(path):
                return nao_achou
            with default_storage.open(path, "rb") as fh:
                conteudo = fh.read()
        except Exception as exc:
            logger.error("FiscalFileProxyView: storage falhou para doc %s: %s", doc.pk, type(exc).__name__)
            return nao_achou
        content_type = "application/pdf" if file_type == "pdf" else "application/xml"
        resp = HttpResponse(conteudo, content_type=content_type)
        nome = doc.number or doc.key or str(doc.pk)
        resp["Content-Disposition"] = f'inline; filename="{doc.document_type}-{nome}.{file_type}"'
        return resp


# ─── S3-T3: Inutilização de Numeração NF-e ──────────────────────────────────


class NfeInutilizacaoView(APIView):
    """POST /api/v1/fiscal/nfe/inutilizacao/
    Body: { "serie": 1, "numero_inicial": 10, "numero_final": 15, "justificativa": "texto 15+ chars" }
    """
    permission_classes = [IsAuthenticated, IsAdminOrAbove]

    @extend_schema(
        request=NfeInutilizacaoRequestSerializer,
        responses={200: DetailResponseSerializer, 400: DetailResponseSerializer},
    )
    def post(self, request: Request) -> Response:
        from apps.fiscal.exceptions import EmissorError, FiscalValidationError
        from apps.fiscal.services.fiscal_service import FiscalService

        ser = NfeInutilizacaoRequestSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        dados = ser.validated_data
        if dados["numero_final"] < dados["numero_inicial"]:
            raise ValidationError({"detail": "numero_final deve ser >= numero_inicial."})

        try:
            resultado = FiscalService.inutilizar(
                FiscalService.get_config(),
                dados["modelo"],
                str(dados["serie"]),
                dados["numero_inicial"],
                dados["numero_final"],
                dados["justificativa"],
            )
        except FiscalValidationError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except EmissorError as exc:
            logger.error("NfeInutilizacaoView: erro do emissor: %s", type(exc).__name__)
            return Response(
                {"detail": "Sem resposta da SEFAZ. Tente novamente."},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        return Response(resultado, status=status.HTTP_200_OK)


class DanfePreviewView(APIView):
    """POST /api/v1/fiscal/nfe/danfe-preview/

    Body: payload da NF-e (mesmo formato do ``NFeBuilder``). Devolve o PDF do DANFE sem
    enviar à SEFAZ (sem protocolo, marca "SEM VALOR FISCAL").
    """

    permission_classes = [IsAuthenticated, IsConsultantOrAbove]

    @extend_schema(exclude=True)
    def post(self, request: Request) -> Response | HttpResponse:
        from apps.fiscal.exceptions import FiscalValidationError
        from apps.fiscal.services.fiscal_service import FiscalService

        payload = request.data
        if not payload or not isinstance(payload, dict):
            raise ValidationError({"detail": "Payload NF-e é obrigatório."})
        try:
            pdf = FiscalService.previa_danfe(dict(payload))
        except FiscalValidationError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        resp = HttpResponse(pdf, content_type="application/pdf")
        resp["Content-Disposition"] = 'inline; filename="danfe-previa.pdf"'
        return resp


class NfeInutilizacaoListView(APIView):
    """GET /api/v1/fiscal/nfe/inutilizacoes/"""
    permission_classes = [IsAuthenticated, IsConsultantOrAbove]

    @extend_schema(responses={200: NfeInutilizacaoResponseSerializer(many=True)})
    def get(self, request: Request) -> Response:
        events = FiscalEvent.objects.filter(
            event_type="INUTILIZACAO",
            http_status__in=[200, 201],
        ).order_by("-created_at").values(
            "id", "payload", "created_at", response_data=F("response"),
        )[:50]
        return Response(list(events))


# ─── S6-T3: Resumo Fiscal Mensal ─────────────────────────────────────────────


class ResumoFiscalView(APIView):
    """Resumo fiscal mensal — totais de impostos e documentos emitidos.

    GET /api/v1/fiscal/resumo-mensal/?year=2026&month=5
    RBAC: MANAGER+
    """

    permission_classes = [IsAuthenticated, IsManagerOrAbove]

    @extend_schema(responses={200: ResumoFiscalResponseSerializer})
    def get(self, request: Request) -> Response:
        """Retorna resumo fiscal para o mes/ano informados.

        Query params:
            year (opcional): ano (default: ano corrente)
            month (opcional): mes 1-12 (default: mes corrente)
        """
        from datetime import date

        from apps.fiscal.services.resumo_fiscal import ResumoFiscalService

        year = int(request.query_params.get("year", date.today().year))
        month = int(request.query_params.get("month", date.today().month))
        data = ResumoFiscalService.get_monthly_summary(year, month)
        return Response(data)


class CertificadoDigitalViewSet(PermissionsByActionMixin, viewsets.GenericViewSet):
    """Certificados A1 por empresa. Escrita ADMIN+, leitura MANAGER+."""

    write_permission = IsAdminOrAbove
    read_permission = IsManagerOrAbove
    http_method_names = ["get", "post"]
    serializer_class = CertificadoDigitalSerializer

    def get_queryset(self):  # type: ignore[no-untyped-def]
        return CertificadoDigital.objects.filter(ativo=True).order_by("empresa__nome_fantasia")

    def list(self, request: Request) -> Response:
        """Lista os certificados ativos (sem segredos)."""
        return Response(self.get_serializer(self.get_queryset(), many=True).data)

    def create(self, request: Request) -> Response:
        """Recebe o .pfx e a senha, valida e grava como o certificado ativo da empresa."""
        from apps.pricing_profile.models import Empresa

        entrada = CertificadoUploadSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        dados = entrada.validated_data
        empresa = Empresa.objects.filter(pk=dados["empresa_id"], is_active=True).first()
        if empresa is None:
            raise ValidationError({"empresa_id": ["Empresa não encontrada."]})
        try:
            cert = salvar_certificado(empresa, dados["arquivo"].read(), dados["senha"])
        except CertificadoInvalido as exc:
            return Response({"arquivo": [str(exc)]}, status=status.HTTP_400_BAD_REQUEST)
        return Response(CertificadoDigitalSerializer(cert).data, status=status.HTTP_201_CREATED)


# ─── Notas recebidas (manifesto) ─────────────────────────────────────────────


class NotaRecebidaViewSet(PermissionsByActionMixin, viewsets.ReadOnlyModelViewSet):
    """Notas emitidas contra os CNPJs do grupo: lista, estado, sincronização, manifestação.

    Leitura (lista, estado, xml, pdf): CONSULTANT+. Sincronizar e manifestar: MANAGER+.
    Gerar financeiro: CONSULTANT+, como criar conta a pagar.
    """

    serializer_class = NotaRecebidaSerializer
    write_actions = ("sincronizar", "manifestar")

    def get_queryset(self):  # type: ignore[override]
        qs = (
            NotaRecebida.objects.filter(is_active=True)
            .prefetch_related("eventos", "contas_a_pagar")
            .order_by("-data_emissao", "-pk")
        )
        p = self.request.query_params
        for campo in ("empresa_cnpj", "tipo", "manifestacao", "situacao"):
            if p.get(campo):
                qs = qs.filter(**{campo: p[campo]})
        if p.get("de") and (de := parse_date(p["de"])):
            qs = qs.filter(data_emissao__date__gte=de)
        if p.get("ate") and (ate := parse_date(p["ate"])):
            qs = qs.filter(data_emissao__date__lte=ate)
        if busca := p.get("busca", "").strip():
            filtro = Q(emitente_nome__icontains=busca) | Q(numero=busca)
            if digitos := "".join(c for c in busca if c.isdigit()):
                filtro |= Q(emitente_cnpj__contains=digitos) | Q(chave__contains=digitos)
            qs = qs.filter(filtro)
        return qs

    @extend_schema(responses=EstadoDistribuicaoSerializer(many=True))
    @action(detail=False, methods=["get"], pagination_class=None)
    def estado(self, request: Request) -> Response:
        """Controle de consulta da Receita por CNPJ/serviço."""
        qs = EstadoDistribuicao.objects.filter(is_active=True).order_by("cnpj", "servico")
        return Response(EstadoDistribuicaoSerializer(qs, many=True).data)

    @extend_schema(
        request=SincronizarNotasRequestSerializer,
        responses={202: DetailResponseSerializer},
    )
    @action(detail=False, methods=["post"])
    def sincronizar(self, request: Request) -> Response:
        """Dispara a consulta à Receita em segundo plano (a tela relê o estado depois)."""
        dados = SincronizarNotasRequestSerializer(data=request.data)
        dados.is_valid(raise_exception=True)
        cnpj = dados.validated_data.get("empresa_cnpj")
        schema = connection.schema_name
        chave = (schema, cnpj or "")
        with _SINCRONIZANDO_LOCK:
            if chave in _SINCRONIZANDO:
                return Response(
                    {"detail": "Sincronização já em andamento."}, status=status.HTTP_202_ACCEPTED
                )
            _SINCRONIZANDO.add(chave)

        def rodar() -> None:
            from django_tenants.utils import schema_context

            try:
                with schema_context(schema):
                    sincronizar_empresas(cnpj)
            except Exception:  # noqa: BLE001 - thread solta: só registra
                logger.exception("Sincronização manual de notas recebidas falhou")
            finally:
                with _SINCRONIZANDO_LOCK:
                    _SINCRONIZANDO.discard(chave)
                connection.close()

        threading.Thread(target=rodar, daemon=True).start()
        return Response({"detail": "Sincronização iniciada."}, status=status.HTTP_202_ACCEPTED)

    @extend_schema(
        request=ManifestarNotaRequestSerializer,
        responses={200: NotaRecebidaSerializer, 400: DetailResponseSerializer, 422: DetailResponseSerializer},
    )
    @action(detail=True, methods=["post"])
    def manifestar(self, request: Request, pk: str | None = None) -> Response:
        """Manifestação do destinatário (sempre em nome do usuário logado)."""
        nota = self.get_object()
        dados = ManifestarNotaRequestSerializer(data=request.data)
        dados.is_valid(raise_exception=True)
        # Manifestar não exige emissor: basta o certificado do CNPJ (sem ele, 400 abaixo)
        config = FiscalConfigModel(cnpj=nota.empresa_cnpj, environment=nota.ambiente)
        try:
            resultado = manifestar(
                config,
                [nota],
                dados.validated_data["evento"],
                usuario=request.user,
                justificativa=dados.validated_data.get("justificativa", ""),
            )[0]
        except (ManifestacaoRecusada, CertificadoInvalido) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        if not resultado.ok:
            return Response(
                {"detail": resultado.mensagem, "cstat": resultado.cstat},
                status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )
        nota.refresh_from_db()
        return Response(NotaRecebidaSerializer(nota).data)

    @extend_schema(
        methods=["GET"],
        responses={200: PropostaFinanceiraSerializer, 400: DetailResponseSerializer},
    )
    @extend_schema(
        methods=["POST"],
        request=GerarFinanceiroRequestSerializer,
        responses={201: NotaRecebidaSerializer, 400: DetailResponseSerializer},
    )
    @action(detail=True, methods=["get", "post"])
    def financeiro(self, request: Request, pk: str | None = None) -> Response:
        """Contas a pagar da nota: GET propõe as parcelas do XML; POST gera."""
        from apps.accounts_payable.da_nota import (
            contas_parecidas,
            gerar_contas,
            parcelas_da_nota,
            validar_geracao,
        )

        nota, conteudo = self._xml()
        if conteudo is None:
            return Response(
                {"detail": "XML completo ainda não recebido."}, status=status.HTTP_404_NOT_FOUND
            )
        try:
            ler = ler_proc_nfe if nota.tipo == NotaRecebida.Tipo.NFE else ler_nfse
            dados = ler(conteudo)
            if request.method == "GET":
                validar_geracao(nota, dados)
                proposta = {
                    "parcelas": parcelas_da_nota(dados),
                    "parecidas": contas_parecidas(nota, dados)[:5],
                }
                return Response(PropostaFinanceiraSerializer(proposta).data)
            pedido = GerarFinanceiroRequestSerializer(data=request.data)
            pedido.is_valid(raise_exception=True)
            gerar_contas(
                nota,
                dados,
                vencimentos=pedido.validated_data["vencimentos"],
                category_id=pedido.validated_data.get("category_id"),
                user=request.user,
            )
        except DocumentoIlegivel:
            return Response(
                {"detail": "Não foi possível ler o XML da nota."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages[0]}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            NotaRecebidaSerializer(self.get_object()).data, status=status.HTTP_201_CREATED
        )

    def _xml(self) -> tuple[NotaRecebida, bytes | None]:
        nota = self.get_object()
        if not _caminho_proprio_valido(nota.caminho_xml):
            return nota, None
        try:
            with default_storage.open(nota.caminho_xml, "rb") as fh:
                return nota, fh.read()
        except Exception as exc:  # noqa: BLE001 - arquivo sumiu do storage: trata como ausente
            logger.error("Nota recebida %s: storage falhou: %s", nota.pk, type(exc).__name__)
            return nota, None

    @extend_schema(exclude=True)
    @action(detail=True, methods=["get"])
    def xml(self, request: Request, pk: str | None = None) -> Response | HttpResponse:
        """XML completo da nota, como recebido."""
        nota, conteudo = self._xml()
        if conteudo is None:
            return Response(
                {"detail": "XML completo ainda não recebido."}, status=status.HTTP_404_NOT_FOUND
            )
        resp = HttpResponse(conteudo, content_type="application/xml")
        resp["Content-Disposition"] = f'attachment; filename="{nota.chave}.xml"'
        return resp

    @extend_schema(exclude=True)
    @action(detail=True, methods=["get"])
    def pdf(self, request: Request, pk: str | None = None) -> Response | HttpResponse:
        """DANFE (NF-e) ou DANFSe (NFS-e) gerado na hora, sem a logo da DS Car."""
        nota, conteudo = self._xml()
        if conteudo is None:
            return Response(
                {"detail": "XML completo ainda não recebido."}, status=status.HTTP_404_NOT_FOUND
            )
        try:
            if nota.tipo == NotaRecebida.Tipo.NFE:
                cancelada = nota.situacao == NotaRecebida.Situacao.CANCELADA
                pdf = gerar_danfe_pdf(conteudo, cancelada=cancelada, logo=False)
            else:
                pdf = gerar_danfse_pdf(conteudo, situacao=nota.situacao, logo=False)
        except Exception as exc:  # noqa: BLE001 - XML de terceiro pode ser qualquer coisa
            logger.error("Nota recebida %s: PDF falhou: %s", nota.pk, type(exc).__name__)
            return Response(
                {"detail": "Não foi possível gerar o PDF."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
        resp = HttpResponse(pdf, content_type="application/pdf")
        resp["Content-Disposition"] = f'inline; filename="{nota.chave}.pdf"'
        return resp
