"""FiscalService com o emissor próprio de NF-e/NFC-e (emissor falso injetado, sem rede)."""
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.utils import timezone

from apps.fiscal.models import FiscalConfigModel, FiscalDocument, FiscalEvent
from apps.fiscal.proprio.nfse_nacional import NfseNacionalEmissor, RespostaEmissor
from apps.fiscal.services.fiscal_service import FiscalService
from apps.fiscal.tests.proprio.test_provedor import _autorizada, _fixa_2026

PROTOCOLO = "113260000000001"


def _ok(data: dict[str, Any], status: int = 200) -> RespostaEmissor:
    return RespostaEmissor(status_code=status, data=data, duration_ms=3)


class EmissorFalso:
    """Faz o papel do ``NfeSefazEmissor``: registra as chamadas e devolve respostas prontas."""

    def __init__(self) -> None:
        self.chamadas: list[tuple[str, Any]] = []
        self.modelos: list[str] = []
        self.emitir_respostas: list[str] = []  # "autorizado" | "rejeitado" | "timeout"
        self.validacoes: list[Any] = []

    def __call__(self, cls: Any, config: FiscalConfigModel, modelo: str) -> "EmissorFalso":
        self.modelos.append(modelo)
        return self

    def __enter__(self) -> "EmissorFalso":
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    ao_emitir: Any = None  # sonda chamada dentro do emitir (estado do banco no envio)
    recusa_validar: RespostaEmissor | None = None

    def validar(self, payload: dict, dados: Any) -> RespostaEmissor | None:
        self.validacoes.append(dados)
        return self.recusa_validar

    def emitir(self, payload: dict, dados: Any) -> RespostaEmissor:
        self.chamadas.append(("emitir", dados))
        if self.ao_emitir is not None:
            resposta = self.ao_emitir(payload, dados)
            if resposta is not None:
                return resposta
        tipo = self.emitir_respostas.pop(0) if self.emitir_respostas else "autorizado"
        if tipo == "timeout":
            return _ok(
                {"status": "processando_autorizacao", "chave_nfe": dados.chave,
                 "mensagem_sefaz": "Sem resposta da SEFAZ; consultando…"},
                202,
            )
        if tipo == "inutilizado":
            return _ok({
                "status": "erro_autorizacao",
                "mensagem_sefaz": "Rejeicao: NF-e ja esta inutilizada na Base de dados da SEFAZ",
                "erros": [{"codigo": "206", "mensagem": "Rejeicao: NF-e ja inutilizada"}],
            })
        if tipo == "rejeitado":
            return _ok({
                "status": "erro_autorizacao",
                "mensagem_sefaz": "Rejeicao: NCM inexistente",
                "erros": [{"codigo": "778", "mensagem": "Rejeicao: NCM inexistente"}],
            })
        base = f"fiscal-proprio/nfe/{dados.ambiente}/{dados.chave}-procNFe"
        return _ok({
            "status": "autorizado",
            "chave_nfe": dados.chave,
            "numero": str(dados.numero),
            "serie": dados.serie,
            "protocolo": PROTOCOLO,
            "caminho_xml_nota_fiscal": f"{base}.xml",
            "caminho_danfe": f"{base}.pdf",
            "mensagem_sefaz": "Autorizado o uso da NF-e",
        })

    consulta_217 = False

    def consultar(self, chave: str) -> RespostaEmissor:
        self.chamadas.append(("consultar", chave))
        if self.consulta_217:
            return _ok({"erros": [{"codigo": "217", "mensagem": "NF-e nao consta"}]}, 404)
        return _ok({"status": "processando_autorizacao", "chave_nfe": chave}, 202)

    def cancelar(self, chave: str, protocolo: str, justificativa: str, *, autorizada_em):
        self.chamadas.append(("cancelar", (chave, protocolo, autorizada_em)))
        return _ok({"status": "cancelado", "chave_nfe": chave,
                    "caminho_xml_cancelamento": f"fiscal-proprio/nfe/x/{chave}-110111.xml"})

    def carta_correcao(self, chave: str, texto: str, sequencia: int) -> RespostaEmissor:
        self.chamadas.append(("carta_correcao", (chave, texto, sequencia)))
        if getattr(self, "cce_573", False):
            return _ok({"status": "erro_carta_correcao", "sequencia_consumida": sequencia,
                        "erros": [{"codigo": "CCE_SEQUENCIA_DUPLICADA",
                                   "mensagem": "Já havia uma carta de correção com essa "
                                   "sequência registrada na SEFAZ; envie a carta de novo para "
                                   "registrar este texto."}]}, 422)
        return _ok({"status": "autorizado", "chave_nfe": chave, "sequencia": sequencia,
                    "protocolo": "113260000000099"})

    def inutilizar(self, serie: str, inicio: int, fim: int, justificativa: str, ano: int):
        self.chamadas.append(("inutilizar", (serie, inicio, fim, ano)))
        return _ok({"status": "autorizado", "protocolo": "113260000000055",
                    "caminho_xml": "fiscal-proprio/nfe/homologacao/x-procInutNFe.xml"})


@pytest.fixture
def emissor(monkeypatch) -> EmissorFalso:
    falso = EmissorFalso()
    monkeypatch.setattr(FiscalService, "_make_nfe_client", classmethod(falso))
    return falso


@pytest.fixture
def agendadas(monkeypatch) -> list[Any]:
    from apps.fiscal import tasks

    chamadas: list[Any] = []
    monkeypatch.setattr(
        tasks.poll_fiscal_document, "apply_async", lambda *a, **kw: chamadas.append((a, kw))
    )
    return chamadas


