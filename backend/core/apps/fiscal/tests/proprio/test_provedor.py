"""FiscalService com o emissor próprio de NFS-e: emissão, consulta, cancelamento e NF-e."""
from typing import Any

import pytest

from apps.fiscal.models import FiscalConfigModel, FiscalDocument, FiscalEvent
from apps.fiscal.proprio.nfse_nacional import NfseNacionalEmissor, RespostaEmissor
from apps.fiscal.services.fiscal_service import FiscalService

CHAVE = "13026032" + "2" * 42  # 50 dígitos


def _autorizada() -> RespostaEmissor:
    return RespostaEmissor(
        status_code=201,
        data={
            "status": "autorizado",
            "chave_nfse": CHAVE,
            "numero_nfse": "77",
            "caminho_xml_nota_fiscal": "fiscal-proprio/x.xml",
        },
        duration_ms=5,
    )


@pytest.fixture
def agendadas(monkeypatch) -> list[Any]:
    """Captura os agendamentos de ``poll_fiscal_document``."""
    from apps.fiscal import tasks

    chamadas: list[Any] = []
    monkeypatch.setattr(
        tasks.poll_fiscal_document,
        "apply_async",
        lambda *a, **kw: chamadas.append((a, kw)),
    )
    return chamadas


@pytest.fixture
def config_propria(fiscal_config, certificado_ativo):
    return fiscal_config





@pytest.mark.django_db
def test_nfse_usa_emissor_nacional(config_propria):
    with FiscalService._make_nfse_client(config_propria) as client:
        assert isinstance(client, NfseNacionalEmissor)


@pytest.mark.django_db
def test_emit_nfse_proprio_autoriza_e_guarda_chave_50(
    config_propria, os_particular, monkeypatch, agendadas
):
    monkeypatch.setattr(NfseNacionalEmissor, "emit_nfse", lambda self, ref, p: _autorizada())
    doc = FiscalService.emit_nfse(os_particular, config=config_propria)
    assert doc.status == "authorized"
    assert len(doc.key) == 50
    assert doc.key == CHAVE
    tipos = set(doc.events.values_list("event_type", flat=True))
    assert tipos == {FiscalEvent.EventType.EMIT_REQUEST, FiscalEvent.EventType.EMIT_RESPONSE}
    assert doc.events.count() == 2
    assert agendadas == []


@pytest.mark.django_db
@pytest.mark.parametrize(
    "dados",
    [
        {"erros": [{"codigo": "TIMEOUT", "mensagem": "x"}]},
        {"status": "pendente", "chave_nfse": CHAVE, "erros": [{"codigo": "TIMEOUT"}]},
    ],
)
def test_503_do_emissor_mantem_pendente_e_nao_reaproveita_numero(
    config_propria, os_particular, monkeypatch, agendadas, dados,
    django_capture_on_commit_callbacks,
):
    monkeypatch.setattr(
        NfseNacionalEmissor,
        "emit_nfse",
        lambda self, ref, p: RespostaEmissor(status_code=503, data=dados, duration_ms=1),
    )
    with django_capture_on_commit_callbacks(execute=True):  # polling só depois do commit
        doc = FiscalService.emit_nfse(os_particular, config=config_propria)
    config_propria.refresh_from_db()
    assert FiscalDocument.objects.count() == 1
    assert doc.status == "pending"
    assert doc.key == (CHAVE if dados.get("chave_nfse") else "")
    assert config_propria.seq_nfse == 2
    assert len(agendadas) == 1
    assert doc.events.filter(event_type=FiscalEvent.EventType.EMIT_RESPONSE).count() == 1

    from apps.fiscal.services.ref_generator import next_fiscal_ref

    _ref, seq = next_fiscal_ref(config_propria, "NFSE")
    assert seq == 2





@pytest.mark.django_db
def test_consulta_usa_emissor_do_documento(
    config_propria, certificado_ativo, monkeypatch
):
    outra = FiscalConfigModel.objects.create(
        cnpj="98765432000110",
        razao_social="Outra Ltda",
        inscricao_municipal="999",
        regime_tributario=1,
        environment="homologacao",
        is_active=True,
    )
    doc = FiscalDocument.objects.create(
        document_type="nfse", status="pending", ref="ref-outra", config=outra,
        manual_reason="teste"
    )
    recebidos: list[FiscalConfigModel] = []

    def fake_init(self, config, session=None):
        recebidos.append(config)
        self._session = None
        self._pem_paths = []

    monkeypatch.setattr(NfseNacionalEmissor, "__init__", fake_init)
    monkeypatch.setattr(
        NfseNacionalEmissor,
        "consult_nfse",
        lambda self, ref: RespostaEmissor(status_code=404, data={}, duration_ms=1),
    )
    FiscalService.consult(doc)
    assert recebidos == [outra]





