"""Boleto lido de arquivo: dígito verificador, conta candidata e alerta de beneficiário."""

import shutil
import unittest
from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.accounts_payable import boleto
from apps.accounts_payable.services import supplier_from_cnpj
from apps.accounts_payable.tests.test_dia_a_dia import Base

URL = "/api/v1/accounts-payable/documents/read-boleto/"
CNPJ_NOTA, CNPJ_OUTRO = "11222333000181", "99888777000166"


def montar_linha(fator: str = "1667", valor: str = "0000123456") -> str:
    """Banco 237, R$ 1.234,56, vence 21/12/2026: mesmo boleto do teste do web."""
    livre = "3381286008267713966000063"
    sem_dv = f"2379{fator}{valor}{livre}"
    dv = boleto._dv_barras(sem_dv[:4] + "0" + sem_dv[4:])
    barras = f"2379{dv}{fator}{valor}{livre}"

    def mod10(campo: str) -> int:
        soma, peso = 0, 2
        for d in reversed(campo):
            p = int(d) * peso
            soma += p - 9 if p > 9 else p
            peso = 1 if peso == 2 else 2
        return (10 - soma % 10) % 10

    c1, c2, c3 = barras[:4] + barras[19:24], barras[24:34], barras[34:44]
    return f"{c1}{mod10(c1)}{c2}{mod10(c2)}{c3}{mod10(c3)}{barras[4]}{barras[5:19]}"


class LerCodigoTestCase(Base):
    def test_le_valor_e_vencimento(self) -> None:
        lido = boleto.ler_codigo(montar_linha())
        assert lido is not None
        assert (lido.valor, lido.vencimento) == (Decimal("1234.56"), date(2026, 12, 21))

    def test_digito_trocado_nao_passa(self) -> None:
        linha = montar_linha()
        errada = linha[:12] + str((int(linha[12]) + 1) % 10) + linha[13:]
        assert boleto.ler_codigo(errada) is None
        assert boleto.ler_codigo("123") is None

    def test_codigo_de_barras_vira_linha_digitavel(self) -> None:
        linha = montar_linha()
        barras = linha[:4] + linha[32:47] + linha[4:9] + linha[10:20] + linha[21:31]
        lido = boleto.ler_codigo(barras)
        assert lido is not None and lido.codigo == linha


class ExtrairTestCase(Base):
    """Arquivo de verdade: PDF com texto e imagem com código de barras, sem IA."""

    def test_pdf_acha_a_linha_e_o_cnpj_do_beneficiario(self) -> None:
        from fpdf import FPDF

        from apps.pricing_profile.models import Empresa

        Empresa.objects.create(
            cnpj="99888777000166", nome_fantasia="DS CAR", razao_social="D S CAR"
        )
        l = montar_linha()
        pdf = FPDF()
        pdf.add_page()
        pdf.set_font("helvetica", size=10)
        for texto in (
            "Pagador: D S CAR CENTRO AUTOMOTIVO LTDA CNPJ 99.888.777/0001-66",
            "Nosso numero 12345678901234567890123456789012345678901234567 Agencia 1234-5",
            "Beneficiario: FORNECEDOR DE PECAS LTDA CNPJ 11.222.333/0001-81",
            f"237-2 {l[:5]}.{l[5:10]} {l[10:15]}.{l[15:21]} {l[21:26]}.{l[26:32]} {l[32]} {l[33:]}",
        ):
            pdf.cell(0, 8, texto, new_x="LMARGIN", new_y="NEXT")
        achado = boleto.extrair(bytes(pdf.output()), "application/pdf")
        assert achado == {
            "codigo": l,
            "beneficiario_cnpj": CNPJ_NOTA,
            "beneficiario_nome": "FORNECEDOR DE PECAS LTDA",
            "documento": "",
            "parcela": "",
            "parcelas": "",
        }

    def test_foto_le_o_codigo_de_barras(self) -> None:
        import io

        import numpy as np
        import zxingcpp
        from PIL import Image

        l = montar_linha()
        barras = l[:4] + l[32:47] + l[4:9] + l[10:20] + l[21:31]
        barra = zxingcpp.create_barcode(barras, zxingcpp.BarcodeFormat.ITF).to_image(scale=3)
        # como numa foto: o código no meio de uma folha, levemente torto
        folha = Image.new("L", (1800, 900), 255)
        folha.paste(Image.fromarray(np.asarray(barra)), (200, 350))
        saida = io.BytesIO()
        folha.rotate(4, fillcolor=255).save(saida, "JPEG", quality=70)
        achado = boleto.extrair(saida.getvalue(), "image/jpeg")
        assert boleto.ler_codigo(achado["codigo"]).codigo == l

    def test_pdf_escaneado_le_o_codigo_de_barras_da_imagem(self) -> None:
        import numpy as np
        import zxingcpp
        from fpdf import FPDF
        from PIL import Image

        l = montar_linha()
        barras = l[:4] + l[32:47] + l[4:9] + l[10:20] + l[21:31]
        barra = zxingcpp.create_barcode(barras, zxingcpp.BarcodeFormat.ITF).to_image(scale=3)
        folha = Image.new("L", (1800, 900), 255)
        folha.paste(Image.fromarray(np.asarray(barra)), (200, 350))
        pdf = FPDF()
        pdf.add_page()
        pdf.image(folha, x=10, y=10, w=180)
        achado = boleto.extrair(bytes(pdf.output()), "application/pdf")
        assert boleto.ler_codigo(achado["codigo"]).codigo == l

    @unittest.skipUnless(shutil.which("tesseract"), "precisa do tesseract instalado")
    def test_foto_sem_barras_le_a_linha_digitavel_por_ocr(self) -> None:
        import io

        from PIL import Image, ImageDraw, ImageFont

        l = montar_linha()
        folha = Image.new("L", (2000, 600), 255)
        ImageDraw.Draw(folha).text(
            (60, 120),
            "FORNECEDOR DE PECAS LTDA - CNPJ: 11.222.333/0001-81",
            font=ImageFont.load_default(size=30),
        )
        ImageDraw.Draw(folha).text(
            (60, 250),
            f"237-2  {l[:5]}.{l[5:10]} {l[10:15]}.{l[15:21]} {l[21:26]}.{l[26:32]} {l[32]} {l[33:]}",
            font=ImageFont.load_default(size=44),
        )
        saida = io.BytesIO()
        folha.save(saida, "JPEG", quality=80)
        assert boleto.extrair(saida.getvalue(), "image/jpeg") == {
            "codigo": l,
            "beneficiario_cnpj": CNPJ_NOTA,
            "beneficiario_nome": "FORNECEDOR DE PECAS LTDA",
            "documento": "",
            "parcela": "",
            "parcelas": "",
        }

    def test_arquivo_ilegivel_volta_vazio(self) -> None:
        assert boleto.extrair(b"lixo", "application/pdf")["codigo"] == ""

    def test_documento_e_parcela_impressos(self) -> None:
        ficha = "110,69 23/12/2026 50563651/1 DM S 23/12/2026 110,69"
        assert boleto._documento(ficha) == {
            "documento": "50563651/1",
            "parcela": "1",
            "parcelas": "",
        }
        assert boleto._documento("NF 123 Parcela 02 de 03")["parcelas"] == "3"
        assert boleto._documento("vence 20/01/2027 110,69 emitido 23/12/2026")["documento"] == ""