@pytest.fixture
def config_nfe(fiscal_config):
    """Emissor do Simples com endereço e IE; próxima NF-e = 7."""
    fiscal_config.inscricao_estadual = "042126762"
    fiscal_config.nfe_logradouro = "Av. Djalma Batista"
    fiscal_config.nfe_numero = "1661"
    fiscal_config.nfe_bairro = "Chapada"
    fiscal_config.nfe_municipio = "Manaus"
    fiscal_config.nfe_uf = "AM"
    fiscal_config.nfe_cep = "69050010"
    fiscal_config.seq_nfe = 7
    fiscal_config.save()
    fiscal_config.refresh_from_db()
    return fiscal_config


@pytest.fixture
def os_com_peca(os_particular):
    from apps.service_orders.models import ServiceOrderPart

    ServiceOrderPart.objects.create(
        service_order=os_particular, description="Parachoque dianteiro", part_number="PCH-1",
        ncm="87089990", quantity=Decimal("1"), unit_price=Decimal("100.00"),
    )
    return os_particular


def _doc_autorizado(config, autorizada_em, tipo: str = "nfe") -> FiscalDocument:
    return FiscalDocument.objects.create(
        document_type=tipo, status="authorized", ref=f"ref-{tipo}", config=config,
        manual_reason="teste", number="5", series="2", key="1" * 44, protocolo=PROTOCOLO,
        authorized_at=autorizada_em, environment=config.environment,
    )


@pytest.mark.django_db
def test_emit_nfe_da_os_autoriza(config_nfe, os_com_peca, emissor, agendadas):
    doc = FiscalService.emit_nfe(os_com_peca, config=config_nfe)

    assert doc.document_type == "nfe"
    assert doc.status == "authorized"
    assert len(doc.key) == 44 and doc.key.isdigit()
    assert doc.number == "7" and doc.series == "2"
    assert doc.protocolo == PROTOCOLO
    assert doc.caminho_xml.endswith("-procNFe.xml") and doc.caminho_pdf.endswith(".pdf")
    assert doc.authorized_at is not None
    assert doc.payload_enviado["cnf"] == doc.key[35:43]
    assert doc.total_value == Decimal("100.00")
    assert emissor.modelos == ["55"]
    _, dados = emissor.chamadas[0]
    assert (dados.modelo, dados.serie, dados.numero, dados.chave) == ("55", "2", 7, doc.key)
    assert dados.ambiente == "homologacao" and dados.emissao.tzinfo is not None
    config_nfe.refresh_from_db()
    assert config_nfe.seq_nfe == 8
    assert agendadas == []


@pytest.mark.django_db
def test_reemissao_reaproveita_numero_rejeitado(
    config_nfe, os_com_peca, emissor, agendadas, manager_client
):
    emissor.emitir_respostas = ["rejeitado", "autorizado"]
    rejeitada = FiscalService.emit_nfe(os_com_peca, config=config_nfe)
    assert rejeitada.status == "rejected"
    assert (rejeitada.number, rejeitada.series) == ("7", "2")
    assert rejeitada.natureza_rejeicao == "778"
    # número sem nota autorizada aparece nos documentos rejeitados (para inutilizar)
    r = manager_client.get("/api/v1/fiscal/documents/?document_type=nfe&status=rejected")
    assert [d["numero"] for d in r.json()["results"]] == ["7"]

    doc = FiscalService.emit_nfe(os_com_peca, config=config_nfe)

    assert doc.pk == rejeitada.pk
    assert doc.status == "authorized"
    assert (doc.number, doc.series, doc.key) == ("7", "2", rejeitada.key)
    assert doc.natureza_rejeicao == ""
    assert [d.numero for _, d in emissor.chamadas] == [7, 7]
    assert FiscalDocument.objects.count() == 1
    config_nfe.refresh_from_db()
    assert config_nfe.seq_nfe == 8

    # 539 (número já usado por outra chave na SEFAZ) e denegada não são reaproveitadas
    for campo, valor in (("natureza_rejeicao", "CHAVE_DIFERENTE"),
                         ("natureza_rejeicao", "205"),  # número já denegado
                         ("natureza_rejeicao", "206"),  # número já inutilizado (fora do ERP)
                         ("ultima_resposta", {"status": "denegado"})):
        doc.status = "rejected"
        setattr(doc, campo, valor)
        assert not FiscalService._reaproveitavel(doc, config_nfe)
        doc.natureza_rejeicao, doc.ultima_resposta = "", {}


@pytest.mark.django_db
def test_timeout_fica_pendente_e_agenda_consulta(
    config_nfe, os_com_peca, emissor, agendadas, django_capture_on_commit_callbacks
):
    emissor.emitir_respostas = ["timeout"]
    with django_capture_on_commit_callbacks(execute=False) as callbacks:
        doc = FiscalService.emit_nfe(os_com_peca, config=config_nfe)
    assert agendadas == []  # agendado só depois do commit (Redis fora não desfaz a nota)
    for callback in callbacks:
        callback()

    assert doc.status == "pending"
    assert doc.number == "7" and len(doc.key) == 44
    assert len(agendadas) == 1 and agendadas[0][1]["args"][0] == str(doc.pk)
    # nova tentativa devolve o mesmo pendente, sem número novo
    assert FiscalService.emit_nfe(os_com_peca, config=config_nfe).pk == doc.pk
    # a consulta agendada vai pela chave gravada
    FiscalService.consult(doc)
    assert emissor.chamadas[-1] == ("consultar", doc.key)
    config_nfe.refresh_from_db()
    assert config_nfe.seq_nfe == 8