@pytest.mark.django_db
def test_aplicar_resposta_chave_50_sem_corte_e_pendente_mapeado():
    from apps.fiscal.services.fiscal_service import _STATUS_MAP

    doc = FiscalDocument(status="authorized", key="")
    FiscalService._aplicar_resposta(doc, {"chave_nfse": CHAVE, "numero_nfse": "77"})
    assert doc.key == CHAVE
    assert _STATUS_MAP["pendente"] == "pending"





@pytest.mark.django_db
def test_cancel_com_dois_emissores_usa_config_do_documento(config_propria, monkeypatch):
    outra = FiscalConfigModel.objects.create(
        cnpj="98765432000110", razao_social="Outra Ltda", inscricao_municipal="9",
        regime_tributario=1, is_active=True,
    )
    doc = FiscalDocument.objects.create(
        document_type="nfse", status="authorized", ref="ref-o", config=outra,
        manual_reason="teste", key=CHAVE,
    )
    recebidos: list[FiscalConfigModel] = []

    def fake_init(self, config, session=None):
        recebidos.append(config)
        self._session = None
        self._pem_paths = []

    monkeypatch.setattr(NfseNacionalEmissor, "__init__", fake_init)
    monkeypatch.setattr(
        NfseNacionalEmissor,
        "cancel_nfse",
        lambda self, ref, j: RespostaEmissor(
            status_code=200, data={"status": "cancelado"}, duration_ms=1
        ),
    )
    doc = FiscalService.cancel(doc, "Cancelamento de teste com justificativa")
    assert recebidos == [outra]
    assert doc.status == "cancelled"


def _outra_nota() -> RespostaEmissor:
    return RespostaEmissor(
        status_code=409,
        data={"erros": [{"codigo": "DPS_DE_OUTRA_NOTA", "mensagem": "Emita de novo."}]},
        duration_ms=1,
    )


@pytest.mark.django_db
def test_409_dps_de_outra_nota_grava_rejeitado_e_queima_numero(
    config_propria, os_particular, monkeypatch, agendadas
):
    monkeypatch.setattr(NfseNacionalEmissor, "emit_nfse", lambda self, ref, p: _outra_nota())
    doc = FiscalService.emit_nfse(os_particular, config=config_propria)
    config_propria.refresh_from_db()
    assert FiscalDocument.objects.count() == 1
    assert doc.status == "rejected"
    assert doc.mensagem_sefaz == "Emita de novo."
    assert config_propria.seq_nfse == 2
    assert doc.events.filter(event_type=FiscalEvent.EventType.EMIT_RESPONSE).count() == 1
    assert agendadas == []

    from apps.fiscal.services.ref_generator import next_fiscal_ref

    assert next_fiscal_ref(config_propria, "NFSE")[1] == 2


@pytest.mark.django_db
def test_consult_409_dps_de_outra_nota_rejeita(config_propria, monkeypatch):
    doc = FiscalDocument.objects.create(
        document_type="nfse", status="pending", ref="ref-p", config=config_propria,
        manual_reason="teste",
    )
    monkeypatch.setattr(NfseNacionalEmissor, "consult_nfse", lambda self, ref: _outra_nota())
    FiscalService.consult(doc)
    doc.refresh_from_db()
    assert doc.status == "rejected"
    assert doc.mensagem_sefaz == "Emita de novo."
    assert doc.events.filter(event_type=FiscalEvent.EventType.CONSULT).count() == 1


@pytest.mark.django_db
def test_consult_4xx_rejeitado_do_emissor_rejeita_sem_levantar(config_propria, monkeypatch):
    doc = FiscalDocument.objects.create(
        document_type="nfse", status="pending", ref="ref-r", config=config_propria,
        manual_reason="teste",
    )
    monkeypatch.setattr(
        NfseNacionalEmissor,
        "consult_nfse",
        lambda self, ref: RespostaEmissor(
            status_code=400,
            data={"status": "erro_autorizacao", "erros": [{"codigo": "E1", "mensagem": "Nao"}]},
            duration_ms=1,
        ),
    )
    FiscalService.consult(doc)
    doc.refresh_from_db()
    assert doc.status == "rejected"
    assert doc.mensagem_sefaz == "Nao"
    assert doc.events.filter(event_type=FiscalEvent.EventType.CONSULT).count() == 1


