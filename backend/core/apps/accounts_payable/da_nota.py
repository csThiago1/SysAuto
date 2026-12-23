"""Conta a pagar nascendo sozinha da nota recebida pelo manifesto (NF-e de compra e NFS-e).

Uma conta por parcela da NF-e (``cobr/dup``). Nota sem parcelas e NFS-e (sem vencimento)
viram uma conta vencendo na emissão, marcada para conferência. Só produção, só notas emitidas
a partir de ``settings.AP_AUTOMATICO_DESDE`` (sem a configuração, nada é criado).

``gerar_contas`` é o caminho manual (botão "Gerar financeiro" em Notas recebidas): não olha a
data de corte e quem gera informa os vencimentos.
"""

import logging
from datetime import date, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Case, Q, QuerySet, Value, When
from django.utils import timezone

from .models import DocumentStatus, PayableDocument, PayableOrigin
from .services import PayableDocumentService, supplier_from_cnpj

if TYPE_CHECKING:
    from apps.fiscal.models import NotaRecebida
    from apps.fiscal.proprio.leitura_recebidas import DadosNFe, DadosNFSe, Duplicata

logger = logging.getLogger(__name__)


def _emissao(nota: "NotaRecebida") -> date | None:
    return timezone.localdate(nota.data_emissao) if nota.data_emissao else None


def _pode_criar(nota: "NotaRecebida") -> bool:
    desde = getattr(settings, "AP_AUTOMATICO_DESDE", None)
    emissao = _emissao(nota)
    return bool(
        desde
        and emissao
        and emissao >= desde
        and nota.ambiente == "producao"
        and nota.situacao == "autorizada"
        and not PayableDocument.objects.filter(nota_recebida=nota).exists()
    )


def _empresa_id(cnpj: str) -> object | None:
    from apps.pricing_profile.models import Empresa

    return Empresa.objects.filter(cnpj=cnpj).values_list("pk", flat=True).first()


def _criar(nota: "NotaRecebida", *, valor: Decimal, vencimento: date, ndoc: str,
           descricao: str, conferir: bool, supplier: object, empresa_id: object | None,
           category_id: object | None = None, user: object = None) -> PayableDocument:
    return PayableDocumentService.create_payable(
        supplier_id=str(supplier.pk),
        description=descricao[:300],
        amount=valor,
        due_date=vencimento,
        competence_date=_emissao(nota) or vencimento,
        document_number=ndoc[:100],
        origin=PayableOrigin.NFE_IN,
        empresa_id=empresa_id,
        needs_review=conferir,
        nota_recebida_id=nota.pk,
        nfe_entrada_id=nota.nfe_entrada_id,
        category_id=category_id,
        user=user,
    )


@transaction.atomic
def criar_contas_da_nfe(nota: "NotaRecebida", dados: "DadosNFe") -> list[PayableDocument]:
    """Contas da NF-e de compra (saída do emitente, destinatário = empresa da nota)."""
    if (
        not dados.completo
        or dados.sem_pagamento
        or dados.tipo_operacao != "1"
        or dados.destinatario_cnpj != nota.empresa_cnpj
        or not _pode_criar(nota)
    ):
        return []
    supplier = supplier_from_cnpj(dados.emitente_cnpj, dados.emitente_nome)
    empresa_id = _empresa_id(nota.empresa_cnpj)
    descricao = f"NF-e {dados.numero}/{dados.serie} — {dados.emitente_nome}"
    parcelas = [d for d in dados.duplicatas if d.valor > 0]
    if not parcelas:
        return [_criar(
            nota, valor=dados.valor_total, vencimento=_emissao(nota), ndoc=dados.numero,
            descricao=descricao, conferir=True, supplier=supplier, empresa_id=empresa_id,
        )]
    return [
        _criar(
            nota, valor=d.valor, vencimento=d.vencimento or _emissao(nota),
            ndoc=f"{dados.numero}/{d.numero}" if d.numero else dados.numero,
            descricao=descricao, conferir=d.vencimento is None, supplier=supplier,
            empresa_id=empresa_id,
        )
        for d in parcelas
    ]


@transaction.atomic
def criar_conta_da_nfse(nota: "NotaRecebida", dados: "DadosNFSe") -> PayableDocument | None:
    """Conta da NFS-e em que o grupo é tomador: valor líquido, vence na emissão, conferir."""
    valor = dados.valor_liquido or dados.valor_total
    if valor <= 0 or not _pode_criar(nota):
        return None
    return _criar(
        nota, valor=valor, vencimento=_emissao(nota), ndoc=dados.numero,
        descricao=f"NFS-e {dados.numero} — {dados.prestador_nome}", conferir=True,
        supplier=supplier_from_cnpj(dados.prestador_cnpj, dados.prestador_nome),
        empresa_id=_empresa_id(nota.empresa_cnpj),
    )


def parcelas_da_nota(dados: "DadosNFe | DadosNFSe") -> "list[Duplicata]":
    """Parcelas da cobrança da NF-e; sem cobrança (e na NFS-e), uma só, sem vencimento."""
    from apps.fiscal.proprio.leitura_recebidas import Duplicata

    parcelas = [d for d in getattr(dados, "duplicatas", []) if d.valor > 0]
    liquido = getattr(dados, "valor_liquido", None)
    return parcelas or [Duplicata(numero="", vencimento=None, valor=liquido or dados.valor_total)]