@pytest.mark.django_db
def test_cancelamento_fora_de_24h_recusado(config_nfe, emissor):
    from apps.fiscal.exceptions import FiscalValidationError

    velho = _doc_autorizado(config_nfe, timezone.now() - timedelta(hours=25))
    with pytest.raises(FiscalValidationError, match="24 h"):
        FiscalService.cancel(velho, "Cancelamento de teste com justificativa")
    assert emissor.chamadas == []
    velho.refresh_from_db()
    assert velho.status == "authorized"

    recente = _doc_autorizado(config_nfe, timezone.now() - timedelta(hours=2), tipo="nfce")
    doc = FiscalService.cancel(recente, "Cancelamento de teste com justificativa")
    assert doc.status == "cancelled"
    assert doc.caminho_xml_cancelamento.endswith("-110111.xml")
    assert emissor.modelos == ["65"]
    assert emissor.chamadas == [("cancelar", ("1" * 44, PROTOCOLO, recente.authorized_at))]


@pytest.mark.django_db
def test_cce_incrementa_contador(config_nfe, emissor, manager_client):
    doc = _doc_autorizado(config_nfe, timezone.now())
    doc.cce_count = 2
    doc.save(update_fields=["cce_count"])

    r = manager_client.post(
        f"/api/v1/fiscal/documents/{doc.pk}/cce/",
        {"correcao": "Corrigir o endereço do destinatário"}, format="json",
    )

    assert r.status_code == 200
    assert r.json()["sequencia"] == 3
    assert emissor.chamadas == [
        ("carta_correcao", ("1" * 44, "Corrigir o endereço do destinatário", 3))
    ]
    doc.refresh_from_db()
    assert doc.cce_count == 3
    ev = FiscalEvent.objects.get(document=doc, event_type="CCE")
    assert ev.payload["sequencia"] == 3 and ev.http_status == 200


@pytest.mark.django_db
def test_inutilizacao_registra_evento(
    config_nfe, os_com_peca, emissor, agendadas, admin_client
):
    emissor.emitir_respostas = ["rejeitado", "autorizado"]
    rejeitada = FiscalService.emit_nfe(os_com_peca, config=config_nfe)
    assert rejeitada.number == "7"

    r = admin_client.post(
        "/api/v1/fiscal/nfe/inutilizacao/",
        {"serie": 2, "numero_inicial": 7, "numero_final": 7,
         "justificativa": "Numero rejeitado e abandonado"},
        format="json",
    )

    assert r.status_code == 200
    assert emissor.chamadas[-1] == ("inutilizar", ("2", 7, 7, timezone.now().year))
    ev = FiscalEvent.objects.get(event_type="INUTILIZACAO")
    assert ev.http_status == 200
    assert ev.payload["numero_inicial"] == 7 and ev.payload["modelo"] == "55"
    lista = admin_client.get("/api/v1/fiscal/nfe/inutilizacoes/").json()
    assert [i["payload"]["numero_final"] for i in lista] == [7]
    # número inutilizado não volta: a reemissão da OS tira número novo
    doc = FiscalService.emit_nfe(os_com_peca, config=config_nfe)
    assert doc.pk != rejeitada.pk and doc.number == "8"


@pytest.mark.django_db
def test_emit_nfce_manual(config_nfe, emissor, admin_client, agendadas):
    config_nfe.seq_nfce = 3
    config_nfe.save(update_fields=["seq_nfce"])
    item = {"descricao": "Peça", "ncm": "87089990", "quantidade": 2, "valor_unitario": "10.00"}

    r = admin_client.post(
        "/api/v1/fiscal/nfce/emit/", {"itens": [item], "forma_pagamento": "01"}, format="json"
    )

    assert r.status_code == 201, r.json()
    doc = FiscalDocument.objects.get()
    assert doc.document_type == "nfce" and doc.status == "authorized"
    assert (doc.number, doc.series) == ("3", "2")
    assert doc.key[20:22] == "65"
    assert doc.total_value == Decimal("20.00")
    assert doc.created_by is not None
    assert emissor.modelos == ["65"]


@pytest.mark.django_db
def test_faturar_os_com_pecas_emite_nfe(
    config_nfe, certificado_ativo, os_com_peca, empresa_teste, admin_client, monkeypatch,
    emissor, agendadas,
):
    from apps.service_orders.billing import BillingService

    _fixa_2026(monkeypatch)
    monkeypatch.setattr(NfseNacionalEmissor, "emit_nfse", lambda self, ref, p: _autorizada())
    monkeypatch.setattr(NfseNacionalEmissor, "consultar_retencoes", lambda s, m, c: [])
    os_com_peca.refresh_from_db()
    os_com_peca.services_total = Decimal("250.00")  # o save da peça recalcula os totais
    os_com_peca.save(update_fields=["services_total"])
    os_com_peca.destinatario = os_com_peca.customer

    items = BillingService.preview(os_com_peca)["items"]
    assert {i["category"] for i in items} == {"services", "parts"}
    user = admin_client.handler._force_user
    result = BillingService.bill(order=os_com_peca, items=items, user=user)

    assert result["summary"]["receivables_count"] == 2
    # sem plano de contas no teste: só o lançamento contábil pode reclamar
    assert [e for e in result["summary"]["fiscal_errors"] if "NF" in e] == []
    docs = {d.document_type: d for d in FiscalDocument.objects.all()}
    assert set(docs) == {"nfse", "nfe"}
    assert docs["nfe"].status == "authorized" and docs["nfe"].number == "7"
    assert docs["nfse"].status == "authorized"