@pytest.mark.django_db
def test_consult_nao_rejeita_documento_autorizado(config_propria, monkeypatch):
    doc = FiscalDocument.objects.create(
        document_type="nfse", status="authorized", ref="ref-a", config=config_propria,
        manual_reason="teste", key=CHAVE,
    )
    monkeypatch.setattr(NfseNacionalEmissor, "consult_nfse", lambda self, ref: _outra_nota())
    from apps.fiscal.exceptions import EmissorConflict

    with pytest.raises(EmissorConflict):
        FiscalService.consult(doc)
    doc.refresh_from_db()
    assert doc.status == "authorized"


@pytest.mark.django_db
def test_erro_400_do_proprio_continua_levantando(
    config_propria, os_particular, monkeypatch, agendadas
):
    """Recusa local depois de numerar: levanta como antes, mas o documento fica rejeitado."""
    from apps.fiscal.exceptions import EmissorValidationError

    monkeypatch.setattr(
        NfseNacionalEmissor,
        "emit_nfse",
        lambda self, ref, p: RespostaEmissor(
            status_code=400, data={"erros": [{"codigo": "XSD", "mensagem": "x"}]}, duration_ms=1
        ),
    )
    with pytest.raises(EmissorValidationError):
        FiscalService.emit_nfse(os_particular, config=config_propria)
    doc = FiscalDocument.objects.get()
    assert (doc.status, doc.natureza_rejeicao, doc.mensagem_sefaz) == ("rejected", "XSD", "x")


@pytest.mark.django_db
def test_emit_manual_503_mantem_pendente(
    config_propria, monkeypatch, agendadas, django_capture_on_commit_callbacks
):
    from apps.persons.models import Person, PersonAddress, PersonDocument

    pessoa = Person.objects.create(person_kind="PF", full_name="Cliente Manual")
    PersonDocument.objects.create(
        person=pessoa, doc_type="CPF", value="12345678909", is_primary=True
    )
    PersonAddress.objects.create(
        person=pessoa, street="Av. Djalma Batista", number="1661", neighborhood="Chapada",
        city="Manaus", state="AM", zip_code="69050010", municipio_ibge="1302603",
        is_primary=True,
    )
    monkeypatch.setattr(
        NfseNacionalEmissor,
        "emit_nfse",
        lambda self, ref, p: RespostaEmissor(
            status_code=503, data={"erros": [{"codigo": "TIMEOUT"}]}, duration_ms=1
        ),
    )
    with django_capture_on_commit_callbacks(execute=True):  # polling só depois do commit
        doc = FiscalService.emit_manual_nfse(
            {
                "destinatario_id": str(pessoa.pk),
                "manual_reason": "teste",
                "discriminacao": "Serviço",
                "itens": [
                    {"descricao": "Serviço", "quantidade": 1, "valor_unitario": "100.00"}
                ],
            },
            user=None,
            config=config_propria,
        )
    config_propria.refresh_from_db()
    assert doc.status == "pending"
    assert config_propria.seq_nfse == 2
    assert len(agendadas) == 1


def _fixa_2026(monkeypatch) -> None:
    from datetime import datetime

    from apps.fiscal.services import manaus_nfse

    monkeypatch.setattr(
        manaus_nfse,
        "_agora_manaus",
        lambda: datetime(2026, 6, 10, 9, 0, tzinfo=manaus_nfse._TZ_MANAUS),
    )





@pytest.mark.django_db
def test_emissor_recebe_tributos_e_reenvio_reconstroi_dps(
    config_propria, os_particular, monkeypatch, agendadas
):
    from apps.fiscal.proprio.dps import montar_dps

    _fixa_2026(monkeypatch)
    config_propria.regime_tributario = 3
    config_propria.save(update_fields=["regime_tributario"])
    enviados: list[dict] = []

    def _emit(self, ref, payload):
        enviados.append(payload)
        return _autorizada()

    monkeypatch.setattr(NfseNacionalEmissor, "emit_nfse", _emit)
    doc = FiscalService.emit_nfse(os_particular, config=config_propria)
    assert "tributos" in enviados[0]
    dps = montar_dps(doc.payload_enviado, "homologacao")
    assert dps.validate_xml() == []
    assert dps.infDPS.IBSCBS.cIndOp == "050101"


def _fixa_2027(monkeypatch) -> None:
    from datetime import datetime

    from apps.fiscal.services import manaus_nfse

    monkeypatch.setattr(
        manaus_nfse,
        "_agora_manaus",
        lambda: datetime(2027, 1, 5, 9, 0, tzinfo=manaus_nfse._TZ_MANAUS),
    )


