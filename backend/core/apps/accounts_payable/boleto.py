"""Boleto lido de arquivo (PDF do e-mail ou foto do papel) e casado com a conta que já existe.

Sem IA: do PDF sai o texto (linha digitável e CNPJ do beneficiário); da foto e do PDF
escaneado sai o código de barras e, se ele não der leitura, a linha digitável por OCR
(tesseract). Quem decide se o código vale é o dígito verificador (mesma regra de
``apps/dscar-web/src/lib/boleto.ts``): leitura errada não passa por boleto bom.
"""

import io
import logging
import os
import re
import subprocess
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from django.db.models import Q

from .models import DocumentStatus, PayableDocument

logger = logging.getLogger(__name__)

TIPOS_ACEITOS = {"application/pdf", "image/jpeg", "image/png", "image/webp"}
TAMANHO_MAXIMO = 4 * 1024 * 1024  # o proxy da Vercel corta em 4,5 MB

# vírgula no lugar do ponto: erro comum do OCR
CNPJ_RE = re.compile(r"\d{2}[.,]\d{3}[.,]\d{3}/\d{4}-\d{2}")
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


def _barras_na_imagem(imagem: Any) -> tuple[str, int | None]:
    """(código de barras, giro que deixa o boleto em pé); ("", None) se não leu.

    A segunda tentativa amplia e realça (papel térmico, scan).
    """
    import zxingcpp
    from PIL import Image, ImageFilter

    tentativas = [imagem]
    if max(imagem.size) <= 2400:  # ampliar imagem maior que isso pesa na memória do servidor
        dobro = imagem.resize((imagem.width * 2, imagem.height * 2), Image.LANCZOS)
        tentativas.append(dobro.filter(ImageFilter.UnsharpMask(4, 200, 2)))
    for tentativa in tentativas:
        for barra in zxingcpp.read_barcodes(tentativa, formats=zxingcpp.BarcodeFormat.ITF):
            if ler_codigo(barra.text):
                return barra.text, round(barra.orientation / 90) % 4 * 90
    return "", None


def _tesseract(imagem: Any, *formato: str) -> str:
    png = io.BytesIO()
    imagem.save(png, "PNG", compress_level=1)
    try:
        saida = subprocess.run(
            # do_invert=0: não tenta texto claro em fundo escuro, um terço do tempo a menos
            ["tesseract", "stdin", "stdout", "--psm", "6", "-c", "tessedit_do_invert=0", *formato],
            input=png.getvalue(),
            capture_output=True,
            timeout=12,
            env={**os.environ, "OMP_THREAD_LIMIT": "1"},  # 1 thread: não disputa a CPU da API
        )
    except subprocess.TimeoutExpired:
        logger.warning("tesseract passou do tempo numa imagem de %s", imagem.size)
        return ""
    return saida.stdout.decode("utf-8", "ignore")


Palavra = tuple[int, int, int, int, str]  # esquerda, topo, largura, altura, texto


def _linhas_ocr(imagem: Any) -> list[list[Palavra]]:
    """Linhas de texto da imagem, cada uma com as suas palavras e onde elas estão."""
    linhas: dict[tuple[str, ...], list[Palavra]] = {}
    for registro in _tesseract(imagem, "tsv").splitlines()[1:]:
        c = registro.split("\t")
        if len(c) == 12 and c[11].strip():
            palavra = (int(c[6]), int(c[7]), int(c[8]), int(c[9]), c[11])
            linhas.setdefault(tuple(c[1:5]), []).append(palavra)
    return list(linhas.values())


def _reler(imagem: Any, palavras: list[Palavra], k: float, largura: int) -> str:
    """Relê só o trecho destas palavras, recortado da imagem original e ampliado."""
    from PIL import Image

    x0, y0 = min(p[0] for p in palavras), min(p[1] for p in palavras)
    x1, y1 = max(p[0] + p[2] for p in palavras), max(p[1] + p[3] for p in palavras)
    folga = (y1 - y0) * 0.3
    caixa = [round(v / k) for v in (x0 - folga, y0 - folga, x1 + folga, y1 + folga)]
    tira = imagem.crop((max(0, caixa[0]), max(0, caixa[1]), caixa[2], caixa[3]))
    altura = max(1, round(tira.height * largura / tira.width))
    return _tesseract(tira.resize((largura, altura), Image.LANCZOS))