@pytest.mark.django_db
def test_previa_danfe_sem_enviar(config_nfe, os_com_peca, manager_client, emissor, monkeypatch):
    from datetime import datetime, timezone as tz

    from apps.fiscal.services.nfe_builder import NFeBuilder

    # data fixa: a regra de IBS/CBS é por ano de emissão (só 2026 cadastrado)
    monkeypatch.setattr(timezone, "now", lambda: datetime(2026, 12, 18, 14, 0, tzinfo=tz.utc))
    itens = FiscalService._items_from_os(os_com_peca)
    tax = NFeBuilder.tax_config_from_fiscal_config(config_nfe)
    payload = NFeBuilder.build(itens, config_nfe, os_com_peca.customer, tax, "")

    r = manager_client.post("/api/v1/fiscal/nfe/danfe-preview/", payload, format="json")

    assert r.status_code == 200
    assert r["Content-Type"] == "application/pdf" and r.content.startswith(b"%PDF")
    assert emissor.chamadas == [] and FiscalDocument.objects.count() == 0
    config_nfe.refresh_from_db()
    assert config_nfe.seq_nfe == 7
    assert manager_client.post(
        "/api/v1/fiscal/nfe/danfe-preview/", {"items": []}, format="json"
    ).status_code == 400


@pytest.mark.django_db
def test_webhook_de_terceiro_nao_existe(admin_client):
    assert admin_client.post("/api/v1/fiscal/webhooks/terceiro/segredo/", {}).status_code == 404


@pytest.mark.django_db
def test_migracao_0016_tirou_colunas_do_provedor():
    from django.db import connection

    for modelo, coluna in [(FiscalConfigModel, "provedor_nfse"), (FiscalDocument, "provedor")]:
        with connection.cursor() as cur:
            cur.execute(
                "SELECT count(*) FROM information_schema.columns "
                "WHERE table_schema = current_schema() AND table_name = %s "
                "AND column_name IN (%s, 'focus_token')",
                [modelo._meta.db_table, coluna],
            )
            assert cur.fetchone()[0] == 0


@pytest.mark.django_db
def test_numero_ja_inutilizado_fora_do_erp_tira_numero_novo(
    config_nfe, os_com_peca, emissor, agendadas
):
    emissor.emitir_respostas = ["inutilizado", "autorizado"]
    rejeitada = FiscalService.emit_nfe(os_com_peca, config=config_nfe)
    assert rejeitada.status == "rejected" and rejeitada.natureza_rejeicao == "206"

    doc = FiscalService.emit_nfe(os_com_peca, config=config_nfe)

    assert doc.pk != rejeitada.pk
    assert (rejeitada.number, doc.number, doc.status) == ("7", "8", "authorized")


@pytest.mark.django_db
def test_emissao_trava_a_os_antes_de_procurar_nota_existente(
    config_nfe, os_com_peca, emissor, agendadas
):
    """Pedidos simultâneos: o 2º espera a trava da OS e então vê a NF-e do 1º."""
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    with CaptureQueriesContext(connection) as ctx:
        FiscalService.emit_nfe(os_com_peca, config=config_nfe)
    sqls = [q["sql"] for q in ctx.captured_queries]
    trava = next(i for i, q in enumerate(sqls) if "FOR UPDATE" in q and "service_order" in q
                 and "fiscal_document" not in q)
    # a busca que decide (travada) vem depois da trava da OS, na mesma transação da numeração
    busca = next(i for i, q in enumerate(sqls) if "fiscal_document" in q and "FOR UPDATE" in q)
    assert trava < busca
    # sequencial: a 2ª chamada recusa em vez de numerar de novo
    from apps.fiscal.exceptions import FiscalDocumentAlreadyAuthorized

    with pytest.raises(FiscalDocumentAlreadyAuthorized):
        FiscalService.emit_nfe(os_com_peca, config=config_nfe)
    config_nfe.refresh_from_db()
    assert config_nfe.seq_nfe == 8


@pytest.mark.django_db
def test_consulta_217_logo_apos_envio_mantem_pendente(config_nfe, emissor):
    doc = FiscalDocument.objects.create(
        document_type="nfe", status="pending", ref="ref-217", config=config_nfe,
        manual_reason="teste", number="7", series="2", key="1" * 44,
        environment=config_nfe.environment,
    )
    emissor.consulta_217 = True

    assert FiscalService.consult(doc).status == "pending"

    FiscalDocument.objects.filter(pk=doc.pk).update(
        updated_at=timezone.now() - timedelta(minutes=6)
    )
    doc.refresh_from_db()
    doc = FiscalService.consult(doc)
    assert doc.status == "rejected" and doc.natureza_rejeicao == "217"


@pytest.mark.django_db
def test_recusa_local_mostra_a_mensagem_do_emissor(config_nfe, os_com_peca, manager_client,
                                                   monkeypatch):
    def recusa(self, payload, dados):
        return _ok({"erros": [{"codigo": "XSD", "mensagem": "Campo cEAN inválido"}]}, 400)

    monkeypatch.setattr(EmissorFalso, "validar", recusa)
    falso = EmissorFalso()
    monkeypatch.setattr(FiscalService, "_make_nfe_client", classmethod(falso))

    r = manager_client.post(
        "/api/v1/fiscal/nfe/emit/", {"service_order_id": str(os_com_peca.pk)}, format="json"
    )

    assert r.status_code == 400
    assert r.json() == {"detail": "Campo cEAN inválido"}
    assert FiscalDocument.objects.count() == 0


# ── Trava de produção e guardas da inutilização (revisão final) ─────────────────────


@pytest.mark.django_db
def test_producao_travada_recusa_antes_de_numerar(config_nfe, os_com_peca, emissor, settings):
    from apps.fiscal.services.fiscal_service import FiscalValidationError

    settings.FISCAL_NFE_PRODUCAO_LIBERADA = False
    config_nfe.environment = "producao"
    config_nfe.save(update_fields=["environment"])

    with pytest.raises(FiscalValidationError, match="ainda não liberada em produção"):
        FiscalService.emit_nfe(os_com_peca, config=config_nfe)
    with pytest.raises(FiscalValidationError, match="ainda não liberada em produção"):
        FiscalService.inutilizar(config_nfe, "55", "2", 1, 1, "Numero abandonado por erro")

    config_nfe.refresh_from_db()
    assert config_nfe.seq_nfe == 7
    assert emissor.modelos == [] and not FiscalDocument.objects.exists()


