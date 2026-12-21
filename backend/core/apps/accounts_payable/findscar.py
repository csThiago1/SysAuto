"""Importação do Contas a Pagar do findscar (tabela ``dados``) para o ERP.

Reexecutável: cada conta é reconhecida pelo id do findscar (``external_ref``). Até a virada o
findscar manda; o que foi mexido no ERP depois da importação não é sobrescrito e vai para os
conflitos. Nada daqui gera lançamento contábil.
"""

import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Count, Sum
from django.utils import timezone

from .models import (
    DocumentStatus,
    PayableCategory,
    PayableDocument,
    PayableOrigin,
    PayablePayment,
)
from .services import PayableDocumentService, normalize_name, supplier_from_name

logger = logging.getLogger(__name__)

MOTIVO_SUMIU = "Excluida no findscar"
# folga entre o save da importação e o imported_at gravado logo depois
FOLGA = timedelta(seconds=60)


@dataclass
class Relatorio:
    """O que a importação fez (ou faria, em dry-run)."""

    criadas: int = 0
    atualizadas: int = 0
    pagas_agora: int = 0
    reabertas: int = 0
    canceladas: int = 0
    conflitos: list[str] = field(default_factory=list)
    somas_findscar: dict[str, tuple[int, Decimal]] = field(default_factory=dict)
    somas_erp: dict[str, tuple[int, Decimal]] = field(default_factory=dict)


@dataclass
class Linha:
    """Uma conta do findscar já validada."""

    ref: str
    fornecedor: str
    vencimento: date
    ndoc: str
    valor: Decimal
    pago: bool
    pago_em: date
    categoria: str
    obs: str
    codigo: str


def _data(valor: object) -> date | None:
    try:
        return date.fromisoformat(str(valor or "")[:10])
    except ValueError:
        return None


def _linha(bruta: dict) -> Linha | str:
    """Valida uma linha do findscar; devolve o motivo quando não dá para importar."""
    ref = str(bruta.get("id") or "").strip()
    if not ref:
        return "linha sem id"
    vencimento = _data(bruta.get("data"))
    if vencimento is None:
        return f"{ref}: data invalida"
    try:
        valor = Decimal(str(bruta.get("valor") or 0)).quantize(Decimal("0.01"))
    except InvalidOperation:
        return f"{ref}: valor invalido"
    if valor <= 0:
        return f"{ref}: valor zerado"
    pago = str(bruta.get("status") or "").strip().lower() == "pago"
    return Linha(
        ref=ref[:40],
        fornecedor=normalize_name(str(bruta.get("fornecedor") or "")) or "SEM FORNECEDOR",
        vencimento=vencimento,
        ndoc=str(bruta.get("ndoc") or "").strip()[:100],
        valor=valor,
        pago=pago,
        pago_em=_data(bruta.get("datapgto")) or vencimento,
        categoria=normalize_name(str(bruta.get("categoria") or "")) or "OUTRO",
        obs=str(bruta.get("obs") or "").strip(),
        codigo="".join(ch for ch in str(bruta.get("codigo_barras") or "") if ch.isdigit())[:48],
    )


def _mexido_no_erp(doc: PayableDocument) -> bool:
    """Pagamento lançado no ERP, ou edição depois da última importação."""
    if doc.payments.filter(is_active=True, imported=False).exists():
        return True
    return doc.imported_at is None or doc.updated_at > doc.imported_at + FOLGA


def _somas_erp() -> dict[str, tuple[int, Decimal]]:
    linhas = (
        PayableDocument.objects.filter(origin=PayableOrigin.IMPORT, is_active=True)
        .exclude(status=DocumentStatus.CANCELLED)
        .values("status")
        .annotate(n=Count("id"), s=Sum("amount"))
    )
    somas: dict[str, list] = defaultdict(lambda: [0, Decimal("0.00")])
    for row in linhas:
        chave = "pago" if row["status"] == DocumentStatus.PAID else "aberto"
        somas[chave][0] += row["n"]
        somas[chave][1] += row["s"] or Decimal("0.00")
    return {k: (v[0], v[1]) for k, v in somas.items()}


