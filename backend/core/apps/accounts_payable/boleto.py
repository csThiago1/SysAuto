"""Boleto lido de arquivo (PDF do e-mail ou foto do papel) e casado com a conta que já existe.

A IA só transcreve o que está impresso. Quem decide se o código vale é o dígito verificador
(mesma regra de ``apps/dscar-web/src/lib/boleto.ts``): leitura errada não passa por boleto bom.
"""

import base64
import json
import logging
import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from django.conf import settings
from django.db.models import Q

from .models import DocumentStatus, PayableDocument

logger = logging.getLogger(__name__)

MODELO = "claude-opus-5-6"
TIPOS_ACEITOS = {"application/pdf", "image/jpeg", "image/png", "image/webp"}
TAMANHO_MAXIMO = 4 * 1024 * 1024  # o proxy da Vercel corta em 4,5 MB

PROMPT = (
    "O arquivo é um boleto de cobrança brasileiro. Transcreva o que está impresso e responda "
    "só com JSON, sem texto em volta:\n"
    '{"linha_digitavel": "", "beneficiario_nome": "", "beneficiario_cnpj": ""}\n'
    "- linha_digitavel: só os dígitos da linha digitável (47, ou 48 em conta de consumo). "
    "Copie exatamente, sem corrigir nem completar; se não der para ler, deixe vazio.\n"
    "- beneficiario_nome e beneficiario_cnpj: de quem recebe (beneficiário/cedente), nunca do "
    "pagador nem do banco. CNPJ ou CPF só com dígitos.\n"
    "Se houver mais de um boleto, use o primeiro."
)


class LeituraIndisponivel(Exception):
    """A leitura por arquivo não pôde ser feita (sem chave, serviço fora, resposta inválida)."""


@dataclass(frozen=True)
class CodigoLido:
    codigo: str
    valor: Decimal | None
    vencimento: date | None
    arrecadacao: bool


def _dv_barras(barras: str) -> int:
    sem_dv = barras[:4] + barras[5:]
    soma, peso = 0, 2
    for digito in reversed(sem_dv):
        soma += int(digito) * peso
        peso = 2 if peso == 9 else peso + 1
    dv = 11 - (soma % 11)
    return 1 if dv in (0, 10, 11) else dv


def ler_codigo(texto: str) -> CodigoLido | None:
    """Linha digitável (47) → valor e vencimento. ``None`` se o dígito verificador não bate."""
    digitos = re.sub(r"\D", "", texto or "")
    if digitos.startswith("8") and len(digitos) in (44, 48):
        return CodigoLido(digitos, None, None, True)
    if len(digitos) != 47:
        return None
    barras = digitos[:4] + digitos[32] + digitos[33:47] + digitos[4:9] + digitos[10:20] + digitos[21:31]
    if _dv_barras(barras) != int(barras[4]):
        return None
    fator, centavos = int(barras[5:9]), int(barras[9:19])
    return CodigoLido(
        codigo=digitos,
        valor=Decimal(centavos) / 100 if centavos else None,
        # fator 1000 = 22/02/2025 (regra FEBRABAN desde a virada do fator)
        vencimento=date(2025, 2, 22) + timedelta(days=fator - 1000) if fator >= 1000 else None,
        arrecadacao=False,
    )


def transcrever(conteudo: bytes, tipo: str) -> dict[str, str]:
    """Manda o arquivo para a IA e devolve linha digitável e beneficiário como impressos.

    Raises:
        LeituraIndisponivel: sem chave configurada, falha na chamada ou resposta fora do formato.
    """
    api_key = getattr(settings, "ANTHROPIC_API_KEY", "")
    if not api_key:
        raise LeituraIndisponivel("ANTHROPIC_API_KEY não configurada")
    from anthropic import Anthropic, APIError

    bloco = "document" if tipo == "application/pdf" else "image"
    try:
        resp = Anthropic(api_key=api_key, timeout=60.0).messages.create(
            model=MODELO,
            max_tokens=4000,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": bloco,
                            "source": {
                                "type": "base64",
                                "media_type": tipo,
                                "data": base64.standard_b64encode(conteudo).decode(),
                            },
                        },
                        {"type": "text", "text": PROMPT},
                    ],
                }
            ],
        )
    except APIError as exc:
        raise LeituraIndisponivel(type(exc).__name__) from exc

    texto = "".join(b.text for b in resp.content if b.type == "text")
    achado = re.search(r"\{.*\}", texto, re.DOTALL)
    try:
        dados = json.loads(achado.group(0)) if achado else None
    except json.JSONDecodeError:
        dados = None
    if not isinstance(dados, dict):
        raise LeituraIndisponivel(f"resposta fora do formato (stop_reason={resp.stop_reason})")
    return {
        "linha_digitavel": re.sub(r"\D", "", str(dados.get("linha_digitavel") or "")),
        "beneficiario_nome": str(dados.get("beneficiario_nome") or "").strip()[:200],
        "beneficiario_cnpj": re.sub(r"\D", "", str(dados.get("beneficiario_cnpj") or "")),
    }


def _fornecedores_do_cnpj(cnpj: str) -> set[Any]:
    from apps.persons.models import PersonDocument
    from apps.persons.utils import sha256_hex

    if not cnpj:
        return set()
    return set(
        PersonDocument.objects.filter(value_hash=sha256_hex(cnpj)).values_list("person_id", flat=True)
    )


def _tem_documento(supplier_id: Any) -> bool:
    from apps.persons.models import PersonDocument

    return PersonDocument.objects.filter(person_id=supplier_id, doc_type__in=("CNPJ", "CPF")).exists()


def contas_do_boleto(lido: CodigoLido | None, cnpj: str) -> dict[str, Any]:
    """Conta que já tem este código e contas em aberto sem boleto que podem ser dele.

    Candidata = mesmo valor, ou fornecedor com o CNPJ do beneficiário. ``beneficiario_confere``
    é ``False`` quando o fornecedor da conta tem documento e não é o do boleto (alerta de golpe;
    também acontece em cobrança cedida a banco/factoring), ``None`` quando não dá para comparar.
    """
    base = PayableDocument.objects.filter(is_active=True).select_related(
        "supplier", "empresa", "category"
    )
    ja_lancado = (
        base.exclude(status=DocumentStatus.CANCELLED).filter(barcode=lido.codigo).first()
        if lido
        else None
    )
    do_cnpj = _fornecedores_do_cnpj(cnpj)
    filtro = Q(supplier_id__in=do_cnpj)
    if lido and lido.valor:
        filtro |= Q(amount=lido.valor)
    candidatas = list(
        base.filter(
            filtro, barcode="", status__in=(DocumentStatus.OPEN, DocumentStatus.OVERDUE)
        ).order_by("due_date")[:20]
    )

    def nota(doc: PayableDocument) -> tuple[bool, bool, int]:
        mesmo_valor = bool(lido and lido.valor and doc.amount == lido.valor)
        dias = abs((doc.due_date - lido.vencimento).days) if lido and lido.vencimento else 0
        return (not mesmo_valor, doc.supplier_id not in do_cnpj, dias)

    candidatas.sort(key=nota)
    confere: dict[Any, bool | None] = {}
    for doc in candidatas[:5]:
        if not cnpj:
            confere[doc.id] = None
        elif doc.supplier_id in do_cnpj:
            confere[doc.id] = True
        else:
            confere[doc.id] = False if _tem_documento(doc.supplier_id) else None
    return {"ja_lancado": ja_lancado, "candidatas": candidatas[:5], "confere": confere}