@pytest.mark.django_db
def test_regime_normal_em_2027_vira_erro_de_dados_sem_documento(
    config_propria, os_particular, monkeypatch
):
    from apps.fiscal.exceptions import NfseBuilderError

    _fixa_2027(monkeypatch)
    config_propria.regime_tributario = 3
    config_propria.save(update_fields=["regime_tributario"])
    with pytest.raises(NfseBuilderError, match="Regras de 2027 ainda não confirmadas"):
        FiscalService.emit_nfse(os_particular, config=config_propria)
    assert FiscalDocument.objects.count() == 0


# ── Task 14: pendências antes da produção ──────────────────────────────────────


def _emissor_com_sessao(monkeypatch, respostas: dict) -> None:
    """``FiscalService`` usa o emissor real com a sessão falsa (sem rede)."""
    from apps.fiscal.tests.proprio.test_nfse_nacional import FakeSession

    def _cliente(cls, config):
        return NfseNacionalEmissor(config, session=FakeSession(respostas))

    monkeypatch.setattr(FiscalService, "_make_nfse_client", classmethod(_cliente))


@pytest.mark.django_db
def test_storage_fora_do_ar_grava_autorizada_com_chave_e_xml(
    config_propria, os_particular, monkeypatch, agendadas
):
    from apps.fiscal.proprio import nfse_nacional
    from apps.fiscal.tests.proprio.test_nfse_nacional import _ok, _StorageQuebrado

    monkeypatch.setattr(nfse_nacional, "default_storage", _StorageQuebrado())
    _emissor_com_sessao(monkeypatch, {("POST", "/nfse"): _ok()})
    doc = FiscalService.emit_nfse(os_particular, config=config_propria)
    doc.refresh_from_db()
    assert doc.status == "authorized"
    assert doc.key == CHAVE
    assert doc.number == "77"
    assert doc.caminho_xml == ""
    assert doc.ultima_resposta["nfse_xml_gzip_b64"]
    assert agendadas == []


@pytest.mark.django_db
@pytest.mark.parametrize("http", [401, 403])
def test_certificado_recusado_mantem_pendente_com_mensagem(
    config_propria, os_particular, monkeypatch, agendadas, http,
    django_capture_on_commit_callbacks,
):
    from apps.fiscal.tests.proprio.test_nfse_nacional import FakeResp

    _emissor_com_sessao(monkeypatch, {("POST", "/nfse"): FakeResp(http, None)})
    with django_capture_on_commit_callbacks(execute=True):  # polling só depois do commit
        doc = FiscalService.emit_nfse(os_particular, config=config_propria)
    config_propria.refresh_from_db()
    doc.refresh_from_db()
    assert doc.status == "pending"
    assert doc.mensagem_sefaz == (
        "A Receita recusou o certificado (HTTP 401/403): confira o certificado do emissor."
    )
    assert config_propria.seq_nfse == 2
    assert len(agendadas) == 1


@pytest.mark.django_db
def test_consulta_com_falha_local_no_reenvio_rejeita(config_propria, monkeypatch):
    from apps.fiscal.tests.proprio.test_nfse_nacional import _doc_pendente

    payload = {
        "codigo_municipio_emissora": "1302603", "cnpj_prestador": "11222333000181",
        "serie_dps": "1", "numero_dps": "9",
    }
    doc = _doc_pendente(config_propria, payload)
    _emissor_com_sessao(monkeypatch, {})  # GET /dps → 404 → reenvio falha antes da rede
    FiscalService.consult(doc)
    doc.refresh_from_db()
    assert doc.status == "rejected"
    assert doc.mensagem_sefaz


def _pessoa_manual():
    from apps.persons.models import Person, PersonAddress, PersonDocument

    pessoa = Person.objects.create(person_kind="PF", full_name="Cliente Manual")
    PersonDocument.objects.create(
        person=pessoa, doc_type="CPF", value="12345678909", is_primary=True
    )
    PersonAddress.objects.create(
        person=pessoa, street="Av. Djalma Batista", number="1661", neighborhood="Chapada",
        city="Manaus", state="AM", zip_code="69050010", municipio_ibge="1302603",
        is_primary=True,
    )
    return pessoa


def _dados_manual(pessoa) -> dict:
    return {
        "destinatario_id": str(pessoa.pk),
        "manual_reason": "teste",
        "discriminacao": "Serviço",
        "itens": [{"descricao": "Serviço", "quantidade": 1, "valor_unitario": "100.00"}],
    }


