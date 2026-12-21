"""Conta a pagar nascendo sozinha da nota recebida pelo manifesto (NF-e de compra e NFS-e).

Uma conta por parcela da NF-e (``cobr/dup``). Nota sem parcelas e NFS-e (sem vencimento)
viram uma conta vencendo na emissão, marcada para conferência. Só produção, só notas emitidas
a partir de ``settings.AP_AUTOMATICO_DESDE`` (sem a configuração, nada é criado).
"""

import logging
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import DocumentStatus, PayableDocument, PayableOrigin
from .services import PayableDocumentService, supplier_from_cnpj

if TYPE_CHECKING:
    from apps.fiscal.models import NotaRecebida
    from apps.fiscal.proprio.leitura_recebidas import DadosNFe, DadosNFSe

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
           descricao: str, conferir: bool, supplier: object, empresa_id: object | None
           ) -> PayableDocument:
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
        user=None,
    )


@transaction.atomic
def criar_contas_da_nfe(nota: "NotaRecebida", dados: "DadosNFe") -> list[PayableDocument]:
    """Contas da NF-e de compra (saída do emitente, destinatário = empresa da nota)."""
    if (
        not dados.completo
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