class _Importador:
    def __init__(self, relatorio: Relatorio) -> None:
        self.rel = relatorio
        self.fornecedores: dict[str, object] = {}
        self.categorias: dict[str, PayableCategory] = {}

    def fornecedor(self, nome: str) -> object:
        if nome not in self.fornecedores:
            self.fornecedores[nome] = supplier_from_name(nome)
        return self.fornecedores[nome]

    def categoria(self, nome: str) -> PayableCategory:
        if nome not in self.categorias:
            cat = PayableCategory.objects.filter(name=nome, is_active=True).first()
            self.categorias[nome] = cat or PayableCategory.objects.create(name=nome)
        return self.categorias[nome]

    def campos(self, linha: Linha) -> dict:
        return {
            "supplier": self.fornecedor(linha.fornecedor),
            "category": self.categoria(linha.categoria),
            "description": (linha.obs or linha.fornecedor)[:300],
            "document_number": linha.ndoc,
            "amount": linha.valor,
            "due_date": linha.vencimento,
            "competence_date": linha.vencimento,
            "notes": linha.obs,
            "barcode": linha.codigo,
        }

    def pagamento(self, doc: PayableDocument, linha: Linha) -> bool:
        """Deixa a baixa importada igual à situação do findscar; True se mudou."""
        ativos = list(doc.payments.filter(is_active=True, imported=True))
        if linha.pago and not ativos:
            PayablePayment.objects.create(
                document=doc, payment_date=linha.pago_em, amount=linha.valor,
                payment_method="other", imported=True, notes="Importado do findscar",
            )
            return True
        if linha.pago:
            pay = ativos[0]
            if (pay.payment_date, pay.amount) != (linha.pago_em, linha.valor):
                pay.payment_date, pay.amount = linha.pago_em, linha.valor
                pay.save(update_fields=["payment_date", "amount", "updated_at"])
            return False
        for pay in ativos:
            PayableDocumentService._deactivate_payment(
                pay, reason="Reaberta no findscar", user=None
            )
        return bool(ativos)

    def gravar(self, linha: Linha) -> None:
        doc = PayableDocument.objects.filter(external_ref=linha.ref).first()
        if doc is None:
            doc = PayableDocument.objects.create(
                origin=PayableOrigin.IMPORT, external_ref=linha.ref, **self.campos(linha)
            )
            self.pagamento(doc, linha)
            self.rel.criadas += 1
        elif doc.status == DocumentStatus.CANCELLED or not doc.is_active:
            self.rel.conflitos.append(f"{linha.ref}: cancelada no ERP, nao reimportada")
            return
        elif _mexido_no_erp(doc):
            self.rel.conflitos.append(f"{linha.ref}: mexida no ERP depois da importacao")
            return
        else:
            for nome, valor in self.campos(linha).items():
                setattr(doc, nome, valor)
            doc.save()
            mudou_pagamento = self.pagamento(doc, linha)
            if mudou_pagamento and linha.pago:
                self.rel.pagas_agora += 1
            elif mudou_pagamento:
                self.rel.reabertas += 1
            self.rel.atualizadas += 1
        PayableDocumentService._refresh_paid(doc)
        PayableDocument.objects.filter(pk=doc.pk).update(imported_at=timezone.now())

    def cancelar_sumidas(self, refs: set[str]) -> None:
        sumidas = (
            PayableDocument.objects.filter(origin=PayableOrigin.IMPORT, is_active=True)
            .exclude(status=DocumentStatus.CANCELLED)
            .exclude(external_ref__in=refs)
        )
        for doc in sumidas:
            if doc.payments.filter(is_active=True, imported=False).exists():
                self.rel.conflitos.append(f"{doc.external_ref}: sumiu do findscar mas foi paga no ERP")
                continue
            PayableDocumentService.cancel_payable(
                document_id=str(doc.id), reason=MOTIVO_SUMIU, user=None
            )
            self.rel.canceladas += 1


def importar(linhas: list[dict], *, dry_run: bool = False) -> Relatorio:
    """Importa (ou simula, com ``dry_run``) as contas do findscar no tenant atual.

    Args:
        linhas: Linhas da tabela ``dados`` do findscar, como dicionários.
        dry_run: Faz tudo e desfaz no fim (para conferir as somas antes da virada).

    Returns:
        Relatorio com contagens, conflitos e somas por situação dos dois lados.
    """
    rel = Relatorio()
    validas: list[Linha] = []
    for bruta in linhas:
        linha = _linha(bruta)
        if isinstance(linha, str):
            rel.conflitos.append(linha)
        else:
            validas.append(linha)
    somas: dict[str, list] = defaultdict(lambda: [0, Decimal("0.00")])
    for linha in validas:
        chave = "pago" if linha.pago else "aberto"
        somas[chave][0] += 1
        somas[chave][1] += linha.valor
    rel.somas_findscar = {k: (v[0], v[1]) for k, v in somas.items()}

    with transaction.atomic():
        imp = _Importador(rel)
        for linha in validas:
            imp.gravar(linha)
        imp.cancelar_sumidas({linha.ref for linha in validas})
        rel.somas_erp = _somas_erp()
        if dry_run:
            transaction.set_rollback(True)
    logger.info(
        "findscar: %d criadas, %d atualizadas, %d canceladas, %d conflitos (dry_run=%s)",
        rel.criadas, rel.atualizadas, rel.canceladas, len(rel.conflitos), dry_run,
    )
    return rel