@pytest.mark.django_db
def test_emit_manual_reenviado_com_pendente_consulta_e_nao_tira_outro_numero(
    config_propria, monkeypatch, agendadas
):
    pessoa = _pessoa_manual()
    emissoes: list[str] = []
    consultas: list[str] = []

    def _emit(self, ref, payload):
        emissoes.append(ref)
        return RespostaEmissor(status_code=503, data={"erros": [{"codigo": "TIMEOUT"}]},
                               duration_ms=1)

    def _consult(self, ref):
        consultas.append(ref)
        return RespostaEmissor(status_code=404, data={}, duration_ms=1)

    monkeypatch.setattr(NfseNacionalEmissor, "emit_nfse", _emit)
    monkeypatch.setattr(NfseNacionalEmissor, "consult_nfse", _consult)
    primeiro = FiscalService.emit_manual_nfse(_dados_manual(pessoa), user=None,
                                              config=config_propria)
    segundo = FiscalService.emit_manual_nfse(_dados_manual(pessoa), user=None,
                                             config=config_propria)
    config_propria.refresh_from_db()
    assert segundo.pk == primeiro.pk
    assert FiscalDocument.objects.count() == 1
    assert emissoes == [primeiro.ref]
    assert consultas == [primeiro.ref]
    assert config_propria.seq_nfse == 2


@pytest.mark.django_db
def test_emit_manual_com_pendente_de_outro_ambiente_ou_substituicao_emite_nova(
    config_propria, monkeypatch, agendadas
):
    pessoa = _pessoa_manual()
    emissoes: list[str] = []

    def _emit(self, ref, payload):
        emissoes.append(ref)
        return RespostaEmissor(status_code=503, data={"erros": [{"codigo": "TIMEOUT"}]},
                               duration_ms=1)

    monkeypatch.setattr(NfseNacionalEmissor, "emit_nfse", _emit)
    monkeypatch.setattr(
        NfseNacionalEmissor, "consult_nfse",
        lambda self, ref: RespostaEmissor(status_code=404, data={}, duration_ms=1),
    )
    primeiro = FiscalService.emit_manual_nfse(_dados_manual(pessoa), user=None,
                                              config=config_propria)
    substituta = FiscalService.emit_manual_nfse(
        _dados_manual(pessoa), user=None, config=config_propria,
        extra_payload={"chave_nfse_substituida": "1" * 50,
                       "codigo_justificativa_substituicao": "99"},
    )
    FiscalDocument.objects.filter(pk__in=[primeiro.pk, substituta.pk]).update(
        environment="producao" if config_propria.environment != "producao" else "homologacao"
    )
    terceiro = FiscalService.emit_manual_nfse(_dados_manual(pessoa), user=None,
                                              config=config_propria)
    assert len({primeiro.pk, substituta.pk, terceiro.pk}) == 3
    assert len(emissoes) == 3


@pytest.mark.django_db
def test_retencao_e_resolvida_antes_de_travar_a_sequencia(
    config_propria, os_particular, monkeypatch, agendadas
):
    from apps.fiscal.services import manaus_nfse, ref_generator

    ordem: list[str] = []
    original = ref_generator.next_fiscal_ref

    def _retido(*a, **k):
        ordem.append("retencao")
        return False

    def _ref(config, tipo):
        ordem.append("trava")
        return original(config, tipo)

    monkeypatch.setattr(manaus_nfse, "_retido", _retido)
    monkeypatch.setattr(ref_generator, "next_fiscal_ref", _ref)
    enviados: list[dict] = []
    monkeypatch.setattr(
        NfseNacionalEmissor, "emit_nfse",
        lambda self, ref, p: enviados.append(p) or _autorizada(),
    )
    doc = FiscalService.emit_nfse(os_particular, config=config_propria)
    FiscalService.emit_manual_nfse(_dados_manual(_pessoa_manual()), user=None,
                                   config=config_propria)
    assert ordem == ["retencao", "trava", "retencao", "trava"]
    # O número da DPS continua sendo o da sequência.
    assert enviados[0]["numero_dps"] == doc.ref.rsplit("-", 1)[-1].lstrip("0")
    assert enviados[1]["numero_dps"] == "2"


# ── Envio fora da transação: documento e número da DPS gravados antes do envio ──────


@pytest.fixture
def logs(caplog):
    """Captura o logger do serviço (o logger ``apps`` não propaga para o root)."""
    from apps.fiscal.services import fiscal_service

    fiscal_service.logger.addHandler(caplog.handler)
    yield caplog
    fiscal_service.logger.removeHandler(caplog.handler)


def _emissao(alvo: str, config, os_particular):
    """Função que emite a NFS-e da OS ou a manual (sempre do mesmo tomador e valor)."""
    if alvo == "os":
        return lambda: FiscalService.emit_nfse(os_particular, config=config)
    pessoa = _pessoa_manual()
    return lambda: FiscalService.emit_manual_nfse(_dados_manual(pessoa), user=None, config=config)


