"""
Paddock Solutions — Purchasing — Views
"""
import base64
import datetime
import logging
import re
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.core.cache import cache
from django.db import connection
from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import mixins, status, viewsets
from drf_spectacular.utils import extend_schema
from rest_framework import serializers as drf_serializers
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView


class _DetailSerializer(drf_serializers.Serializer):
    detail = drf_serializers.CharField()


class _RegistrarRecebimentoRequestSerializer(drf_serializers.Serializer):
    nivel_id = drf_serializers.UUIDField()
    valor_nf = drf_serializers.DecimalField(max_digits=14, decimal_places=2)
    destino = drf_serializers.ChoiceField(
        choices=["os_direta", "estoque_geral"], required=False, default="estoque_geral"
    )
    nfe_entrada_id = drf_serializers.UUIDField(required=False)
    numero_serie = drf_serializers.CharField(required=False)


class _RecebimentoResponseSerializer(drf_serializers.Serializer):
    """Retorno {item_id, unidade_fisica_id, codigo_barras}."""

    item_id = drf_serializers.UUIDField()
    unidade_fisica_id = drf_serializers.UUIDField()
    codigo_barras = drf_serializers.CharField()


class _DashboardComprasResponseSerializer(drf_serializers.Serializer):
    """Snapshot do dashboard: totais + counts."""

    ocs_rascunho = drf_serializers.IntegerField()
    ocs_pendentes_aprovacao = drf_serializers.IntegerField()
    ocs_aprovadas = drf_serializers.IntegerField()
    total_pedidos_abertos = drf_serializers.IntegerField()
    valor_total_ocs_mes = drf_serializers.DecimalField(max_digits=14, decimal_places=2)

from apps.authentication.permissions import (
    HasTenantPermission,
    IsConsultantOrAbove,
    IsManagerOrAbove,
    IsStorekeeperOrAbove,
)
from apps.purchasing.models import AprovacaoCotacao, CondicaoPagamento, CotacaoLog, ItemOrdemCompra, OrdemCompra, PedidoCompra, PrazoEntrega, RespostaCotacao
from apps.purchasing.serializers import (
    AdicionarItemOCInputSerializer,
    AprovacaoCotacaoSerializer,
    CondicaoPagamentoSerializer,
    CotacaoLogSerializer,
    DashboardComprasSerializer,
    ItemOrdemCompraSerializer,
    OrdemCompraDetailSerializer,
    OrdemCompraListSerializer,
    PedidoCompraSerializer,
    PrazoEntregaSerializer,
    RespostaCotacaoSerializer,
)
from apps.purchasing.services import OrdemCompraService, PedidoCompraService

logger = logging.getLogger(__name__)


class PrazoEntregaViewSet(mixins.ListModelMixin, mixins.CreateModelMixin, viewsets.GenericViewSet):
    """GET lista opções de prazo de entrega, POST cria nova opção custom."""

    serializer_class = PrazoEntregaSerializer
    permission_classes = [IsAuthenticated, IsConsultantOrAbove]

    def get_queryset(self):  # type: ignore[override]
        return PrazoEntrega.objects.filter(is_active=True)


class CondicaoPagamentoViewSet(mixins.ListModelMixin, mixins.CreateModelMixin, viewsets.GenericViewSet):
    """GET lista opções de condição de pagamento, POST cria nova opção custom."""

    serializer_class = CondicaoPagamentoSerializer
    permission_classes = [IsAuthenticated, IsConsultantOrAbove]

    def get_queryset(self):  # type: ignore[override]
        return CondicaoPagamento.objects.filter(is_active=True)