class ReadBoletoTestCase(Base):
    def setUp(self) -> None:
        super().setUp()
        self.client = APIClient()
        self.client.defaults["SERVER_NAME"] = self.domain.domain
        self.client.defaults["HTTP_HOST"] = self.domain.domain
        self.client.force_authenticate(user=self.user, token={"role": "CONSULTANT"})
        self.supplier = supplier_from_cnpj(CNPJ_NOTA, "FORNECEDOR DA NOTA")
        self.linha = montar_linha()

    def _post(self, cnpj: str, linha: str | None = None):
        impresso = {"codigo": self.linha if linha is None else linha, "beneficiario_cnpj": cnpj}
        arquivo = SimpleUploadedFile("boleto.pdf", b"%PDF-1.4", content_type="application/pdf")
        with patch.object(boleto, "extrair", return_value=impresso):
            return self.client.post(URL, {"file": arquivo}, format="multipart")

    def test_aponta_a_conta_da_nota(self) -> None:
        conta = self._doc("1234.56")
        outra_parcela = self._doc("50.00")  # mesmo fornecedor: entra, depois da de valor igual
        self.supplier = supplier_from_cnpj(CNPJ_OUTRO, "OUTRO FORNECEDOR")
        self._doc("50.00")  # outro valor, outro fornecedor: fora
        resp = self._post(CNPJ_NOTA)
        assert resp.status_code == 200, resp.content
        assert resp.data["valido"] is True and resp.data["valor"] == "1234.56"
        assert [c["id"] for c in resp.data["candidatas"]] == [str(conta.id), str(outra_parcela.id)]
        assert resp.data["candidatas"][0]["beneficiario_confere"] is True
        assert resp.data["beneficiario_nome"] == "FORNECEDOR DA NOTA"

    def test_aponta_so_a_parcela_do_boleto(self) -> None:
        self._doc("1234.56", due_date=date(2026, 11, 21))  # parcela anterior da mesma nota
        desta = self._doc("1234.56", due_date=date(2026, 12, 22))  # boleto vence 21/12
        resp = self._post(CNPJ_NOTA)
        assert resp.data["exata"] is True
        assert [c["id"] for c in resp.data["candidatas"]] == [str(desta.id)]

    def test_beneficiario_diferente_do_fornecedor_alerta(self) -> None:
        self._doc("1234.56")
        resp = self._post(CNPJ_OUTRO)
        assert resp.data["candidatas"][0]["beneficiario_confere"] is False

    def test_boleto_ja_lancado(self) -> None:
        conta = self._doc("1234.56", barcode=self.linha)
        resp = self._post(CNPJ_NOTA)
        assert resp.data["ja_lancado"]["id"] == str(conta.id)
        assert resp.data["candidatas"] == []

    def test_leitura_errada_volta_invalida_sem_candidata_por_valor(self) -> None:
        self._doc("1234.56")
        resp = self._post("", linha="1" * 47)
        assert resp.data["valido"] is False and resp.data["candidatas"] == []

    def test_recusa_tipo_de_arquivo(self) -> None:
        arquivo = SimpleUploadedFile("x.txt", b"oi", content_type="text/plain")
        assert self.client.post(URL, {"file": arquivo}, format="multipart").status_code == 400