@pytest.mark.django_db
@pytest.mark.parametrize("alvo", ["os", "manual"])
def test_nfse_enviada_sem_transacao_com_documento_ja_gravado(
    config_propria, os_particular, monkeypatch, agendadas, alvo
):
    from django.db import connection

    profundidade = len(connection.savepoint_ids)
    vistos: list[tuple[int, bool, str]] = []
    validados: list[tuple[str, int]] = []
    validar_real = NfseNacionalEmissor.validar

    def _validar(self, payload):
        validados.append((payload["numero_dps"], FiscalDocument.objects.count()))
        return validar_real(self, payload)

    def _emit(self, ref, payload):
        gravado = FiscalDocument.objects.filter(
            ref=ref, status="pending", payload_enviado__numero_dps=payload["numero_dps"]
        ).exists()
        vistos.append((len(connection.savepoint_ids), gravado, payload["numero_dps"]))
        return _autorizada()

    monkeypatch.setattr(NfseNacionalEmissor, "validar", _validar)
    monkeypatch.setattr(NfseNacionalEmissor, "emit_nfse", _emit)

    doc = _emissao(alvo, config_propria, os_particular)()

    assert vistos == [(profundidade, True, "1")]
    assert validados == [("1", 0)]  # número provisório, antes de gravar ou numerar
    assert doc.status == "authorized"
    config_propria.refresh_from_db()
    assert config_propria.seq_nfse == 2


@pytest.mark.django_db
def test_excecao_no_envio_da_nfse_deixa_pendente_e_propaga(
    config_propria, os_particular, monkeypatch, agendadas, logs
):
    def _explode(self, ref, payload):
        raise RuntimeError("conexão caiu no meio do envio")

    monkeypatch.setattr(NfseNacionalEmissor, "emit_nfse", _explode)

    with pytest.raises(RuntimeError):
        FiscalService.emit_nfse(os_particular, config=config_propria)

    doc = FiscalDocument.objects.get()
    assert (doc.status, doc.payload_enviado["numero_dps"]) == ("pending", "1")
    assert doc.events.filter(event_type=FiscalEvent.EventType.EMIT_REQUEST).exists()
    config_propria.refresh_from_db()
    assert config_propria.seq_nfse == 2
    assert "RuntimeError" in logs.text and "conexão caiu" not in logs.text
    # pode ter chegado à Sefin: nova tentativa devolve o pendente, sem número novo nem envio
    monkeypatch.setattr(
        NfseNacionalEmissor, "emit_nfse", lambda self, ref, p: pytest.fail("reenviou")
    )
    assert FiscalService.emit_nfse(os_particular, config=config_propria).pk == doc.pk


@pytest.mark.django_db
def test_excecao_no_envio_da_nfse_manual_deixa_pendente_e_propaga(
    config_propria, os_particular, monkeypatch, agendadas
):
    def _explode(self, ref, payload):
        raise RuntimeError("conexão caiu no meio do envio")

    monkeypatch.setattr(NfseNacionalEmissor, "emit_nfse", _explode)

    with pytest.raises(RuntimeError):
        _emissao("manual", config_propria, os_particular)()

    doc = FiscalDocument.objects.get()
    assert (doc.status, doc.payload_enviado["numero_dps"]) == ("pending", "1")
    assert doc.service_order_id is None and doc.manual_reason == "teste"
    assert doc.events.filter(event_type=FiscalEvent.EventType.EMIT_REQUEST).exists()
    config_propria.refresh_from_db()
    assert config_propria.seq_nfse == 2


@pytest.mark.django_db
@pytest.mark.parametrize("alvo", ["os", "manual"])
def test_recusa_local_da_nfse_antes_de_numerar_nao_grava_nada(
    config_propria, os_particular, monkeypatch, agendadas, alvo
):
    from apps.fiscal.exceptions import EmissorValidationError

    recusa = RespostaEmissor(
        status_code=400,
        data={"erros": [{"codigo": "XSD", "mensagem": "cTribNac inválido"}]},
        duration_ms=1,
    )
    monkeypatch.setattr(NfseNacionalEmissor, "validar", lambda self, p: recusa)
    monkeypatch.setattr(
        NfseNacionalEmissor, "emit_nfse", lambda self, ref, p: pytest.fail("enviou")
    )

    with pytest.raises(EmissorValidationError):
        _emissao(alvo, config_propria, os_particular)()

    config_propria.refresh_from_db()
    assert config_propria.seq_nfse == 1
    assert not FiscalDocument.objects.exists() and not FiscalEvent.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize("alvo", ["os", "manual"])
