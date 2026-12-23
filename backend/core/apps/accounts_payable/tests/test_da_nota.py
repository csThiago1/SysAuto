"""Conta a pagar nascendo da nota recebida pelo manifesto."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from apps.accounts_payable.models import PayableDocument
from apps.fiscal.models import NotaRecebida
from apps.fiscal.proprio.leitura_recebidas import ler_proc_nfe
from apps.fiscal.proprio.manifesto import registrar_documento_nfe, registrar_documento_nfse

AMOSTRAS = Path(__file__).resolve().parents[2] / "fiscal" / "tests" / "proprio" / "amostras" / "recebidas"
EMPRESA = "12345678000195"
COBR = (
    "<cobr><fat><nFat>123</nFat></fat>"
    "<dup><nDup>001</nDup><dVenc>2027-01-10</dVenc><vDup>400.00</vDup></dup>"
    "<dup><nDup>002</nDup><dVenc>2027-02-10</dVenc><vDup>400.00</vDup></dup>"
    "<dup><nDup>003</nDup><dVenc>2027-03-10</dVenc><vDup>434.56</vDup></dup></cobr>"
)


def _proc(cobr: bool = True) -> bytes:
    xml = (AMOSTRAS / "procNFe_st.xml").read_text()
    return (xml.replace("</total>", "</total>" + COBR) if cobr else xml).encode()


@pytest.fixture(autouse=True)
def ambiente(settings):
    settings.FISCAL_ENTRADA_AUTOMATICA_DESDE = date(2026, 1, 1)
    settings.AP_AUTOMATICO_DESDE = date(2026, 12, 1)
    settings.STORAGES = {
        **settings.STORAGES,
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    }


def _nfe(xml: bytes, amb: str = "producao", nsu: str = "000000000000001") -> None:
    registrar_documento_nfe(EMPRESA, amb, nsu, "procNFe", xml)


def test_ler_proc_nfe_duplicatas():
    dados = ler_proc_nfe(_proc())
    assert [(d.numero, d.vencimento, d.valor) for d in dados.duplicatas] == [
        ("001", date(2027, 1, 10), Decimal("400.00")),
        ("002", date(2027, 2, 10), Decimal("400.00")),
        ("003", date(2027, 3, 10), Decimal("434.56")),
    ]


def test_nfe_com_tres_duplicatas(tenant):
    _nfe(_proc())
    contas = list(PayableDocument.objects.order_by("due_date"))
    assert [(c.due_date, c.amount, c.document_number) for c in contas] == [
        (date(2027, 1, 10), Decimal("400.00"), "123/001"),
        (date(2027, 2, 10), Decimal("400.00"), "123/002"),
        (date(2027, 3, 10), Decimal("434.56"), "123/003"),
    ]
    nota = NotaRecebida.objects.get()
    assert all(c.origin == "NFE_E" and c.nota_recebida == nota for c in contas)
    assert all(c.nfe_entrada_id == nota.nfe_entrada_id for c in contas)
    assert contas[0].supplier.full_name == "FORNECEDOR PECAS LTDA"
    assert not contas[0].needs_review


def test_reentrega_nao_duplica(tenant):
    _nfe(_proc())
    _nfe(_proc(), nsu="000000000000002")
    assert PayableDocument.objects.count() == 3


def test_sem_cobr_marca_conferencia(tenant):
    _nfe(_proc(cobr=False))
    conta = PayableDocument.objects.get()
    assert conta.amount == Decimal("1234.56") and conta.needs_review
    assert conta.due_date == date(2026, 12, 10)


@pytest.mark.parametrize(
    ("de", "para"),
    [("</ide>", "<finNFe>4</finNFe></ide>"),
     ("</total>", "</total><pag><detPag><tPag>90</tPag><vPag>0.00</vPag></detPag></pag>")],
)
def test_devolucao_e_bonificacao_nao_criam(tenant, de, para):
    xml = _proc(cobr=False).decode()
    assert de in xml
    _nfe(xml.replace(de, para).encode())
    assert NotaRecebida.objects.exists() and not PayableDocument.objects.exists()


def test_antes_do_corte_nao_cria(tenant, settings):
    settings.AP_AUTOMATICO_DESDE = date(2026, 12, 11)
    _nfe(_proc())
    assert not PayableDocument.objects.exists()


def test_sem_setting_nao_cria(tenant, settings):
    settings.AP_AUTOMATICO_DESDE = None
    _nfe(_proc())
    assert not PayableDocument.objects.exists()


def test_homologacao_nao_cria(tenant):
    _nfe(_proc(), amb="homologacao")
    assert not PayableDocument.objects.exists()


def test_cancelamento_cancela_abertas(tenant):
    _nfe(_proc())
    registrar_documento_nfe(
        EMPRESA, "producao", "000000000000009", "procEvento",
        (AMOSTRAS / "procEventoNFe_cancelamento.xml").read_bytes(),
    )
    assert set(PayableDocument.objects.values_list("status", flat=True)) == {"cancelled"}


def test_nfse_valor_liquido(tenant):
    xml = (AMOSTRAS / "nfse_tomador.xml").read_text().replace("<vLiq>1.00</vLiq>", "<vLiq>0.95</vLiq>")
    registrar_documento_nfse(EMPRESA, "producao", "1", "NFSE", xml.encode())
    registrar_documento_nfse(EMPRESA, "producao", "2", "NFSE", xml.encode())
    conta = PayableDocument.objects.get()
    assert conta.amount == Decimal("0.95") and conta.needs_review
    assert conta.due_date == date(2026, 12, 16)
