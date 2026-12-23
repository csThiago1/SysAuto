"""Boleto lido de arquivo (PDF do e-mail ou foto do papel) e casado com a conta que já existe.

Sem IA: do PDF sai o texto (linha digitável e CNPJ do beneficiário); da foto e do PDF
escaneado sai o código de barras e, se ele não der leitura, a linha digitável por OCR
(tesseract). Quem decide se o código vale é o dígito verificador (mesma regra de
``apps/dscar-web/src/lib/boleto.ts``): leitura errada não passa por boleto bom.
"""

import io
import itertools
import logging
import os
import re
import subprocess
import time
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from django.db.models import Q

from .models import DocumentStatus, PayableDocument

logger = logging.getLogger(__name__)

TIPOS_ACEITOS = {"application/pdf", "image/jpeg", "image/png", "image/webp"}
TAMANHO_MAXIMO = 4 * 1024 * 1024  # o proxy da Vercel corta em 4,5 MB

CNPJ_RE = re.compile(r"\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}")
# trecho com cara de linha digitável: dígitos separados por ponto, espaço ou hífen
TRECHO_RE = re.compile(r"\d[\d.\- \t]{44,80}\d")


@dataclass(frozen=True)
class CodigoLido:
    codigo: str
    valor: Decimal | None
    vencimento: date | None
    arrecadacao: bool


def _mod10(campo: str) -> int:
    soma, peso = 0, 2
    for digito in reversed(campo):
        p = int(digito) * peso
        soma += p - 9 if p > 9 else p
        peso = 1 if peso == 2 else 2
    return (10 - soma % 10) % 10


def _dv_barras(barras: str) -> int:
    sem_dv = barras[:4] + barras[5:]
    soma, peso = 0, 2
    for digito in reversed(sem_dv):
        soma += int(digito) * peso
        peso = 2 if peso == 9 else peso + 1
    dv = 11 - (soma % 11)
    return 1 if dv in (0, 10, 11) else dv


def ler_codigo(texto: str) -> CodigoLido | None:
    """Linha digitável (47) ou código de barras (44) → valor e vencimento.

    ``None`` se o tamanho ou algum dígito verificador não bate.
    """
    digitos = re.sub(r"\D", "", texto or "")
    if digitos.startswith("8") and len(digitos) in (44, 48):
        return CodigoLido(digitos, None, None, True)
    if len(digitos) == 47:
        campos = (digitos[:10], digitos[10:21], digitos[21:32])
        if any(_mod10(c[:-1]) != int(c[-1]) for c in campos):
            return None
        barras = digitos[:4] + digitos[32:47] + digitos[4:9] + digitos[10:20] + digitos[21:31]
    elif len(digitos) == 44:
        barras = digitos
    else:
        return None
    if _dv_barras(barras) != int(barras[4]):
        return None
    c1, c2, c3 = barras[:4] + barras[19:24], barras[24:34], barras[34:44]
    fator, centavos = int(barras[5:9]), int(barras[9:19])
    return CodigoLido(
        codigo=f"{c1}{_mod10(c1)}{c2}{_mod10(c2)}{c3}{_mod10(c3)}{barras[4:19]}",
        valor=Decimal(centavos) / 100 if centavos else None,
        # fator 1000 = 22/02/2025 (regra FEBRABAN desde a virada do fator)
        vencimento=date(2025, 2, 22) + timedelta(days=fator - 1000) if fator >= 1000 else None,
        arrecadacao=False,
    )


def _codigo_no_texto(texto: str) -> str:
    """Primeira linha digitável do texto cujos dígitos verificadores batem; vazio se não há."""
    for trecho in TRECHO_RE.findall(texto):
        digitos = re.sub(r"\D", "", trecho)
        for tamanho in (47, 48):
            for i in range(len(digitos) - tamanho + 1):
                janela = digitos[i : i + tamanho]
                if tamanho == 48 and not janela.startswith("8"):
                    continue
                if ler_codigo(janela):
                    return janela
    return ""


def _barras_na_imagem(imagem: Any) -> str:
    """Código de barras da imagem; a segunda tentativa amplia e realça (papel térmico, scan)."""
    import zxingcpp
    from PIL import Image, ImageFilter

    tentativas = [imagem]
    if max(imagem.size) <= 2400:  # ampliar imagem maior que isso pesa na memória do servidor
        dobro = imagem.resize((imagem.width * 2, imagem.height * 2), Image.LANCZOS)
        tentativas.append(dobro.filter(ImageFilter.UnsharpMask(4, 200, 2)))
    for tentativa in tentativas:
        for barra in zxingcpp.read_barcodes(tentativa, formats=zxingcpp.BarcodeFormat.ITF):
            if ler_codigo(barra.text):
                return barra.text
    return ""


# (maior lado em px, modo de página do tesseract): cada passada erra dígitos diferentes
PASSADAS_OCR = ((4000, "6"), (3000, "6"), (2000, "11"))