def test_rejeicao_definitiva_da_sefin_grava_rejeitada_e_pula_o_numero_da_dps(
    config_propria, os_particular, monkeypatch, agendadas, alvo
):
    from apps.fiscal.exceptions import EmissorValidationError

    rejeitada = RespostaEmissor(
        status_code=400,
        data={
            "status": "erro_autorizacao",
            "erros": [{"codigo": "E0312", "mensagem": "Tomador 12345678909 sem cadastro"}],
        },
        duration_ms=1,
    )
    monkeypatch.setattr(NfseNacionalEmissor, "emit_nfse", lambda self, ref, p: rejeitada)
    emitir = _emissao(alvo, config_propria, os_particular)

    with pytest.raises(EmissorValidationError):
        emitir()

    doc = FiscalDocument.objects.get()
    assert (doc.status, doc.natureza_rejeicao) == ("rejected", "E0312")
    assert doc.payload_enviado["numero_dps"] == "1"
    assert "sem cadastro" in doc.mensagem_sefaz and "12345678909" not in doc.mensagem_sefaz
    assert doc.events.filter(
        event_type=FiscalEvent.EventType.EMIT_RESPONSE, http_status=400
    ).exists()
    config_propria.refresh_from_db()
    assert config_propria.seq_nfse == 2  # o número da DPS não volta

    enviados: list[str] = []
    monkeypatch.setattr(
        NfseNacionalEmissor, "emit_nfse",
        lambda self, ref, p: enviados.append(p["numero_dps"]) or _autorizada(),
    )
    nova = emitir()

    assert nova.pk != doc.pk and nova.status == "authorized"
    assert enviados == ["2"]


@pytest.mark.django_db
def test_consulta_paralela_ja_resolveu_a_nfse_fase_c_nao_regride(
    config_propria, os_particular, monkeypatch, agendadas, django_capture_on_commit_callbacks
):
    from django.utils import timezone

    def _emit(self, ref, payload):
        FiscalDocument.objects.filter(ref=ref).update(
            status="authorized", key=CHAVE, authorized_at=timezone.now()
        )
        return RespostaEmissor(
            status_code=503,
            data={"status": "pendente", "erros": [{"codigo": "TIMEOUT", "mensagem": "x"}]},
            duration_ms=1,
        )

    monkeypatch.setattr(NfseNacionalEmissor, "emit_nfse", _emit)

    with django_capture_on_commit_callbacks(execute=True):
        doc = FiscalService.emit_nfse(os_particular, config=config_propria)

    assert (doc.status, doc.key) == ("authorized", CHAVE)
    doc.refresh_from_db()
    assert doc.status == "authorized"
    assert agendadas == []
    assert doc.events.filter(event_type=FiscalEvent.EventType.EMIT_RESPONSE).count() == 1


@pytest.mark.django_db
def test_consult_vai_a_rede_sem_transacao_aberta(config_propria, monkeypatch):
    from django.db import connection

    doc = FiscalDocument.objects.create(
        document_type="nfse", status="pending", ref="ref-sem-tx", config=config_propria,
        manual_reason="teste",
    )
    profundidade = len(connection.savepoint_ids)
    vistos: list[int] = []

    def _consult(self, ref):
        vistos.append(len(connection.savepoint_ids))
        return _autorizada()

    monkeypatch.setattr(NfseNacionalEmissor, "consult_nfse", _consult)
    doc = FiscalService.consult(doc)

    assert vistos == [profundidade]
    assert (doc.status, doc.key) == ("authorized", CHAVE)


@pytest.mark.django_db
def test_consult_nao_sobrescreve_nota_resolvida_durante_a_consulta(config_propria, monkeypatch):
    from django.utils import timezone

    doc = FiscalDocument.objects.create(
        document_type="nfse", status="pending", ref="ref-paralela", config=config_propria,
        manual_reason="teste",
    )

    def _consult(self, ref):
        FiscalDocument.objects.filter(ref=ref).update(
            status="authorized", key=CHAVE, authorized_at=timezone.now()
        )
        return _outra_nota()

    monkeypatch.setattr(NfseNacionalEmissor, "consult_nfse", _consult)
    resultado = FiscalService.consult(doc)

    assert (resultado.status, resultado.key) == ("authorized", CHAVE)
    doc.refresh_from_db()
    assert doc.status == "authorized"
    assert doc.events.filter(event_type=FiscalEvent.EventType.CONSULT).count() == 1