def _cnpjs_validos(texto: str) -> list[str]:
    from apps.lookups.validators import is_valid_cnpj

    achados = (re.sub(r"\D", "", c) for c in CNPJ_RE.findall(texto))
    return [c for c in achados if is_valid_cnpj(c)]


def _digitos(texto: str) -> int:
    return len(re.sub(r"\D", "", texto))


def _ler_por_ocr(imagem: Any, giros: tuple[int, ...], codigo: str = "") -> tuple[str, str]:
    """(linha digitável, texto impresso) da imagem, por OCR em duas etapas.

    A página inteira em alta resolução não cabe no tempo da VM de produção (cada passada na
    página custa uns 4 s lá). Então a primeira, em baixa resolução, só acha onde está cada
    linha; a linha digitável e a do CNPJ são relidas recortadas e ampliadas. O recorte começa
    no primeiro grupo de dígitos: o logo e a barra do "033-7|" ao lado fazem o OCR trocar o
    primeiro dígito.
    """
    from PIL import Image

    k = 1500 / max(imagem.size)
    for giro in giros:
        virada = imagem.rotate(giro, expand=True) if giro else imagem
        tamanho = (round(virada.width * k), round(virada.height * k))
        linhas = _linhas_ocr(virada.resize(tamanho, Image.LANCZOS))
        texto = "\n".join(" ".join(p[4] for p in linha) for linha in linhas)
        for linha in linhas:
            frase = " ".join(p[4] for p in linha)
            # cada releitura custa 1 a 2 s na VM: só a linha do CNPJ que saiu ilegível
            if "CNPJ" in frase.upper() and _digitos(frase) >= 8 and not _cnpjs_validos(frase):
                texto += "\n" + _reler(virada, linha, k, 2600)
            if codigo or _digitos(frase) < 40:
                continue
            inicio = next((i for i, p in enumerate(linha) if _digitos(p[4]) >= 9), 0)
            codigo = _codigo_no_texto(_reler(virada, linha[inicio:], k, 1600))
        codigo = codigo or _codigo_no_texto(texto)
        if codigo or "CNPJ" in texto.upper():
            return codigo, texto
    return "", ""


def _ler_imagem(imagem: Any) -> tuple[str, str]:
    """(código, texto impresso): barras primeiro; o OCR dá a linha digitável e o beneficiário."""
    from PIL import ImageOps

    cinza = ImageOps.exif_transpose(imagem).convert("L")
    codigo, giro = _barras_na_imagem(cinza)
    try:
        # sem as barras para dizer o lado, tenta em pé e depois deitado (scan)
        por_ocr, texto = _ler_por_ocr(cinza, (0, 90, 270) if giro is None else (giro,), codigo)
    except FileNotFoundError:
        logger.warning("tesseract não instalado: boleto sem barras legíveis fica sem leitura")
        return codigo, ""
    return por_ocr or codigo, texto


# nome impresso logo antes do CNPJ: "FORTBRAS AUTOPECAS S.A. - CNPJ: 22.761.584/0001-50";
# o OCR às vezes troca letras do próprio "CNPJ"
BENEFICIARIO_RE = re.compile(
    r"([A-ZÀ-Ú&][A-ZÀ-Ú&. ]{2,80}?)\W{0,3}(?:CNP\S{0,2}\W{0,3})?"
    r"(\d{2}[.,]?\d{3}[.,]?\d{3}/\d{4}-\d{2})"
)


def _beneficiario(texto: str) -> tuple[str, str]:
    """(CNPJ, nome impresso) do beneficiário: o primeiro CNPJ válido que não é do grupo."""
    proprios = _empresas_do_grupo()
    nomes = {
        re.sub(r"\D", "", c): n.strip()
        for n, c in BENEFICIARIO_RE.findall(texto)
        if not n.startswith("CNP")  # linha só com "CNPJ: ..." não tem nome
    }
    for cnpj in _cnpjs_validos(texto):
        if cnpj not in proprios:
            return cnpj, nomes.get(cnpj, "")
    return "", ""


