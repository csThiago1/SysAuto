"""NFS-e emitidas fora do ERP: importação pelo ADN, lista, arquivos e travas."""
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from apps.accounts_payable.models import PayableDocument
from apps.accounts_receivable.models import ReceivableDocument
from apps.fiscal.exceptions import FiscalInvalidStatus
from apps.fiscal.models import FiscalDocument, NotaRecebida
from apps.fiscal.proprio import manifesto
from apps.fiscal.proprio.manifesto import registrar_documento_nfse
from apps.fiscal.services.fiscal_service import FiscalService
from apps.fiscal.services.resumo_fiscal import ResumoFiscalService

AMOSTRAS = Path(__file__).parent / "amostras" / "recebidas"
CNPJ = "12345678000195"
CHAVE = "1302603221234567800019500000000000012612000020OQC2"
NOVA = "1302603221234567800019500000000000012612000021OQC3"
URL = "/api/v1/fiscal/documents/"

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def storage(settings):
    settings.STORAGES = {
        **settings.STORAGES,
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    }


def _xml(chave: str = CHAVE, *trocas: tuple[str, str]) -> bytes:
    xml = (AMOSTRAS / "nfse_prestador.xml").read_text().replace(CHAVE, chave)
    for de, para in trocas:
        assert de in xml
        xml = xml.replace(de, para)
    return xml.encode()


def _importar(xml: bytes | None = None, tipo: str = "NFSE"):
    return registrar_documento_nfse(CNPJ, "producao", "1", tipo, xml or _xml())


def _evento(nome: str = "evento_nfse_cancelamento.xml", chave: str = CHAVE) -> bytes:
    recebida = "1302603221111111100011100000000000012612000020OQC2"
    return (AMOSTRAS / nome).read_bytes().replace(recebida.encode(), chave.encode())


def test_importa_como_historico_sem_financeiro(fiscal_config):
    com_iss = ("<vLiq>", "<vISSQN>0.05</vISSQN><vLiq>")
    _importar(_xml(CHAVE, com_iss))
    _importar(_xml(CHAVE, com_iss))  # a Receita pode entregar de novo
    doc = FiscalDocument.objects.get()
    assert doc.importada and doc.status == "authorized" and doc.environment == "producao"
    assert (doc.number, doc.series, doc.total_value) == ("1", "2", Decimal("1.00"))
    assert doc.destinatario_nome == "SAMUEL DA SILVA CAMPOS - ME"
    assert doc.created_at == datetime(2026, 12, 17, 1, 9, 42, tzinfo=timezone.utc)
    assert doc.itens.get().valor_iss == Decimal("0.05")
    assert not NotaRecebida.objects.exists()
    assert not PayableDocument.objects.exists() and not ReceivableDocument.objects.exists()


def test_resumo_usa_a_data_de_emissao(fiscal_config):
    _importar(_xml(CHAVE, ("<dhEmi>2026-12-16", "<dhEmi>2026-03-16")))
    assert ResumoFiscalService.get_monthly_summary(2026, 3)["nfse"]["count"] == 1
    assert ResumoFiscalService.get_monthly_summary(2026, 12)["nfse"]["count"] == 0


@pytest.mark.parametrize("campos", [
    {"status": "authorized", "key": CHAVE},
    {"status": "pending", "payload_enviado": {"serie_dps": "2", "numero_dps": "1"}},
])
def test_nota_do_proprio_erp_nao_duplica(fiscal_config, campos):
    fiscal_config.cnpj = CNPJ
    fiscal_config.save()
    FiscalDocument.objects.create(
        document_type="nfse", environment="producao", config=fiscal_config, ref="r1",
        manual_reason="teste", **campos,
    )
    assert _importar() is None
    assert FiscalDocument.objects.count() == 1


def test_cancelamento_e_substituicao(fiscal_config):
    _importar()
    _importar(_xml(NOVA, ("<toma>", f"<subst><chSubstda>{CHAVE}</chSubstda></subst><toma>")))
    _importar(_evento(), "EVENTO")
    velha, nova = FiscalDocument.objects.get(key=CHAVE), FiscalDocument.objects.get(key=NOVA)
    assert velha.status == "cancelled" and velha.cancelled_at
    assert velha.substituida_por == nova and nova.status == "authorized"