@pytest.mark.django_db
def test_consult_com_erro_do_emissor_grava_o_evento_e_levanta(config_propria, monkeypatch):
    from apps.fiscal.exceptions import EmissorServerError

    doc = FiscalDocument.objects.create(
        document_type="nfse", status="pending", ref="ref-500", config=config_propria,
        manual_reason="teste",
    )
    monkeypatch.setattr(
        NfseNacionalEmissor,
        "consult_nfse",
        lambda self, ref: RespostaEmissor(
            status_code=503,
            data={"erros": [{"codigo": "TIMEOUT", "mensagem": "x"}]},
            duration_ms=1,
        ),
    )
    with pytest.raises(EmissorServerError):
        FiscalService.consult(doc)
    doc.refresh_from_db()
    assert doc.status == "pending"
    assert doc.events.filter(
        event_type=FiscalEvent.EventType.CONSULT, http_status=503
    ).count() == 1


def _autorizada_para_cancelar(config: FiscalConfigModel, ref: str) -> FiscalDocument:
    return FiscalDocument.objects.create(
        document_type="nfse", status="authorized", ref=ref, config=config,
        manual_reason="teste", key=CHAVE,
    )


@pytest.mark.django_db
def test_cancel_vai_a_rede_sem_transacao_aberta(config_propria, monkeypatch):
    from django.db import connection

    doc = _autorizada_para_cancelar(config_propria, "ref-canc-tx")
    profundidade = len(connection.savepoint_ids)
    vistos: list[int] = []

    def _cancel(self, ref, justificativa):
        vistos.append(len(connection.savepoint_ids))
        return RespostaEmissor(status_code=200, data={"status": "cancelado"}, duration_ms=1)

    monkeypatch.setattr(NfseNacionalEmissor, "cancel_nfse", _cancel)
    doc = FiscalService.cancel(doc, "Cancelamento de teste com justificativa")

    assert vistos == [profundidade]
    assert doc.status == "cancelled"
    doc.refresh_from_db()
    assert doc.status == "cancelled" and doc.cancelled_at is not None


@pytest.mark.django_db
def test_cancel_recusado_grava_os_eventos_e_levanta(config_propria, monkeypatch):
    from apps.fiscal.exceptions import FiscalValidationError

    doc = _autorizada_para_cancelar(config_propria, "ref-canc-recusa")
    monkeypatch.setattr(
        NfseNacionalEmissor,
        "cancel_nfse",
        lambda self, ref, j: RespostaEmissor(
            status_code=400,
            data={"status": "erro_cancelamento", "erros": [{"codigo": "E", "mensagem": "Nao"}]},
            duration_ms=1,
        ),
    )
    with pytest.raises(FiscalValidationError, match="^Nao$"):
        FiscalService.cancel(doc, "Cancelamento de teste com justificativa")
    doc.refresh_from_db()
    assert doc.status == "authorized"
    eventos = doc.events.filter(event_type=FiscalEvent.EventType.CANCEL_REQUEST)
    assert sorted(e.http_status or 0 for e in eventos) == [0, 400]


@pytest.mark.django_db
def test_cancel_nao_reprocessa_nota_cancelada_durante_o_pedido(config_propria, monkeypatch):
    from datetime import timedelta

    from django.utils import timezone

    doc = _autorizada_para_cancelar(config_propria, "ref-canc-paralelo")
    antes = timezone.now() - timedelta(minutes=1)

    def _cancel(self, ref, justificativa):
        FiscalDocument.objects.filter(ref=ref).update(status="cancelled", cancelled_at=antes)
        return RespostaEmissor(status_code=200, data={"status": "cancelado"}, duration_ms=1)

    monkeypatch.setattr(NfseNacionalEmissor, "cancel_nfse", _cancel)
    doc = FiscalService.cancel(doc, "Cancelamento de teste com justificativa")

    assert (doc.status, doc.cancelled_at) == ("cancelled", antes)


@pytest.mark.django_db
def test_cancel_recusado_porque_outro_pedido_ja_cancelou_nao_levanta(config_propria, monkeypatch):
    doc = _autorizada_para_cancelar(config_propria, "ref-canc-dup")

    def _cancel(self, ref, justificativa):
        FiscalDocument.objects.filter(ref=ref).update(status="cancelled")
        return RespostaEmissor(
            status_code=400,
            data={"status": "erro_cancelamento", "erros": [{"codigo": "E", "mensagem": "Ja"}]},
            duration_ms=1,
        )

    monkeypatch.setattr(NfseNacionalEmissor, "cancel_nfse", _cancel)
    doc = FiscalService.cancel(doc, "Cancelamento de teste com justificativa")
    assert doc.status == "cancelled"
