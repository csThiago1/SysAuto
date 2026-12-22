"""Boleto lido de arquivo: dígito verificador, conta candidata e alerta de beneficiário."""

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
        impresso = {
            "linha_digitavel": self.linha if linha is None else linha,
            "beneficiario_nome": "QUEM RECEBE",
            "beneficiario_cnpj": cnpj,
        }
        arquivo = SimpleUploadedFile("boleto.pdf", b"%PDF-1.4", content_type="application/pdf")
        with patch.object(boleto, "transcrever", return_value=impresso):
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
