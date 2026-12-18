"""Persistência do manifesto: NF-e, eventos e entrada de compra a partir da distribuição."""
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from django.core.files.storage import default_storage

from apps.fiscal.models import EventoNotaRecebida, FiscalConfigModel, NFeEntrada, NotaRecebida
from apps.fiscal.proprio.manifesto import registrar_documento_nfe

AMOSTRAS = Path(__file__).parent / "amostras" / "recebidas"
CHAVE = "13261211111111000111550010000001231000001230"
EMPRESA = "12345678000195"
AMB = "producao"  # só nota de produção vira entrada de compra


def _xml(nome: str) -> bytes:
    return (AMOSTRAS / nome).read_bytes()


@pytest.fixture(autouse=True)
def storage_memoria(settings):
    settings.FISCAL_ENTRADA_AUTOMATICA_DESDE = date(2026, 1, 1)
    settings.STORAGES = {
        **settings.STORAGES,
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    }


def test_resumo_depois_completo_uma_nota_uma_entrada(tenant):
    registrar_documento_nfe(EMPRESA, AMB, "000000000000001", "resNFe", _xml("resNFe.xml"))
    nota = NotaRecebida.objects.get()
    assert not nota.xml_completo and nota.situacao == "autorizada"
    assert nota.emitente_cnpj == "11111111000111" and nota.valor_total == Decimal("1234.56")
    NotaRecebida.objects.update(manifestacao="ciencia")

    registrar_documento_nfe(EMPRESA, AMB, "000000000000002", "procNFe", _xml("procNFe_st.xml"))
    registrar_documento_nfe(EMPRESA, AMB, "000000000000002", "procNFe", _xml("procNFe_st.xml"))
    # resumo atrasado não rebaixa a nota completa
    registrar_documento_nfe(EMPRESA, AMB, "000000000000001", "resNFe", _xml("resNFe.xml"))

    nota = NotaRecebida.objects.get()
    assert nota.xml_completo and nota.manifestacao == "ciencia"
    assert nota.numero == "123" and nota.serie == "1"
    assert nota.caminho_xml == f"fiscal-proprio/recebidas/{AMB}/{CHAVE}-nfe.xml"
    assert default_storage.open(nota.caminho_xml).read() == _xml("procNFe_st.xml")
    entrada = NFeEntrada.objects.get()
    assert nota.nfe_entrada == entrada
    assert entrada.auto_imported and entrada.status == "importada"
    assert entrada.destinatario_cnpj == EMPRESA and entrada.xml_s3_key == nota.caminho_xml
    itens = list(entrada.itens.order_by("numero_item"))
    assert len(itens) == 2
    i1, i2 = itens
    assert i1.v_icms_st_ret == Decimal("13.00") and i1.v_bc_st_ret == Decimal("100.00")
    assert i1.p_st == Decimal("18.0000") and i1.v_icms_substituto == Decimal("5.00")
    assert i1.cst_icms == "60" and i1.cfop == "5405" and i1.cest == "0100100"
    assert i1.codigo_produto_nf == "P001" and i1.unidade_compra == "UN"
    assert i1.valor_unitario_com_tributos == i1.valor_unitario_bruto == Decimal(500)
    assert i1.valor_total_com_tributos == Decimal("1000.00")
    assert i2.csosn == "102" and i2.unidade_compra == "LT"


def test_cancelamento_antes_e_depois(tenant):
    ev = registrar_documento_nfe(
        EMPRESA, AMB, "000000000000001", "resEvento", _xml("resEvento_cancelamento.xml")
    )
    assert isinstance(ev, EventoNotaRecebida) and ev.nota is None
    registrar_documento_nfe(EMPRESA, AMB, "000000000000002", "resNFe", _xml("resNFe.xml"))
    nota = NotaRecebida.objects.get()
    assert nota.situacao == "cancelada"
    assert EventoNotaRecebida.objects.get().nota == nota

    # procNFe (autorizada) depois do cancelamento não volta a autorizada
    registrar_documento_nfe(EMPRESA, AMB, "000000000000003", "procNFe", _xml("procNFe_st.xml"))
    assert NotaRecebida.objects.get().situacao == "cancelada"


def test_cancelamento_depois_da_nota(tenant):
    registrar_documento_nfe(EMPRESA, AMB, "000000000000001", "resNFe", _xml("resNFe.xml"))
    registrar_documento_nfe(
        EMPRESA, AMB, "000000000000002", "procEvento", _xml("procEventoNFe_cancelamento.xml")
    )
    registrar_documento_nfe(
        EMPRESA, AMB, "000000000000002", "procEvento", _xml("procEventoNFe_cancelamento.xml")
    )
    nota = NotaRecebida.objects.get()
    assert nota.situacao == "cancelada"
    ev = EventoNotaRecebida.objects.get()
    assert ev.nota == nota and ev.tp_evento == "110111" and ev.origem == "distribuicao"
    assert ev.caminho_xml == f"fiscal-proprio/recebidas/{AMB}/{CHAVE}-110111-1.xml"
    assert default_storage.exists(ev.caminho_xml)