# ficha de compensação: Data do Documento | Nº do Documento | Espécie | Aceite | Data Process.
DOCUMENTO_RE = re.compile(r"\d{2}/\d{2}/\d{4}\s+(\S*\d\S*)\s[^\n]*?\d{2}/\d{2}/\d{4}")
NAO_E_DOCUMENTO_RE = re.compile(r"\d{2}/\d{2}/\d{4}|[\d.]+,\d{2}")  # outra data ou um valor
PARCELA_RE = re.compile(r"PARCELA\D{0,12}(\d{1,3})\s*(?:/|DE)\s*(\d{1,3})", re.IGNORECASE)


def _documento(texto: str) -> dict[str, str]:
    """Número do documento e parcela impressos: "50563651/1" é a parcela 1, "Parcela 2/3" a 2 de 3.

    Vazio no que o boleto não diz; quase nenhum informa o total de parcelas.
    """
    achados = (d for d in DOCUMENTO_RE.findall(texto) if not NAO_E_DOCUMENTO_RE.fullmatch(d))
    documento = next(achados, "")[:40]
    parcela, parcelas = "", ""
    de_n = PARCELA_RE.search(texto)
    sufixo = re.search(r"/(\d{1,3})$", documento)
    if de_n and 1 <= int(de_n[1]) <= int(de_n[2]):
        parcela, parcelas = str(int(de_n[1])), str(int(de_n[2]))
    elif sufixo and int(sufixo[1]) >= 1:
        parcela = str(int(sufixo[1]))
    return {"documento": documento, "parcela": parcela, "parcelas": parcelas}


def _empresas_do_grupo() -> set[str]:
    from apps.pricing_profile.models import Empresa

    return {re.sub(r"\D", "", c or "") for c in Empresa.objects.values_list("cnpj", flat=True)}


def extrair(conteudo: bytes, tipo: str) -> dict[str, str]:
    """Código, beneficiário (CNPJ e nome impresso), documento e parcela, sem conferir nada ainda.

    PDF: texto das 3 primeiras páginas. Foto e PDF escaneado (sem texto): código de barras
    ou linha digitável por OCR, e o beneficiário pelo texto que o OCR enxerga.
    """
    codigo, texto = "", ""
    try:
        if tipo == "application/pdf":
            from pypdf import PdfReader

            paginas = PdfReader(io.BytesIO(conteudo)).pages[:3]
            texto = "\n".join(p.extract_text() or "" for p in paginas)
            codigo = _codigo_no_texto(texto)
            if not codigo:  # escaneado: o boleto é a imagem da página
                for figura in (f for pagina in paginas for f in pagina.images):
                    codigo, texto = _ler_imagem(figura.image)
                    if codigo:
                        break
        else:
            from PIL import Image

            codigo, texto = _ler_imagem(Image.open(io.BytesIO(conteudo)))
    except Exception as exc:  # arquivo corrompido ou protegido: trata como "não li"
        logger.warning("Boleto por arquivo ilegível: %s", type(exc).__name__)
    cnpj, nome = _beneficiario(texto)
    return {
        "codigo": codigo,
        "beneficiario_cnpj": cnpj,
        "beneficiario_nome": nome,
        **_documento(texto),
    }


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

    Candidata = mesmo valor, ou fornecedor com o CNPJ do beneficiário. Se alguma tem o valor
    do boleto e vence até 3 dias dele, é a parcela deste boleto: só ela volta (``exata``), e
    as outras parcelas da mesma nota ficam de fora. ``beneficiario_confere``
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
    exatas = [
        d
        for d in candidatas
        if lido
        and lido.valor
        and lido.vencimento
        and d.amount == lido.valor
        and abs((d.due_date - lido.vencimento).days) <= 3
    ]
    candidatas = exatas or candidatas
    confere: dict[Any, bool | None] = {}
    for doc in candidatas[:5]:
        if not cnpj:
            confere[doc.id] = None
        elif doc.supplier_id in do_cnpj:
            confere[doc.id] = True
        else:
            confere[doc.id] = False if _tem_documento(doc.supplier_id) else None
    return {
        "ja_lancado": ja_lancado,
        "candidatas": candidatas[:5],
        "confere": confere,
        "exata": bool(exatas),
    }