@pytest.mark.django_db
def test_producao_liberada_segue(config_nfe, os_com_peca, emissor, agendadas, settings):
    settings.FISCAL_NFE_PRODUCAO_LIBERADA = True
    config_nfe.environment = "producao"
    config_nfe.save(update_fields=["environment"])

    doc = FiscalService.emit_nfe(os_com_peca, config=config_nfe)

    assert doc.status == "authorized" and doc.number == "7"


@pytest.mark.django_db
def test_faturar_em_producao_travada_fatura_sem_nfe(
    config_nfe, certificado_ativo, os_com_peca, empresa_teste, admin_client, monkeypatch,
    emissor, agendadas, settings,
):
    from apps.service_orders.billing import BillingService

    settings.FISCAL_NFE_PRODUCAO_LIBERADA = False
    config_nfe.environment = "producao"
    config_nfe.save(update_fields=["environment"])
    _fixa_2026(monkeypatch)
    monkeypatch.setattr(NfseNacionalEmissor, "emit_nfse", lambda self, ref, p: _autorizada())
    monkeypatch.setattr(NfseNacionalEmissor, "consultar_retencoes", lambda s, m, c: [])
    os_com_peca.refresh_from_db()
    os_com_peca.services_total = Decimal("250.00")
    os_com_peca.save(update_fields=["services_total"])
    os_com_peca.destinatario = os_com_peca.customer
    items = BillingService.preview(os_com_peca)["items"]

    result = BillingService.bill(
        order=os_com_peca, items=items, user=admin_client.handler._force_user
    )

    assert result["summary"]["receivables_count"] == 2
    assert any("ainda não liberada em produção" in e for e in result["summary"]["fiscal_errors"])
    assert not FiscalDocument.objects.filter(document_type="nfe").exists()


def _inutilizar(config, inicio: int, fim: int):
    return FiscalService.inutilizar(config, "55", "2", inicio, fim, "Numero abandonado por erro")


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("inicio", "fim", "mensagem"),
    [
        (7, 7, "ainda não foi usado"),  # seq_nfe = 7: número futuro
        (6, 9, "ainda não foi usado"),
        (5, 3, "inicial é maior"),
    ],
)
def test_inutilizacao_recusa_faixa_invalida(config_nfe, emissor, inicio, fim, mensagem):
    from apps.fiscal.services.fiscal_service import FiscalValidationError

    with pytest.raises(FiscalValidationError, match=mensagem):
        _inutilizar(config_nfe, inicio, fim)
    assert emissor.chamadas == [] and not FiscalEvent.objects.exists()


@pytest.mark.django_db
def test_inutilizacao_recusa_faixa_grande(config_nfe, emissor):
    from apps.fiscal.services.fiscal_service import FiscalValidationError

    config_nfe.seq_nfe = 5000
    config_nfe.save(update_fields=["seq_nfe"])
    with pytest.raises(FiscalValidationError, match="1000"):
        _inutilizar(config_nfe, 1, 1001)
    assert emissor.chamadas == []


@pytest.mark.django_db
@pytest.mark.parametrize("status", ["authorized", "pending", "cancelled"])
def test_inutilizacao_recusa_numero_de_nota_viva(config_nfe, emissor, status):
    from apps.fiscal.services.fiscal_service import FiscalValidationError

    FiscalDocument.objects.create(
        document_type="nfe", status=status, ref=f"r-{status}", config=config_nfe,
        number="5", series="2", key="1" * 44, environment=config_nfe.environment,
        manual_reason="teste",
    )
    with pytest.raises(FiscalValidationError, match="nota"):
        _inutilizar(config_nfe, 4, 6)
    assert emissor.chamadas == [] and not FiscalEvent.objects.exists()


@pytest.mark.django_db
def test_inutilizacao_recusa_numero_de_nota_denegada(config_nfe, emissor):
    from apps.fiscal.services.fiscal_service import FiscalValidationError

    FiscalDocument.objects.create(
        document_type="nfe", status="rejected", ref="r-den", config=config_nfe,
        number="5", series="2", key="1" * 44, environment=config_nfe.environment,
        manual_reason="teste",
        ultima_resposta={"status": "denegado"},
    )
    with pytest.raises(FiscalValidationError, match="nota"):
        _inutilizar(config_nfe, 5, 5)
    assert emissor.chamadas == []


@pytest.mark.django_db
def test_inutilizacao_aceita_faixa_ja_usada_sem_nota_viva(config_nfe, emissor):
    FiscalDocument.objects.create(
        document_type="nfe", status="rejected", ref="r-rej", config=config_nfe,
        number="5", series="2", key="1" * 44, environment=config_nfe.environment,
        manual_reason="teste",
    )
    _inutilizar(config_nfe, 5, 6)
    assert emissor.chamadas[-1][0] == "inutilizar"


@pytest.mark.django_db
def test_cce_573_consome_a_sequencia_e_avisa_o_usuario(config_nfe, emissor, manager_client):
    doc = _doc_autorizado(config_nfe, timezone.now())
    emissor.cce_573 = True

    r = manager_client.post(
        f"/api/v1/fiscal/documents/{doc.pk}/cce/",
        {"correcao": "Corrigir o endereço do destinatário"}, format="json",
    )

    assert r.status_code == 400, r.json()
    assert "envie a carta de novo" in str(r.json())
    doc.refresh_from_db()
    assert doc.cce_count == 1