def test_entrada_existente_e_ligada(tenant):
    manual = NFeEntrada.objects.create(chave_acesso=CHAVE, numero="123", emitente_nome="X")
    registrar_documento_nfe(EMPRESA, AMB, "000000000000001", "procNFe", _xml("procNFe_st.xml"))
    assert NFeEntrada.objects.count() == 1
    manual.refresh_from_db()
    assert manual.destinatario_cnpj == EMPRESA and not manual.auto_imported
    assert NotaRecebida.objects.get().nfe_entrada == manual


def test_nota_de_outro_destinatario_nao_vira_entrada(tenant):
    registrar_documento_nfe("06637044000103", AMB, "1", "procNFe", _xml("procNFe_st.xml"))
    assert NotaRecebida.objects.get().nfe_entrada is None
    assert not NFeEntrada.objects.exists()


def test_ilegivel_e_desconhecido_sao_ignorados(tenant):
    assert registrar_documento_nfe(EMPRESA, AMB, "1", "resNFe", b"<lixo") is None
    assert registrar_documento_nfe(EMPRESA, AMB, "2", "desconhecido", b"<a/>") is None
    assert not NotaRecebida.objects.exists()


def test_homologacao_nao_vira_entrada(tenant):
    registrar_documento_nfe(EMPRESA, "homologacao", "1", "procNFe", _xml("procNFe_st.xml"))
    assert NotaRecebida.objects.get().xml_completo
    assert not NFeEntrada.objects.exists()


def test_reentrega_nao_regrava_o_arquivo(tenant, monkeypatch):
    registrar_documento_nfe(EMPRESA, AMB, "1", "procNFe", _xml("procNFe_st.xml"))
    monkeypatch.setattr(default_storage, "delete", lambda *_: pytest.fail("regravou"))
    registrar_documento_nfe(EMPRESA, AMB, "1", "procNFe", _xml("procNFe_st.xml"))
    assert NotaRecebida.objects.get().xml_completo


def test_empresa_nao_muda_na_atualizacao(tenant):
    registrar_documento_nfe(EMPRESA, AMB, "1", "resNFe", _xml("resNFe.xml"))
    registrar_documento_nfe("06637044000103", AMB, "2", "procNFe", _xml("procNFe_st.xml"))
    assert NotaRecebida.objects.get().empresa_cnpj == EMPRESA


def test_cancelamento_antes_do_procnfe_nao_cria_entrada(tenant):
    registrar_documento_nfe(
        EMPRESA, AMB, "1", "procEvento", _xml("procEventoNFe_cancelamento.xml")
    )
    registrar_documento_nfe(EMPRESA, AMB, "2", "procNFe", _xml("procNFe_st.xml"))
    nota = NotaRecebida.objects.get()
    assert nota.situacao == "cancelada" and nota.xml_completo and nota.nfe_entrada is None
    assert not NFeEntrada.objects.exists()


def test_cancelamento_depois_marca_a_entrada(tenant):
    registrar_documento_nfe(EMPRESA, AMB, "1", "procNFe", _xml("procNFe_st.xml"))
    entrada = NFeEntrada.objects.get()
    registrar_documento_nfe(
        EMPRESA, AMB, "2", "procEvento", _xml("procEventoNFe_cancelamento.xml")
    )
    entrada.refresh_from_db()
    assert "cancelada pelo emitente" in entrada.observacoes


def test_cancelamento_antes_liga_entrada_existente_sem_marcar_estoque_gerado(tenant):
    # entrada já com estoque: só log, nada de reverter
    manual = NFeEntrada.objects.create(chave_acesso=CHAVE, estoque_gerado=True, status="estoque_gerado")
    registrar_documento_nfe(
        EMPRESA, AMB, "1", "procEvento", _xml("procEventoNFe_cancelamento.xml")
    )
    registrar_documento_nfe(EMPRESA, AMB, "2", "procNFe", _xml("procNFe_st.xml"))
    manual.refresh_from_db()
    assert manual.estoque_gerado and manual.observacoes == ""


def test_liga_entrada_existente_por_emitente_numero_serie(tenant):
    manual = NFeEntrada.objects.create(
        chave_acesso="", numero="123", serie="1", emitente_cnpj="11111111000111"
    )
    registrar_documento_nfe(EMPRESA, AMB, "1", "procNFe", _xml("procNFe_st.xml"))
    assert NFeEntrada.objects.count() == 1
    assert NotaRecebida.objects.get().nfe_entrada == manual


def test_nota_anterior_a_data_de_corte_nao_cria_entrada(tenant, settings):
    settings.FISCAL_ENTRADA_AUTOMATICA_DESDE = date(2026, 12, 11)
    registrar_documento_nfe(EMPRESA, AMB, "1", "procNFe", _xml("procNFe_st.xml"))
    assert not NFeEntrada.objects.exists()
    # entrada já existente continua sendo ligada
    manual = NFeEntrada.objects.create(chave_acesso=CHAVE)
    registrar_documento_nfe(EMPRESA, AMB, "2", "procNFe", _xml("procNFe_st.xml"))
    assert NotaRecebida.objects.get().nfe_entrada == manual


def test_destinatario_do_grupo_vira_a_empresa_da_nota(tenant):
    FiscalConfigModel.objects.create(cnpj=EMPRESA, razao_social="DS Car", environment="producao")
    registrar_documento_nfe("06637044000103", AMB, "1", "procNFe", _xml("procNFe_st.xml"))
    nota = NotaRecebida.objects.get()
    assert nota.empresa_cnpj == EMPRESA and nota.nfe_entrada is not None