def _contas_ativas(nota: "NotaRecebida") -> QuerySet[PayableDocument]:
    origem = Q(nota_recebida=nota)
    if nota.nfe_entrada_id:
        origem |= Q(nfe_entrada_id=nota.nfe_entrada_id)
    return PayableDocument.objects.filter(origem, is_active=True).exclude(
        status=DocumentStatus.CANCELLED
    )


def validar_geracao(nota: "NotaRecebida", dados: "DadosNFe | DadosNFSe") -> None:
    """Confere se a nota pode virar conta a pagar.

    Raises:
        ValidationError: Nota de homologação, não autorizada, recusada na manifestação, que não
            é compra da empresa, sem pagamento ou que já tem conta a pagar.
    """
    if nota.ambiente != "producao":
        raise ValidationError("Nota de homologação não gera financeiro.")
    if nota.situacao != "autorizada":
        raise ValidationError(f"Nota {nota.get_situacao_display().lower()} não gera financeiro.")
    if nota.manifestacao in ("desconhecida", "nao_realizada"):
        raise ValidationError(
            f"{nota.get_manifestacao_display()}: a nota não gera financeiro."
        )
    if nota.tipo == "nfe" and (
        dados.tipo_operacao != "1" or dados.destinatario_cnpj != nota.empresa_cnpj
    ):
        raise ValidationError("Esta nota não é uma compra da empresa.")
    if getattr(dados, "sem_pagamento", False) or any(
        p.valor <= 0 for p in parcelas_da_nota(dados)
    ):
        raise ValidationError("Nota sem pagamento (devolução, bonificação ou remessa).")
    if _contas_ativas(nota).exists():
        raise ValidationError("Esta nota já tem conta a pagar.")


def contas_parecidas(
    nota: "NotaRecebida", dados: "DadosNFe | DadosNFSe"
) -> QuerySet[PayableDocument]:
    """Contas sem nota ligada que podem ser desta nota (ex.: importadas do findscar).

    Mesmo número de documento, ou mesmo valor (e vencimento, quando a nota traz) de uma
    parcela. É só um aviso: números curtos podem coincidir, por isso valor igual vem primeiro.
    """
    mesmo_valor = Q()
    for p in parcelas_da_nota(dados):
        mesmo_valor |= Q(amount=p.valor, **({"due_date": p.vencimento} if p.vencimento else {}))
    filtro = mesmo_valor
    if numero := dados.numero.strip().lstrip("0"):
        if numero.isdigit():
            filtro |= Q(document_number__regex=rf"^\D*0*{numero}(\D|$)")
    emissao = _emissao(nota)
    if emissao is None:
        return PayableDocument.objects.none()
    return (
        PayableDocument.objects.filter(
            filtro, is_active=True, nota_recebida=None,
            due_date__range=(emissao - timedelta(days=5), emissao + timedelta(days=200)),
        )
        .exclude(status=DocumentStatus.CANCELLED)
        .select_related("supplier")
        .order_by(Case(When(mesmo_valor, then=Value(0)), default=Value(1)), "due_date")
    )


@transaction.atomic
def gerar_contas(
    nota: "NotaRecebida",
    dados: "DadosNFe | DadosNFSe",
    *,
    vencimentos: list[date],
    category_id: object | None,
    user: object,
) -> list[PayableDocument]:
    """Gera as contas a pagar da nota a pedido de alguém, uma por parcela do XML.

    Args:
        vencimentos: Um por parcela, na ordem de ``parcelas_da_nota``.

    Raises:
        ValidationError: Se a nota não puder gerar conta ou faltar vencimento.
    """
    # Trava a nota: dois cliques ao mesmo tempo não geram as contas em dobro.
    nota = type(nota).objects.select_for_update().get(pk=nota.pk)
    validar_geracao(nota, dados)
    parcelas = parcelas_da_nota(dados)
    if len(vencimentos) != len(parcelas):
        raise ValidationError("Informe o vencimento de cada parcela.")
    if nota.tipo == "nfe":
        cnpj, nome = dados.emitente_cnpj, dados.emitente_nome
        descricao = f"NF-e {dados.numero}/{dados.serie} — {nome}"
    else:
        cnpj, nome = dados.prestador_cnpj, dados.prestador_nome
        descricao = f"NFS-e {dados.numero} — {nome}"
    supplier = supplier_from_cnpj(cnpj, nome)
    empresa_id = _empresa_id(nota.empresa_cnpj)
    return [
        _criar(
            nota, valor=p.valor, vencimento=vencimento,
            ndoc=f"{dados.numero}/{p.numero}" if p.numero else dados.numero,
            descricao=descricao, conferir=False, supplier=supplier, empresa_id=empresa_id,
            category_id=category_id, user=user,
        )
        for p, vencimento in zip(parcelas, vencimentos)
    ]


def cancelar_contas_da_nota(nota: "NotaRecebida", motivo: str) -> int:
    """Cancela as contas abertas da nota; as que já têm pagamento ficam (aviso no log)."""
    canceladas = 0
    contas = PayableDocument.objects.filter(nota_recebida=nota, is_active=True).exclude(
        status=DocumentStatus.CANCELLED
    )
    for conta in contas:
        if conta.payments.filter(is_active=True).exists():
            logger.warning("Conta a pagar %s com pagamento e nota %s: conferir", conta.pk, motivo)
            continue
        PayableDocumentService.cancel_payable(document_id=str(conta.pk), reason=motivo, user=None)
        canceladas += 1
    return canceladas