@pytest.mark.parametrize("codigo", ["e105104", "e305101"])
def test_cancelamento_deferido_ou_de_oficio(fiscal_config, codigo):
    _importar()
    _importar(_evento().replace(b"e101101", codigo.encode()), "EVENTO")
    assert FiscalDocument.objects.get().status == "cancelled"


def test_nota_do_erp_substituida_no_portal_nao_soma_duas_vezes(fiscal_config, monkeypatch):
    regravadas = []
    monkeypatch.setattr(manifesto, "regravar_danfse", lambda d, s: regravadas.append((d.key, s)))
    FiscalDocument.objects.create(
        document_type="nfse", environment="producao", config=fiscal_config, ref="r1",
        manual_reason="teste", status="authorized", key=CHAVE,
    )
    _importar(_xml(CHAVE, ("<vLiq>", "<vISSQN>0.05</vISSQN><vLiq>")))
    _importar(_xml(NOVA, ("<toma>", f"<subst><chSubstda>{CHAVE}</chSubstda></subst><toma>")))
    _importar(_evento().replace(b"e101101", b"e105102"), "EVENTO")
    do_erp = FiscalDocument.objects.get(ref="r1")
    assert do_erp.status == "cancelled" and do_erp.substituida_por.key == NOVA
    assert do_erp.itens.get().valor_iss == Decimal("0.05") and not do_erp.importada
    assert regravadas == [(CHAVE, "substituida")]


def test_nota_entre_empresas_do_grupo_cancela_dos_dois_lados(fiscal_config):
    _importar()
    registrar_documento_nfse("99999999000191", "producao", "1", "NFSE", _xml())
    _importar(_evento(), "EVENTO")
    assert FiscalDocument.objects.get().status == "cancelled"
    assert NotaRecebida.objects.get().situacao == "cancelada"


def test_nota_emitida_pela_empresa_como_tomadora_e_recebida(fiscal_config):
    _importar(_xml(CHAVE, ("<CNPJ>99999999000191", f"<CNPJ>{CNPJ}")))
    assert NotaRecebida.objects.count() == 1 and not FiscalDocument.objects.exists()


def test_lista_filtra_e_totaliza(fiscal_config, manager_client):
    _importar()
    _importar(_xml(NOVA, ("<dhEmi>2026-12-16", "<dhEmi>2026-03-16"), ("SAMUEL DA", "MARIA DA")))
    linhas = manager_client.get(URL, {"de": "2026-12-01", "ate": "2026-12-31"}).json()["results"]
    assert [x["key"] for x in linhas] == [CHAVE]
    assert linhas[0]["importada"] and linhas[0]["pdf_url"] and linhas[0]["xml_url"]
    assert manager_client.get(URL, {"busca": "maria"}).json()["count"] == 1
    _importar(_evento(), "EVENTO")
    totais = {"pending": 0, "authorized": 1, "rejected": 0, "cancelled": 1}
    assert manager_client.get(f"{URL}totais/").json() == totais
    assert manager_client.get(f"{URL}totais/", {"busca": "maria"}).json()["cancelled"] == 0


def test_pdf_na_hora_e_xml(fiscal_config, manager_client):
    doc = _importar()
    pdf = manager_client.get(f"{URL}{doc.pk}/file/pdf/")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert manager_client.get(f"{URL}{doc.pk}/file/xml/").content == _xml()


def test_so_consulta(fiscal_config, manager_client, admin_client):
    doc = _importar()
    with pytest.raises(FiscalInvalidStatus, match="fora do ERP"):
        FiscalService.cancel(doc, "justificativa com tamanho")
    email = manager_client.post(f"{URL}{doc.pk}/send-email/", {"emails": ["a@b.com"]}, format="json")
    subst = admin_client.post(
        "/api/v1/fiscal/nfse/substituir/", {"chave_nfse_substituida": CHAVE}, format="json"
    )
    assert email.status_code == subst.status_code == 400
    assert "fora do ERP" in str(email.json()) and "fora do ERP" in str(subst.json())