class PedidoCompraViewSet(viewsets.ReadOnlyModelViewSet):
    """Pedidos de compra — leitura + acoes de fluxo."""

    serializer_class = PedidoCompraSerializer

    def get_permissions(self) -> list:  # type: ignore[override]
        """RBAC: compras.view for read, compras.create for flow actions."""
        if self.action in ("iniciar_cotacao", "cancelar"):
            return [IsAuthenticated(), HasTenantPermission("compras.create")]
        return [IsAuthenticated(), HasTenantPermission("compras.view")]

    def get_queryset(self):  # type: ignore[override]
        qs = PedidoCompra.objects.filter(is_active=True).select_related(
            "service_order", "service_order__insurer", "service_order_part", "solicitado_por",
        )
        # Filtros opcionais
        status_filter = self.request.query_params.get("status")
        if status_filter:
            statuses = [s.strip() for s in status_filter.split(",")]
            qs = qs.filter(status__in=statuses)
        so_filter = self.request.query_params.get("service_order")
        if so_filter:
            qs = qs.filter(service_order_id=so_filter)
        return qs

    @action(detail=True, methods=["post"], url_path="iniciar-cotacao")
    def iniciar_cotacao(self, request: Request, pk: str = None) -> Response:
        """Mover pedido para status em_cotacao."""
        try:
            pedido = PedidoCompraService.iniciar_cotacao(
                pedido_id=pk, user_id=request.user.pk,
            )
            return Response(
                PedidoCompraSerializer(pedido).data, status=status.HTTP_200_OK,
            )
        except PedidoCompra.DoesNotExist:
            return Response(
                {"detail": "Pedido de compra nao encontrado."},
                status=status.HTTP_404_NOT_FOUND,
            )
        except Exception:
            logger.exception("Erro ao iniciar cotacao do pedido %s", pk)
            return Response(
                {"detail": "Erro interno ao processar requisicao."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    @action(detail=True, methods=["post"], url_path="cancelar")
    def cancelar(self, request: Request, pk: str = None) -> Response:
        """Cancelar pedido de compra."""
        motivo = request.data.get("motivo", "")
        try:
            PedidoCompraService.cancelar(
                pedido_id=pk, user_id=request.user.pk, motivo=motivo,
            )
            return Response(status=status.HTTP_204_NO_CONTENT)
        except PedidoCompra.DoesNotExist:
            return Response(
                {"detail": "Pedido de compra nao encontrado."},
                status=status.HTTP_404_NOT_FOUND,
            )
        except Exception:
            logger.exception("Erro ao cancelar pedido %s", pk)
            return Response(
                {"detail": "Erro interno ao processar requisicao."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class OrdemCompraViewSet(viewsets.ModelViewSet):
    """Ordens de compra — CRUD + acoes de fluxo."""

    def get_permissions(self) -> list:  # type: ignore[override]
        """RBAC: compras.create for write, compras.approve for approval actions."""
        if self.action in ("create", "update", "partial_update", "destroy"):
            return [IsAuthenticated(), HasTenantPermission("compras.create")]
        if self.action in ("aprovar", "rejeitar"):
            return [IsAuthenticated(), HasTenantPermission("compras.approve")]
        if self.action in ("enviar", "receber_item", "adicionar_item"):
            return [IsAuthenticated(), HasTenantPermission("compras.create")]
        return [IsAuthenticated(), HasTenantPermission("compras.view")]

    def get_serializer_class(self):  # type: ignore[override]
        if self.action == "retrieve":
            return OrdemCompraDetailSerializer
        return OrdemCompraListSerializer

    def get_queryset(self):  # type: ignore[override]
        qs = OrdemCompra.objects.filter(is_active=True).select_related(
            "service_order", "criado_por", "aprovado_por",
        ).annotate(total_itens=Count("itens", filter=Q(itens__is_active=True)))

        status_filter = self.request.query_params.get("status")
        if status_filter:
            statuses = [s.strip() for s in status_filter.split(",")]
            qs = qs.filter(status__in=statuses)
        so_filter = self.request.query_params.get("service_order")
        if so_filter:
            qs = qs.filter(service_order_id=so_filter)
        return qs

    def create(self, request: Request, *args: object, **kwargs: object) -> Response:
        """Cria OC via OrdemCompraService (PC-4: uma por OS)."""
        service_order_id = request.data.get("service_order")
        if not service_order_id:
            return Response(
                {"detail": "Campo service_order e obrigatorio."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            oc = OrdemCompraService.criar_oc(
                service_order_id=service_order_id, user_id=request.user.pk,
            )
            serializer = OrdemCompraListSerializer(oc)
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        except ValueError as e:
            logger.warning("Erro ao criar OC: %s", e)
            return Response(
                {"detail": "Nao foi possivel criar a ordem de compra."},
                status=status.HTTP_409_CONFLICT,
            )
        except Exception:
            logger.exception("Erro ao criar OC para OS %s", service_order_id)
            return Response(
                {"detail": "Erro interno ao processar requisicao."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    @action(detail=True, methods=["post"], url_path="enviar")
    def enviar(self, request: Request, pk: str = None) -> Response:
        """Enviar OC para aprovacao."""
        try:
            oc = OrdemCompraService.enviar_para_aprovacao(
                oc_id=pk, user_id=request.user.pk,
            )
            return Response(
                OrdemCompraListSerializer(oc).data, status=status.HTTP_200_OK,
            )
        except OrdemCompra.DoesNotExist:
            return Response(
                {"detail": "Ordem de compra nao encontrada."},
                status=status.HTTP_404_NOT_FOUND,
            )
        except ValueError:
            return Response(
                {"detail": "OC sem itens nao pode ser enviada para aprovacao."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception:
            logger.exception("Erro ao enviar OC %s para aprovacao", pk)
            return Response(
                {"detail": "Erro interno ao processar requisicao."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    @action(detail=True, methods=["post"], url_path="aprovar")
    def aprovar(self, request: Request, pk: str = None) -> Response:
        """Aprovar OC (MANAGER+)."""
        try:
            oc = OrdemCompraService.aprovar(oc_id=pk, user_id=request.user.pk)
            return Response(
                OrdemCompraListSerializer(oc).data, status=status.HTTP_200_OK,
            )
        except OrdemCompra.DoesNotExist:
            return Response(
                {"detail": "Ordem de compra nao encontrada."},
                status=status.HTTP_404_NOT_FOUND,
            )
        except ValueError:
            return Response(
                {"detail": "OC nao esta pendente de aprovacao."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception:
            logger.exception("Erro ao aprovar OC %s", pk)
            return Response(
                {"detail": "Erro interno ao processar requisicao."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    @action(detail=True, methods=["post"], url_path="rejeitar")
    def rejeitar(self, request: Request, pk: str = None) -> Response:
        """Rejeitar OC (MANAGER+) com motivo obrigatorio."""
        motivo = request.data.get("motivo", "")
        if not motivo:
            return Response(
                {"detail": "Campo motivo e obrigatorio."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            oc = OrdemCompraService.rejeitar(
                oc_id=pk, user_id=request.user.pk, motivo=motivo,
            )
            return Response(
                OrdemCompraListSerializer(oc).data, status=status.HTTP_200_OK,
            )
        except OrdemCompra.DoesNotExist:
            return Response(
                {"detail": "Ordem de compra nao encontrada."},
                status=status.HTTP_404_NOT_FOUND,
            )
        except Exception:
            logger.exception("Erro ao rejeitar OC %s", pk)
            return Response(
                {"detail": "Erro interno ao processar requisicao."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    @action(detail=True, methods=["post"], url_path=r"itens/(?P<item_id>[^/.]+)/receber")
    def receber_item(self, request: Request, pk: str | None = None, item_id: str | None = None) -> Response:
        """POST /ordens-compra/{oc_id}/itens/{item_id}/receber/

        Body: { "destino": "os_direta" | "estoque_geral", "nfe_entrada_id": "uuid" (optional) }
        """
        oc = self.get_object()
        try:
            item = oc.itens.get(pk=item_id, is_active=True)
        except ItemOrdemCompra.DoesNotExist:
            return Response({"detail": "Item não encontrado."}, status=status.HTTP_404_NOT_FOUND)

        if item.status_entrega == "recebido":
            return Response({"detail": "Item já recebido."}, status=status.HTTP_400_BAD_REQUEST)

        destino = request.data.get("destino", "estoque_geral")
        nfe_id = request.data.get("nfe_entrada_id")

        item.status_entrega = "recebido"
        item.data_recebimento = timezone.now().date()
        item.destino = destino
        if nfe_id:
            item.nfe_entrada_id = nfe_id
        item.save(update_fields=["status_entrega", "data_recebimento", "destino", "nfe_entrada_id", "updated_at"])

        if item.pedido_compra:
            item.pedido_compra.status = PedidoCompra.Status.RECEBIDO
            item.pedido_compra.save(update_fields=["status", "updated_at"])

        all_received = not oc.itens.filter(is_active=True).exclude(status_entrega="recebido").exists()
        if all_received:
            oc.status = OrdemCompra.Status.CONCLUIDA
            oc.save(update_fields=["status", "updated_at"])
        else:
            oc.status = OrdemCompra.Status.PARCIAL_RECEBIDA
            oc.save(update_fields=["status", "updated_at"])

        return Response(ItemOrdemCompraSerializer(item).data)

    @action(detail=True, methods=["get"], url_path="pdf")
    def pdf(self, request: Request, pk: str | None = None) -> HttpResponse:
        """GET /ordens-compra/{id}/pdf/ — gera PDF da OC via WeasyPrint."""
        from apps.documents.pdf_logo import get_logo_black_base64
        from apps.documents.pdf_service import PDFService

        oc = self.get_object()
        itens_qs = oc.itens.filter(is_active=True).select_related(
            "pedido_compra",
        ).order_by("created_at")

        first_item = itens_qs.first()
        fornecedor_nome = first_item.fornecedor_nome if first_item else "—"
        fornecedor_cnpj = first_item.fornecedor_cnpj if first_item else ""
        fornecedor_contato = first_item.fornecedor_contato if first_item else ""
        prazo_entrega = first_item.prazo_entrega if first_item else ""

        tipo_qualidade_labels = {
            "genuina": "Genuina",
            "reposicao": "Reposicao",
            "similar": "Similar",
            "usada": "Usada",
        }

        def _fmt_brl(value: object) -> str:
            try:
                return f"{float(value):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
            except (TypeError, ValueError):
                return "0,00"

        itens_data = [
            {
                "descricao": item.descricao,
                "codigo_referencia": item.codigo_referencia,
                "tipo_qualidade_display": tipo_qualidade_labels.get(item.tipo_qualidade, item.tipo_qualidade),
                "quantidade": item.quantidade,
                "valor_unitario_fmt": _fmt_brl(item.valor_unitario),
                "valor_total_fmt": _fmt_brl(item.valor_total),
            }
            for item in itens_qs
        ]

        # Company info from FiscalConfig
        company_razao_social = "D S CAR CENTRO AUTOMOTIVO LTDA"
        company_cnpj = ""
        company_endereco = "Manaus, AM"
        try:
            from apps.fiscal.models import FiscalConfigModel
            fiscal = FiscalConfigModel.objects.first()
            if fiscal:
                company_razao_social = fiscal.razao_social or company_razao_social
                cnpj_raw = fiscal.cnpj or ""
                if len(cnpj_raw) == 14:
                    company_cnpj = (
                        f"{cnpj_raw[:2]}.{cnpj_raw[2:5]}.{cnpj_raw[5:8]}"
                        f"/{cnpj_raw[8:12]}-{cnpj_raw[12:]}"
                    )
                else:
                    company_cnpj = cnpj_raw
                endereco = fiscal.endereco or {}
                parts = [
                    endereco.get("logradouro", ""),
                    endereco.get("numero", ""),
                    endereco.get("bairro", ""),
                    endereco.get("municipio", "Manaus"),
                    endereco.get("uf", "AM"),
                ]
                company_endereco = ", ".join(p for p in parts if p) or company_endereco
        except Exception:
            logger.debug("FiscalConfig indisponivel para PDF da OC %s", pk)

        # Approver name, role and signature
        aprovado_por_nome = ""
        aprovado_por_cargo = "Responsavel Financeiro"
        assinatura_base64 = ""
        aprovado_em = ""
        if oc.aprovado_por:
            aprovado_por_nome = oc.aprovado_por.get_full_name() or oc.aprovado_por.email
            if oc.aprovado_em:
                local_dt = timezone.localtime(oc.aprovado_em)
                aprovado_em = local_dt.strftime("%d/%m/%Y às %H:%M")
            try:
                from apps.hr.models import Employee
                emp = Employee.objects.filter(
                    user=oc.aprovado_por, status__iexact="active",
                ).first()
                if emp:
                    aprovado_por_cargo = emp.role or aprovado_por_cargo
                    if emp.signature_image:
                        with emp.signature_image.open("rb") as f:
                            b64 = base64.b64encode(f.read()).decode("utf-8")
                            assinatura_base64 = f"data:image/png;base64,{b64}"
            except Exception:
                logger.debug("Assinatura/cargo indisponivel para aprovador da OC %s", pk)

        context = {
            "oc_numero": oc.numero,
            "data_emissao": timezone.localtime(oc.created_at).strftime("%d/%m/%Y"),
            "company_razao_social": company_razao_social,
            "company_cnpj": company_cnpj,
            "company_endereco": company_endereco,
            "fornecedor_nome": fornecedor_nome,
            "fornecedor_cnpj": fornecedor_cnpj,
            "fornecedor_contato": fornecedor_contato,
            "os_number": oc.service_order.number,
            "itens": itens_data,
            "total_fmt": _fmt_brl(oc.valor_total),
            "prazo_entrega": prazo_entrega,
            "condicao_pagamento": "",
            "observacoes": oc.observacoes,
            "logo_base64": get_logo_black_base64(),
            "aprovado_por_nome": aprovado_por_nome,
            "aprovado_por_cargo": aprovado_por_cargo,
            "aprovado_em": aprovado_em,
            "assinatura_base64": assinatura_base64,
        }

        # Payment condition from selected RespostaCotacao
        if first_item and first_item.pedido_compra_id:
            try:
                resp = RespostaCotacao.objects.filter(
                    pedido_compra=first_item.pedido_compra,
                    selecionada=True,
                    is_active=True,
                ).first()
                if resp:
                    context["condicao_pagamento"] = resp.condicoes_pagamento
            except Exception:
                logger.debug("RespostaCotacao indisponivel para OC %s", pk)

        try:
            pdf_bytes = PDFService.render_html("purchasing/ordem_compra_pdf.html", context)
        except Exception:
            logger.exception("Erro ao gerar PDF da OC %s", pk)
            return HttpResponse("Erro ao gerar PDF.", status=500, content_type="text/plain")

        response = HttpResponse(pdf_bytes, content_type="application/pdf")
        response["Content-Disposition"] = f'inline; filename="OC-{oc.numero}.pdf"'
        return response


class AdicionarItemOCView(APIView):
    """POST /ordens-compra/<oc_id>/itens/ — adiciona item a uma OC."""

    permission_classes = [IsAuthenticated, IsStorekeeperOrAbove]

    @extend_schema(
        request=AdicionarItemOCInputSerializer,
        responses={201: ItemOrdemCompraSerializer, 404: _DetailSerializer},
    )
    def post(self, request: Request, oc_id: str) -> Response:
        serializer = AdicionarItemOCInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            item = OrdemCompraService.adicionar_item(
                oc_id=oc_id,
                pedido_compra_id=data.get("pedido_compra_id"),
                fornecedor_id=data.get("fornecedor_id"),
                fornecedor_nome=data["fornecedor_nome"],
                fornecedor_cnpj=data.get("fornecedor_cnpj", ""),
                fornecedor_contato=data.get("fornecedor_contato", ""),
                descricao=data["descricao"],
                codigo_referencia=data.get("codigo_referencia", ""),
                tipo_qualidade=data["tipo_qualidade"],
                quantidade=data["quantidade"],
                valor_unitario=data["valor_unitario"],
                prazo_entrega=data.get("prazo_entrega", ""),
                observacoes=data.get("observacoes", ""),
            )
            return Response(
                ItemOrdemCompraSerializer(item).data,
                status=status.HTTP_201_CREATED,
            )
        except OrdemCompra.DoesNotExist:
            return Response(
                {"detail": "Ordem de compra nao encontrada."},
                status=status.HTTP_404_NOT_FOUND,
            )
        except Exception:
            logger.exception("Erro ao adicionar item a OC %s", oc_id)
            return Response(
                {"detail": "Erro interno ao processar requisicao."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class RemoverItemOCView(APIView):
    """DELETE /ordens-compra/<oc_id>/itens/<item_id>/ — remove item da OC."""

    permission_classes = [IsAuthenticated, IsStorekeeperOrAbove]

    @extend_schema(responses={204: None, 500: _DetailSerializer})
    def delete(self, request: Request, oc_id: str, item_id: str) -> Response:
        try:
            OrdemCompraService.remover_item(item_id=item_id)
            return Response(status=status.HTTP_204_NO_CONTENT)
        except Exception:
            logger.exception("Erro ao remover item %s da OC %s", item_id, oc_id)
            return Response(
                {"detail": "Erro interno ao processar requisicao."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class RegistrarRecebimentoView(APIView):
    """POST /ordens-compra/<oc_id>/itens/<item_id>/receber/ — registra recebimento.

    Body:
        nivel_id: UUID (obrigatorio — localizacao no armazem)
        valor_nf: Decimal (obrigatorio — custo real da nota fiscal)
        destino: "os_direta" | "estoque_geral" (default: estoque_geral)
        nfe_entrada_id: UUID (opcional — vincula NF-e de entrada)
        numero_serie: str (opcional — numero de serie da peca)
    """

    permission_classes = [IsAuthenticated, IsStorekeeperOrAbove]

    @extend_schema(
        request=_RegistrarRecebimentoRequestSerializer,
        responses={200: _RecebimentoResponseSerializer, 400: _DetailSerializer, 404: _DetailSerializer},
    )
    @transaction.atomic
    def post(self, request: Request, oc_id: str, item_id: str) -> Response:
        nivel_id = request.data.get("nivel_id")
        valor_nf_raw = request.data.get("valor_nf")
        if not nivel_id or not valor_nf_raw:
            return Response(
                {"detail": "Campos nivel_id e valor_nf sao obrigatorios."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        destino = request.data.get("destino", "estoque_geral")
        nfe_entrada_id = request.data.get("nfe_entrada_id")
        numero_serie = request.data.get("numero_serie", "")

        try:
            oc = OrdemCompra.objects.get(pk=oc_id, is_active=True)
            item = oc.itens.select_for_update().get(pk=item_id, is_active=True)
        except (OrdemCompra.DoesNotExist, ItemOrdemCompra.DoesNotExist):
            return Response({"detail": "Item nao encontrado."}, status=status.HTTP_404_NOT_FOUND)

        if item.status_entrega == "recebido":
            return Response({"detail": "Item ja recebido."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            valor_nf = Decimal(str(valor_nf_raw))
        except Exception:
            return Response(
                {"detail": "valor_nf invalido. Informe um numero decimal (ex: 150.00)."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            item, unidade = OrdemCompraService.receber_item_com_estoque(
                item_id=item.id,
                nivel_id=nivel_id,
                valor_nf=valor_nf,
                user_id=request.user.pk,
                destino=destino,
                nfe_entrada_id=nfe_entrada_id,
                numero_serie=numero_serie,
            )
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception:
            logger.exception(
                "Erro ao registrar recebimento do item %s (OC %s)", item_id, oc_id,
            )
            return Response(
                {"detail": "Erro ao processar recebimento."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        logger.info(
            "Item %s (OC %s) recebido. UnidadeFisica %s criada no nivel %s por user %s",
            item_id, oc_id, unidade.codigo_barras, nivel_id, request.user.pk,
        )

        return Response({
            "detail": f"Item recebido. Unidade {unidade.codigo_barras} criada no estoque.",
            "unidade_fisica_id": str(unidade.id),
            "codigo_barras": unidade.codigo_barras,
            "status_entrega": item.status_entrega,
            "destino": item.destino,
            "data_recebimento": str(item.data_recebimento),
        })


class CotacaoLogViewSet(mixins.ListModelMixin, mixins.CreateModelMixin, viewsets.GenericViewSet):
    serializer_class = CotacaoLogSerializer
    permission_classes = [IsAuthenticated, IsConsultantOrAbove]

    def get_queryset(self):  # type: ignore[override]
        qs = CotacaoLog.objects.filter(is_active=True).select_related(
            "supplier", "supplier_contact", "enviado_por"
        )
        so = self.request.query_params.get("service_order")
        if so:
            qs = qs.filter(service_order_id=so)
        pedido = self.request.query_params.get("pedido_compra")
        if pedido:
            qs = qs.filter(pedidos_incluidos=pedido)
        return qs

    def perform_create(self, serializer: CotacaoLogSerializer) -> None:
        log = serializer.save(enviado_por=self.request.user)
        pedido_ids = self.request.data.get("pedido_ids", [])
        if pedido_ids:
            log.pedidos_incluidos.set(pedido_ids)


class RespostaCotacaoViewSet(viewsets.ModelViewSet):
    serializer_class = RespostaCotacaoSerializer
    permission_classes = [IsAuthenticated, IsConsultantOrAbove]

    def get_queryset(self):  # type: ignore[override]
        qs = RespostaCotacao.objects.filter(is_active=True).select_related(
            "supplier", "registrado_por", "pedido_compra"
        )
        pedido = self.request.query_params.get("pedido_compra")
        if pedido:
            qs = qs.filter(pedido_compra_id=pedido)
        so = self.request.query_params.get("service_order")
        if so:
            qs = qs.filter(pedido_compra__service_order_id=so)
        return qs

    def perform_create(self, serializer: RespostaCotacaoSerializer) -> None:
        serializer.save(registrado_por=self.request.user)

    @action(detail=True, methods=["post"], url_path="selecionar")
    def selecionar(self, request: Request, pk: str | None = None) -> Response:
        resposta = self.get_object()
        RespostaCotacao.objects.filter(
            pedido_compra=resposta.pedido_compra, is_active=True
        ).update(selecionada=False)
        resposta.selecionada = True
        resposta.save(update_fields=["selecionada", "updated_at"])
        return Response(RespostaCotacaoSerializer(resposta).data)


class AprovacaoCotacaoViewSet(
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    """Aprovacoes de cotacao — financeiro aprova e gera OCs por fornecedor."""

    serializer_class = AprovacaoCotacaoSerializer

    def get_permissions(self) -> list:  # type: ignore[override]
        """RBAC: compras.approve for approval, compras.create for create."""
        if self.action in ("aprovar", "rejeitar"):
            return [IsAuthenticated(), HasTenantPermission("compras.approve")]
        if self.action == "create":
            return [IsAuthenticated(), HasTenantPermission("compras.create")]
        return [IsAuthenticated(), HasTenantPermission("compras.view")]

    def get_queryset(self):  # type: ignore[override]
        qs = AprovacaoCotacao.objects.filter(is_active=True).select_related(
            "service_order", "service_order__insurer", "enviado_por", "aprovado_por",
        )
        status_filter = self.request.query_params.get("status")
        if status_filter:
            statuses = [s.strip() for s in status_filter.split(",")]
            qs = qs.filter(status__in=statuses)
        return qs

    def perform_create(self, serializer: AprovacaoCotacaoSerializer) -> None:
        serializer.save(enviado_por=self.request.user)

    @action(detail=True, methods=["post"], url_path="aprovar")
    def aprovar(self, request: Request, pk: str | None = None) -> Response:
        """Financeiro seleciona fornecedores e aprova, gerando uma OC por fornecedor.

        Body JSON:
        {
            "selecoes": [
                {"pedido_compra_id": "uuid", "resposta_cotacao_id": "uuid"},
                ...
            ],
            "observacoes_financeiro": "opcional"
        }
        """
        aprovacao = self.get_object()
        if aprovacao.status != AprovacaoCotacao.Status.PENDENTE:
            return Response(
                {"detail": "Aprovação já processada."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        selecoes = request.data.get("selecoes", [])
        if not selecoes:
            return Response(
                {"detail": "Selecione ao menos uma resposta."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Reset todas as seleções da OS
        RespostaCotacao.objects.filter(
            pedido_compra__service_order=aprovacao.service_order,
            is_active=True,
        ).update(selecionada=False)

        # Marcar respostas selecionadas e agrupar por fornecedor
        supplier_groups: dict[str, list[RespostaCotacao]] = defaultdict(list)
        for sel in selecoes:
            try:
                resp = RespostaCotacao.objects.select_related(
                    "supplier", "pedido_compra"
                ).get(id=sel["resposta_cotacao_id"], is_active=True)
            except RespostaCotacao.DoesNotExist:
                continue
            resp.selecionada = True
            resp.save(update_fields=["selecionada", "updated_at"])
            supplier_groups[str(resp.supplier_id)].append(resp)

        # Criar uma OC por fornecedor
        created_ocs = []
        obs_financeiro = request.data.get("observacoes_financeiro", "")
        year = datetime.date.today().year

        for _supplier_id, respostas in supplier_groups.items():
            last_oc = OrdemCompra.objects.filter(
                numero__startswith=f"OC-{year}"
            ).order_by("-numero").first()
            seq = (int(last_oc.numero.split("-")[-1]) + 1) if last_oc else 1
            numero = f"OC-{year}-{seq:04d}"

            oc = OrdemCompra.objects.create(
                numero=numero,
                service_order=aprovacao.service_order,
                status=OrdemCompra.Status.APROVADA,
                criado_por=aprovacao.enviado_por,
                aprovado_por=request.user,
                aprovado_em=timezone.now(),
                observacoes=obs_financeiro,
            )

            for resp in respostas:
                data_prevista = None
                if resp.prazo_entrega_obj and resp.prazo_entrega_obj.dias_uteis is not None:
                    data_prevista = timezone.now().date() + timedelta(days=resp.prazo_entrega_obj.dias_uteis)
                elif resp.prazo_entrega:
                    match = re.search(r"(\d+)", resp.prazo_entrega)
                    if match:
                        data_prevista = timezone.now().date() + timedelta(days=int(match.group(1)))
                ItemOrdemCompra.objects.create(
                    ordem_compra=oc,
                    pedido_compra=resp.pedido_compra,
                    fornecedor_nome=resp.supplier.name,
                    fornecedor_cnpj=getattr(resp.supplier, "cnpj", "") or "",
                    descricao=resp.pedido_compra.descricao,
                    codigo_referencia=resp.pedido_compra.codigo_referencia,
                    tipo_qualidade=resp.pedido_compra.tipo_qualidade,
                    quantidade=resp.pedido_compra.quantidade,
                    valor_unitario=resp.valor_unitario,
                    valor_total=resp.valor_unitario * resp.pedido_compra.quantidade,
                    prazo_entrega=resp.prazo_entrega,
                    data_prevista=data_prevista,
                    observacoes=resp.observacoes,
                )
                resp.pedido_compra.status = PedidoCompra.Status.APROVADO
                resp.pedido_compra.save(update_fields=["status", "updated_at"])

            oc.recompute_total()
            created_ocs.append(oc)

        aprovacao.status = AprovacaoCotacao.Status.APROVADA
        aprovacao.aprovado_por = request.user
        aprovacao.aprovado_em = timezone.now()
        aprovacao.observacoes_financeiro = obs_financeiro
        aprovacao.save()

        return Response({
            "detail": f"{len(created_ocs)} ordem(ns) de compra gerada(s).",
            "ordens_compra": [{"id": str(oc.id), "numero": oc.numero} for oc in created_ocs],
        })

    @action(detail=True, methods=["post"], url_path="rejeitar")
    def rejeitar(self, request: Request, pk: str | None = None) -> Response:
        """Financeiro rejeita cotacao e devolve para o comprador."""
        aprovacao = self.get_object()
        if aprovacao.status != AprovacaoCotacao.Status.PENDENTE:
            return Response(
                {"detail": "Aprovação já processada."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        aprovacao.status = AprovacaoCotacao.Status.REJEITADA
        aprovacao.aprovado_por = request.user
        aprovacao.aprovado_em = timezone.now()
        aprovacao.motivo_rejeicao = request.data.get("motivo_rejeicao", "")
        aprovacao.save()
        return Response(AprovacaoCotacaoSerializer(aprovacao).data)


class DashboardComprasView(APIView):
    """GET /dashboard-stats/ — contadores para o dashboard de compras."""

    permission_classes = [IsAuthenticated, IsConsultantOrAbove]

    @extend_schema(responses={200: DashboardComprasSerializer})
    def get(self, request: Request) -> Response:
        cached = cache.get(f"dashboard:compras:{connection.schema_name}")
        if cached:
            return Response(DashboardComprasSerializer(cached).data)

        pedido_counts = PedidoCompra.objects.filter(is_active=True).aggregate(
            solicitados=Count("id", filter=Q(status="solicitado")),
            em_cotacao=Count("id", filter=Q(status="em_cotacao")),
        )
        oc_counts = OrdemCompra.objects.filter(is_active=True).aggregate(
            aguardando_aprovacao=Count("id", filter=Q(status="pendente_aprovacao")),
            aprovadas_hoje=Count("id", filter=Q(
                status="aprovada",
                aprovado_em__date=timezone.now().date(),
            )),
        )
        data = {**pedido_counts, **oc_counts}
        cache.set(f"dashboard:compras:{connection.schema_name}", data, timeout=60)
        return Response(DashboardComprasSerializer(data).data, status=status.HTTP_200_OK)
