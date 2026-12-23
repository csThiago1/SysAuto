"""Botão "Gerar financeiro" das notas recebidas (POST /fiscal/notas-recebidas/{id}/financeiro/)."""

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage

from apps.accounts_payable.models import DocumentStatus, PayableCategory, PayableDocument
from apps.accounts_payable.services import PayableDocumentService, supplier_from_name
from apps.accounts_payable.tests.test_da_nota import AMOSTRAS, EMPRESA, _nfe, _proc
from apps.fiscal.models import NotaRecebida
from apps.fiscal.proprio.manifesto import registrar_documento_nfse
from apps.fiscal.tests.proprio.conftest import _cliente_api

BASE = "/api/v1/fiscal/notas-recebidas/"
VENCIMENTOS = ["2027-01-10", "2027-02-10", "2027-03-15"]


@pytest.fixture(autouse=True)
def ambiente(settings):
    settings.FISCAL_ENTRADA_AUTOMATICA_DESDE = date(2030, 1, 1)
    settings.AP_AUTOMATICO_DESDE = None  # produção hoje: nada nasce sozinho
    settings.STORAGES = {
        **settings.STORAGES,
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    }


@pytest.fixture
def cliente(tenant, settings):
    return _cliente_api("CONSULTANT", settings)


def _url() -> str:
    return f"{BASE}{NotaRecebida.objects.get().pk}/financeiro/"


def test_propoe_e_gera_uma_conta_por_parcela(cliente):
    _nfe(_proc())
    proposta = cliente.get(_url()).json()
    assert [(p["numero"], p["vencimento"], p["valor"]) for p in proposta["parcelas"]] == [
        ("001", "2027-01-10", "400.00"),
        ("002", "2027-02-10", "400.00"),
        ("003", "2027-03-10", "434.56"),
    ]
    assert proposta["parecidas"] == []
    categoria = PayableCategory.objects.create(name="PEÇAS")

    r = cliente.post(
        _url(), {"vencimentos": VENCIMENTOS, "category_id": str(categoria.pk)}, format="json"
    )

    assert r.status_code == 201, r.content
    contas = list(PayableDocument.objects.order_by("due_date"))
    assert [(c.document_number, c.due_date, c.amount) for c in contas] == [
        ("123/001", date(2027, 1, 10), Decimal("400.00")),
        ("123/002", date(2027, 2, 10), Decimal("400.00")),
        ("123/003", date(2027, 3, 15), Decimal("434.56")),  # vencimento trocado na tela
    ]
    assert all(c.category == categoria and c.created_by and not c.needs_review for c in contas)
    assert r.json()["conta_a_pagar_id"] == str(contas[0].pk)
    assert cliente.get(BASE).json()["results"][0]["conta_a_pagar_id"] == str(contas[0].pk)


def test_nao_gera_duas_vezes_mas_gera_de_novo_se_cancelada(cliente):
    _nfe(_proc())
    assert cliente.post(_url(), {"vencimentos": VENCIMENTOS}, format="json").status_code == 201
    r = cliente.post(_url(), {"vencimentos": VENCIMENTOS}, format="json")
    assert r.status_code == 400 and r.json()["detail"] == "Esta nota já tem conta a pagar."
    assert PayableDocument.objects.count() == 3

    PayableDocument.objects.update(status=DocumentStatus.CANCELLED)
    assert cliente.get(BASE).json()["results"][0]["conta_a_pagar_id"] is None
    assert cliente.post(_url(), {"vencimentos": VENCIMENTOS}, format="json").status_code == 201
    assert PayableDocument.objects.count() == 6


def test_sem_parcelas_pede_o_vencimento(cliente):
    _nfe(_proc(cobr=False))
    assert cliente.get(_url()).json()["parcelas"] == [
        {"numero": "", "vencimento": None, "valor": "1234.56"}
    ]
    r = cliente.post(_url(), {"vencimentos": []}, format="json")
    assert r.status_code == 400
    r = cliente.post(_url(), {"vencimentos": VENCIMENTOS[:2]}, format="json")
    assert r.status_code == 400 and "vencimento" in r.json()["detail"]
    r = cliente.post(_url(), {"vencimentos": ["2027-01-20"]}, format="json")
    assert r.status_code == 201
    conta = PayableDocument.objects.get()
    assert (conta.amount, conta.due_date) == (Decimal("1234.56"), date(2027, 1, 20))