# ── Envio fora da transação: documento e chave gravados antes do envio ─────────────


def _sonda_sem_transacao(emissor: EmissorFalso) -> list[tuple[int, bool]]:
    """Registra, no momento do envio, a profundidade de atomic e se o documento já existe."""
    from django.db import connection

    vistos: list[tuple[int, bool]] = []

    def sonda(payload: dict, dados: Any) -> None:
        gravado = FiscalDocument.objects.filter(
            key=dados.chave, number=str(dados.numero), status="pending"
        ).exists()
        vistos.append((len(connection.savepoint_ids), gravado))

    emissor.ao_emitir = sonda
    return vistos


def _nfe_manual(config, user=None):
    from apps.persons.models import Person

    pessoa = Person.objects.get(full_name="Cliente Fiscal Proprio")
    item = {"descricao": "Peça", "ncm": "87089990", "quantidade": 1, "valor_unitario": "50.00"}
    return FiscalService.emit_manual_nfe(
        {"manual_reason": "Venda balcão", "destinatario_id": str(pessoa.pk), "itens": [item]},
        user=user, config=config,
    )


def _nfce(config):
    item = {"descricao": "Peça", "ncm": "87089990", "quantidade": 1, "valor_unitario": "50.00"}
    return FiscalService.emit_nfce([item], config=config)


@pytest.mark.django_db
@pytest.mark.parametrize("emitir", ["nfe_os", "nfe_manual", "nfce"])
def test_envio_fora_de_transacao_com_documento_ja_gravado(
    config_nfe, os_com_peca, emissor, agendadas, emitir
):
    from django.db import connection

    profundidade = len(connection.savepoint_ids)
    vistos = _sonda_sem_transacao(emissor)

    doc = {
        "nfe_os": lambda: FiscalService.emit_nfe(os_com_peca, config=config_nfe),
        "nfe_manual": lambda: _nfe_manual(config_nfe),
        "nfce": lambda: _nfce(config_nfe),
    }[emitir]()

    assert vistos == [(profundidade, True)]
    assert doc.status == "authorized"
    assert len(emissor.validacoes) == 1  # validou antes de numerar


@pytest.mark.django_db
def test_excecao_no_envio_deixa_pendente_e_nao_desfaz_numero(
    config_nfe, os_com_peca, emissor, agendadas
):
    def explode(payload: dict, dados: Any) -> None:
        raise RuntimeError("conexão caiu no meio do envio")

    emissor.ao_emitir = explode

    with pytest.raises(RuntimeError):
        FiscalService.emit_nfe(os_com_peca, config=config_nfe)

    doc = FiscalDocument.objects.get()
    assert (doc.status, doc.number, len(doc.key)) == ("pending", "7", 44)
    assert FiscalEvent.objects.filter(document=doc, event_type="EMIT_REQUEST").exists()
    config_nfe.refresh_from_db()
    assert config_nfe.seq_nfe == 8
    # pode ter chegado à SEFAZ: nova tentativa devolve o pendente, sem número novo nem envio
    assert FiscalService.emit_nfe(os_com_peca, config=config_nfe).pk == doc.pk
    assert len(emissor.chamadas) == 1


@pytest.mark.django_db
def test_recusa_local_antes_de_numerar_nao_grava_nada(config_nfe, os_com_peca, emissor):
    from apps.fiscal.exceptions import EmissorValidationError

    emissor.recusa_validar = _ok({"erros": [{"codigo": "XSD", "mensagem": "cEAN inválido"}]}, 400)

    with pytest.raises(EmissorValidationError):
        FiscalService.emit_nfe(os_com_peca, config=config_nfe)

    config_nfe.refresh_from_db()
    assert config_nfe.seq_nfe == 7
    assert not FiscalDocument.objects.exists() and not FiscalEvent.objects.exists()
    assert emissor.chamadas == []
    # validou com o número provisório (o atual da sequência, sem incrementar)
    assert emissor.validacoes[0].numero == 7


@pytest.mark.django_db
def test_xml_nao_guardado_rejeita_e_a_proxima_emissao_reusa_o_numero(
    config_nfe, os_com_peca, emissor, agendadas
):
    from apps.fiscal.exceptions import EmissorServerError

    nao_guardou = _ok(
        {"erros": [{"codigo": "ARMAZENAMENTO",
                    "mensagem": "Não foi possível guardar o XML; nada foi enviado."}]},
        503,
    )
    emissor.ao_emitir = lambda payload, dados: nao_guardou

    with pytest.raises(EmissorServerError):
        FiscalService.emit_nfe(os_com_peca, config=config_nfe)

    rejeitada = FiscalDocument.objects.get()
    assert rejeitada.status == "rejected" and rejeitada.number == "7"
    assert rejeitada.natureza_rejeicao == "ARMAZENAMENTO"
    assert "nada foi enviado" in rejeitada.mensagem_sefaz
    assert FiscalEvent.objects.filter(
        document=rejeitada, event_type="EMIT_RESPONSE", http_status=503
    ).exists()
    assert FiscalService._reaproveitavel(rejeitada, config_nfe)

    emissor.ao_emitir = None
    doc = FiscalService.emit_nfe(os_com_peca, config=config_nfe)

    assert doc.pk == rejeitada.pk and doc.status == "authorized" and doc.number == "7"
    config_nfe.refresh_from_db()
    assert config_nfe.seq_nfe == 8


@pytest.mark.django_db
def test_resposta_sem_codigo_rejeita_como_nao_enviada(config_nfe, emissor, agendadas):
    from apps.fiscal.exceptions import EmissorValidationError

    emissor.ao_emitir = lambda payload, dados: _ok({}, 400)

    with pytest.raises(EmissorValidationError):
        _nfce(config_nfe)

    doc = FiscalDocument.objects.get()
    assert (doc.status, doc.natureza_rejeicao) == ("rejected", "NAO_ENVIADA")