def _ocr(imagem: Any, lado: int, psm: str) -> str:
    from PIL import Image

    k = lado / max(imagem.size)
    png = io.BytesIO()
    tamanho = (round(imagem.width * k), round(imagem.height * k))
    imagem.resize(tamanho, Image.LANCZOS).save(png, "PNG", compress_level=1)
    saida = subprocess.run(
        ["tesseract", "stdin", "stdout", "--psm", psm],
        input=png.getvalue(),
        capture_output=True,
        timeout=20,
        env={**os.environ, "OMP_THREAD_LIMIT": "1"},  # 1 thread: não disputa a CPU da API
    )
    return saida.stdout.decode("utf-8", "ignore")


def _linha_por_ocr(imagem: Any) -> str:
    """Linha digitável impressa, lida por OCR; vazio se nenhuma leitura fecha os dígitos.

    O OCR troca um dígito aqui e outro ali, então os campos são juntados entre as passadas:
    cada um dos três primeiros tem o seu dígito verificador e o conjunto tem o DV geral.
    """
    limite = time.monotonic() + 30
    for giro in (0, 90, 270):  # scan deitado
        virada = imagem.rotate(giro, expand=True) if giro else imagem
        campos: tuple[set[str], ...] = (set(), set(), set(), set())
        for lado, psm in PASSADAS_OCR:
            if time.monotonic() > limite:
                return ""
            texto = _ocr(virada, lado, psm)
            codigo = _codigo_no_texto(texto)
            if codigo:
                return codigo
            for linha in texto.splitlines():
                # a linha digitável fecha a linha impressa; o lixo (logo, "033-7") vem antes
                d = re.sub(r"\D", "", linha)[-47:]
                if len(d) < 47:
                    continue
                for i, campo in enumerate((d[:10], d[10:21], d[21:32])):
                    if _mod10(campo[:-1]) == int(campo[-1]):
                        campos[i].add(campo)
                campos[3].add(d[32:])
            for partes in itertools.product(*campos):
                if ler_codigo("".join(partes)):
                    return "".join(partes)
    return ""


def _codigo_na_imagem(imagem: Any) -> str:
    from PIL import ImageOps

    cinza = ImageOps.exif_transpose(imagem).convert("L")
    codigo = _barras_na_imagem(cinza)
    if not codigo:
        try:
            codigo = _linha_por_ocr(cinza)
        except FileNotFoundError:
            logger.warning(
                "tesseract não instalado: boleto sem código de barras legível fica sem leitura"
            )
    return codigo


def _empresas_do_grupo() -> set[str]:
    from apps.pricing_profile.models import Empresa

    return {re.sub(r"\D", "", c or "") for c in Empresa.objects.values_list("cnpj", flat=True)}


def extrair(conteudo: bytes, tipo: str) -> dict[str, str]:
    """Código e CNPJ do beneficiário tirados do arquivo, sem conferir nada ainda.

    PDF: texto das 3 primeiras páginas; o beneficiário é o primeiro CNPJ que não é de empresa
    do grupo (o pagador). Foto e PDF escaneado (sem texto): só o código, sem beneficiário.
    """
    codigo, cnpj = "", ""
    try:
        if tipo == "application/pdf":
            from pypdf import PdfReader

            paginas = PdfReader(io.BytesIO(conteudo)).pages[:3]
            texto = "\n".join(p.extract_text() or "" for p in paginas)
            codigo = _codigo_no_texto(texto)
            proprios = _empresas_do_grupo()
            cnpjs = [re.sub(r"\D", "", c) for c in CNPJ_RE.findall(texto)]
            cnpj = next((c for c in cnpjs if c not in proprios), "")
            if not codigo:  # escaneado: o boleto é a imagem da página
                for pagina in paginas:
                    for figura in pagina.images:
                        codigo = codigo or _codigo_na_imagem(figura.image)
        else:
            from PIL import Image

            codigo = _codigo_na_imagem(Image.open(io.BytesIO(conteudo)))
    except Exception as exc:  # arquivo corrompido ou protegido: trata como "não li"
        logger.warning("Boleto por arquivo ilegível: %s", type(exc).__name__)
    return {"codigo": codigo, "beneficiario_cnpj": cnpj}


def nome_do_cadastro(cnpj: str) -> str:
    """Nome de quem tem este CNPJ no cadastro de pessoas; vazio se ninguém."""
    from apps.persons.models import Person

    pessoa = Person.objects.filter(id__in=_fornecedores_do_cnpj(cnpj)).first()
    return pessoa.full_name if pessoa else ""


def _fornecedores_do_cnpj(cnpj: str) -> set[Any]:
    from apps.persons.models import PersonDocument
    from apps.persons.utils import sha256_hex

    if not cnpj:
        return set()
    return set(
        PersonDocument.objects.filter(value_hash=sha256_hex(cnpj)).values_list(
            "person_id", flat=True
        )
    )


def _tem_documento(supplier_id: Any) -> bool:
    from apps.persons.models import PersonDocument

    return PersonDocument.objects.filter(
        person_id=supplier_id, doc_type__in=("CNPJ", "CPF")
    ).exists()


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