def test_nfse_usa_o_valor_liquido(cliente):
    xml = (AMOSTRAS / "nfse_tomador.xml").read_text().replace(
        "<vLiq>1.00</vLiq>", "<vLiq>0.95</vLiq>"
    )
    registrar_documento_nfse(EMPRESA, "producao", "1", "NFSE", xml.encode())
    r = cliente.post(_url(), {"vencimentos": ["2027-01-05"]}, format="json")
    assert r.status_code == 201, r.content
    assert PayableDocument.objects.get().amount == Decimal("0.95")


@pytest.mark.parametrize(
    ("mudanca", "mensagem"),
    [
        ({"situacao": "cancelada"}, "Nota cancelada não gera financeiro."),
        ({"ambiente": "homologacao"}, "Nota de homologação não gera financeiro."),
        ({"empresa_cnpj": "99999999000199"}, "Esta nota não é uma compra da empresa."),
        ({"manifestacao": "desconhecida"}, "Operação desconhecida: a nota não gera financeiro."),
        ({"manifestacao": "nao_realizada"},
         "Operação não realizada: a nota não gera financeiro."),
    ],
)
def test_recusa_nota_que_nao_se_paga(cliente, mudanca, mensagem):
    _nfe(_proc())
    NotaRecebida.objects.update(**mudanca)
    for r in (cliente.get(_url()),
              cliente.post(_url(), {"vencimentos": VENCIMENTOS}, format="json")):
        assert r.status_code == 400 and r.json()["detail"] == mensagem
    assert not PayableDocument.objects.exists()


@pytest.mark.parametrize(
    ("de", "para"),
    [(b"</ide>", b"<finNFe>4</finNFe></ide>"),
     (b"</total>", b"</total><pag><detPag><tPag>90</tPag><vPag>0.00</vPag></detPag></pag>")],
)
def test_devolucao_e_bonificacao_nao_geram(cliente, de, para):
    xml = _proc(cobr=False)
    assert de in xml
    _nfe(xml.replace(de, para))
    r = cliente.post(_url(), {"vencimentos": ["2027-01-10"]}, format="json")
    assert r.status_code == 400 and "sem pagamento" in r.json()["detail"]
    assert not PayableDocument.objects.exists()


def test_entrada_invalida_da_400(cliente):
    _nfe(_proc())
    r = cliente.post(
        _url(), {"vencimentos": VENCIMENTOS, "category_id": str(uuid4())}, format="json"
    )
    assert r.status_code == 400 and "Categoria" in r.json()["detail"]
    assert not PayableDocument.objects.exists()

    nota = NotaRecebida.objects.get()
    nota.caminho_xml = default_storage.save("fiscal-proprio/recebidas/x.xml", ContentFile(b"<a/>"))
    nota.save()
    assert cliente.get(_url()).status_code == 400


def _conta(numero: str, valor: str, vencimento: date) -> str:
    """Conta lançada à mão, sem ligação com a nota (como as importadas do findscar)."""
    return str(PayableDocumentService.create_payable(
        supplier_id=str(supplier_from_name("FORNECEDOR").pk), description="x", amount=valor,
        due_date=vencimento, competence_date=vencimento, document_number=numero, user=None,
    ).pk)


def test_avisa_mesmo_valor_quando_a_nota_nao_traz_vencimento(cliente):
    _nfe(_proc(cobr=False))
    igual = _conta("", "1234.56", date(2027, 1, 5))
    _conta("", "1234.57", date(2027, 1, 5))
    assert [p["id"] for p in cliente.get(_url()).json()["parecidas"]] == [igual]


def test_avisa_conta_parecida(cliente):
    """Conta importada do findscar com o número da nota, ou o mesmo valor e vencimento."""
    _nfe(_proc())
    conta = _conta
    por_numero = conta("000123/1", "10", date(2027, 1, 5))
    por_valor = conta("", "400.00", date(2027, 1, 10))
    conta("1234/1", "10", date(2027, 1, 5))
    conta("9/123", "10", date(2027, 1, 5))
    conta("123/1", "10", date(2028, 1, 5))

    parecidas = cliente.get(_url()).json()["parecidas"]
    assert [p["id"] for p in parecidas] == [por_valor, por_numero]
    assert parecidas[0]["fornecedor"] == "FORNECEDOR"


def test_almoxarife_nao_gera(tenant, settings):
    _nfe(_proc())
    r = _cliente_api("STOREKEEPER", settings).post(
        _url(), {"vencimentos": VENCIMENTOS}, format="json"
    )
    assert r.status_code == 403