@pytest.mark.django_db
def test_consulta_paralela_ja_resolveu_fase_c_nao_regride(
    config_nfe, os_com_peca, emissor, agendadas
):
    def consulta_paralela_autoriza(payload: dict, dados: Any) -> RespostaEmissor:
        FiscalDocument.objects.filter(key=dados.chave).update(
            status="authorized", protocolo=PROTOCOLO, authorized_at=timezone.now()
        )
        return _ok({"status": "processando_autorizacao", "chave_nfe": dados.chave,
                    "mensagem_sefaz": "Sem resposta da SEFAZ; consultando…"}, 202)

    emissor.ao_emitir = consulta_paralela_autoriza

    doc = FiscalService.emit_nfe(os_com_peca, config=config_nfe)

    assert doc.status == "authorized" and doc.protocolo == PROTOCOLO
    doc.refresh_from_db()
    assert doc.status == "authorized"
    assert agendadas == []
    assert FiscalEvent.objects.filter(document=doc, event_type="EMIT_RESPONSE").count() == 1


def _faturar_os_com_pecas(os_com_peca, admin_client, monkeypatch):
    from apps.service_orders.billing import BillingService

    _fixa_2026(monkeypatch)
    monkeypatch.setattr(NfseNacionalEmissor, "emit_nfse", lambda self, ref, p: _autorizada())
    monkeypatch.setattr(NfseNacionalEmissor, "consultar_retencoes", lambda s, m, c: [])
    os_com_peca.refresh_from_db()
    os_com_peca.services_total = Decimal("250.00")
    os_com_peca.save(update_fields=["services_total"])
    os_com_peca.destinatario = os_com_peca.customer
    items = BillingService.preview(os_com_peca)["items"]
    return BillingService.bill(
        order=os_com_peca, items=items, user=admin_client.handler._force_user
    )


@pytest.mark.django_db
def test_faturamento_emite_nfe_sem_transacao_do_bill_aberta(
    config_nfe, certificado_ativo, os_com_peca, empresa_teste, admin_client, monkeypatch,
    emissor, agendadas,
):
    from django.db import connection

    from apps.accounts_receivable.models import ReceivableDocument

    profundidade = len(connection.savepoint_ids)
    vistos: list[tuple[int, int]] = []

    def sonda(payload: dict, dados: Any) -> None:
        titulos = ReceivableDocument.objects.filter(service_order_id=os_com_peca.pk).count()
        vistos.append((len(connection.savepoint_ids), titulos))

    emissor.ao_emitir = sonda

    result = _faturar_os_com_pecas(os_com_peca, admin_client, monkeypatch)

    assert vistos == [(profundidade, 2)]  # títulos já confirmados quando a NF-e sai
    assert result["summary"]["fiscal_documents_count"] == 2
    nfe = FiscalDocument.objects.get(document_type="nfe")
    titulo = ReceivableDocument.objects.get(service_order_id=os_com_peca.pk, category="parts")
    assert titulo.fiscal_document_id == nfe.pk
    os_com_peca.refresh_from_db()
    assert os_com_peca.invoice_issued is True


@pytest.mark.django_db
def test_falha_na_transacao_final_do_faturamento_preserva_nota_e_titulo(
    config_nfe, certificado_ativo, os_com_peca, empresa_teste, admin_client, monkeypatch,
    emissor, agendadas,
):
    from apps.accounts_receivable.models import ReceivableDocument
    from apps.service_orders.billing import BillingService

    def contabilidade_quebrada(cls, order, user, result):
        raise RuntimeError("plano de contas indisponível")

    monkeypatch.setattr(
        BillingService, "_post_accounting_entries", classmethod(contabilidade_quebrada)
    )

    with pytest.raises(RuntimeError):
        _faturar_os_com_pecas(os_com_peca, admin_client, monkeypatch)

    nfe = FiscalDocument.objects.get(document_type="nfe")
    assert nfe.status == "authorized" and nfe.number == "7"
    assert ReceivableDocument.objects.filter(service_order_id=os_com_peca.pk).count() == 2
    os_com_peca.refresh_from_db()
    assert os_com_peca.invoice_issued is False  # a transação 2 foi desfeita inteira


@pytest.mark.django_db
def test_varredura_consulta_so_nota_pendente_antiga_e_segue_apos_erro(
    config_nfe, emissor, monkeypatch, tenant
):
    from apps.fiscal import tasks

    agora = timezone.now()

    def doc(ref: str, tipo: str = "nfe", status: str = "pending",
            parada: timedelta | None = timedelta(minutes=6),
            chave: str | None = None, ambiente: str | None = None,
            criada: timedelta | None = None):
        d = FiscalDocument.objects.create(
            document_type=tipo, status=status, ref=ref, config=config_nfe,
            manual_reason="teste", number="7", series="2",
            key=ref.ljust(44, "0") if chave is None else chave,
            environment=ambiente or config_nfe.environment,
        )
        if parada is not None:
            FiscalDocument.objects.filter(pk=d.pk).update(updated_at=agora - parada)
        if criada is not None:
            FiscalDocument.objects.filter(pk=d.pk).update(created_at=agora - criada)
        return d

    quebra, nfe, nfce = doc("1quebra"), doc("2nfe"), doc("3nfce", tipo="nfce")
    doc("4recente", parada=None)
    doc("4quatro_minutos", parada=timedelta(minutes=4))  # o envio pode durar ~3,5 min
    doc("5nfse", tipo="nfse")
    doc("6autorizada", status="authorized")
    doc("7sem_chave", chave="")  # nunca consultável: não pode tomar a vaga das outras
    doc("8outro_ambiente", ambiente="producao")  # o emissor mudou de ambiente
    doc("9nfse_sem_chave", tipo="nfse", chave="")  # NFS-e é consultada pelo ref
    doc("Anfse_outro_ambiente", tipo="nfse", chave="", ambiente="producao")
    # abandonadas há mais de 7 dias: a DPS sairia com a data de emissão antiga
    doc("Bnfse_8_dias", tipo="nfse", chave="", criada=timedelta(days=8))
    doc("Cnfe_8_dias", criada=timedelta(days=8))

    consultados: list[str] = []

    def consult(cls, d):
        consultados.append(d.ref)
        if d.pk == quebra.pk:
            raise RuntimeError("SEFAZ fora")
        return d

    monkeypatch.setattr(FiscalService, "consult", classmethod(consult))

    assert tasks.consultar_nfe_pendentes(tenant.schema_name) == 4

    assert sorted(consultados) == ["1quebra", "2nfe", "3nfce", "5nfse", "9nfse_sem_chave"]
    assert {nfe.ref, nfce.ref} <= set(consultados)


@pytest.mark.django_db
def test_varredura_enfileira_uma_task_por_tenant(tenant, monkeypatch):
    from apps.fiscal import tasks
    from apps.tenants.models import Company

    # sem save(): não cria schema; a linha some com a transação do teste
    Company.objects.bulk_create([
        Company(schema_name="tenant_a", name="A", slug="tenant-a"),
        Company(schema_name="tenant_b", name="B", slug="tenant-b"),
    ])
    enfileiradas: list[str] = []
    monkeypatch.setattr(tasks.consultar_nfe_pendentes, "delay", enfileiradas.append)

    tasks.consultar_nfe_pendentes_todos_tenants()

    assert sorted(enfileiradas) == ["tenant_a", "tenant_b"]


@pytest.mark.django_db
def test_faturamento_simultaneo_nao_contabiliza_duas_vezes(
    config_nfe, certificado_ativo, os_com_peca, empresa_teste, admin_client, monkeypatch,
    emissor, agendadas,
):
    from apps.accounting.services.journal_entry_service import JournalEntryService
    from apps.accounts_receivable.models import ReceivableDocument
    from apps.service_orders.models import ServiceOrder, ServiceOrderActivityLog

    lancamentos: list[Any] = []
    monkeypatch.setattr(
        JournalEntryService, "create_from_service_order",
        classmethod(lambda cls, order, user=None: lancamentos.append(order.pk)),
    )

    def outro_faturamento_termina(payload: dict, dados: Any) -> None:
        # o faturamento paralelo recebeu a nota pendente, marcou a OS e contabilizou
        ServiceOrder.objects.filter(pk=os_com_peca.pk).update(invoice_issued=True)

    emissor.ao_emitir = outro_faturamento_termina

    _faturar_os_com_pecas(os_com_peca, admin_client, monkeypatch)

    assert lancamentos == []
    assert not ServiceOrderActivityLog.objects.filter(
        service_order_id=os_com_peca.pk, activity_type="invoice_issued"
    ).exists()
    nfe = FiscalDocument.objects.get(document_type="nfe")
    titulo = ReceivableDocument.objects.get(service_order_id=os_com_peca.pk, category="parts")
    assert titulo.fiscal_document_id == nfe.pk  # o vínculo deste faturamento fica


@pytest.mark.django_db
def test_nova_tentativa_apos_queda_vincula_nota_ja_autorizada(
    config_nfe, certificado_ativo, os_com_peca, empresa_teste, admin_client, monkeypatch,
    emissor, agendadas,
):
    from apps.accounts_receivable.models import ReceivableDocument
    from apps.service_orders.billing import BillingService

    original = BillingService.__dict__["_post_accounting_entries"]

    def queda(cls, order, user, result):
        raise RuntimeError("processo morto antes de confirmar a transação 2")

    monkeypatch.setattr(BillingService, "_post_accounting_entries", classmethod(queda))
    with pytest.raises(RuntimeError):
        _faturar_os_com_pecas(os_com_peca, admin_client, monkeypatch)
    assert not ReceivableDocument.objects.filter(
        service_order_id=os_com_peca.pk, fiscal_document__isnull=False
    ).exists()
    monkeypatch.setattr(BillingService, "_post_accounting_entries", original)

    result = _faturar_os_com_pecas(os_com_peca, admin_client, monkeypatch)

    assert [e for e in result["summary"]["fiscal_errors"] if "NF" in e] == []
    assert result["summary"]["fiscal_documents_count"] == 2
    vinculos = dict(
        ReceivableDocument.objects.filter(service_order_id=os_com_peca.pk).values_list(
            "category", "fiscal_document__document_type"
        )
    )
    assert vinculos == {"services": "nfse", "parts": "nfe"}
    assert FiscalDocument.objects.count() == 2 and len(emissor.chamadas) == 1
    os_com_peca.refresh_from_db()
    assert os_com_peca.invoice_issued is True


@pytest.mark.django_db
def test_nfce_manual_grava_o_autor_mesmo_se_o_envio_cair(
    config_nfe, emissor, agendadas, admin_client
):
    user = admin_client.handler._force_user

    def explode(payload: dict, dados: Any) -> None:
        raise RuntimeError("conexão caiu no meio do envio")

    emissor.ao_emitir = explode
    item = {"descricao": "Peça", "ncm": "87089990", "quantidade": 1, "valor_unitario": "50.00"}

    with pytest.raises(RuntimeError):
        FiscalService.emit_manual_nfce({"itens": [item]}, user=user, config=config_nfe)

    doc = FiscalDocument.objects.get()
    assert doc.status == "pending" and doc.created_by_id == user.pk
