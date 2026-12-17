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
    config_propria, os_particular, monkeypatch, agendadas, dados
):
    monkeypatch.setattr(
        NfseNacionalEmissor,
        "emit_nfse",
        lambda self, ref, p: RespostaEmissor(status_code=503, data=dados, duration_ms=1),
    )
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
    FiscalService.cancel(doc, "Cancelamento de teste com justificativa")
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


@pytest.mark.django_db
def test_emit_manual_503_mantem_pendente(config_propria, monkeypatch, agendadas):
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


@pytest.mark.django_db
def test_consulta_e_cancelamento_de_nfe_dizem_que_nao_ha_emissao_propria(config_propria):
    from apps.fiscal.exceptions import FiscalValidationError

    nfe = FiscalDocument.objects.create(
        document_type="nfe", status="authorized", ref="ref-nfe", config=config_propria,
        manual_reason="teste",
    )
    with pytest.raises(FiscalValidationError, match="NF-e própria ainda não disponível"):
        FiscalService.consult(nfe)
    with pytest.raises(FiscalValidationError, match="NF-e própria ainda não disponível"):
        FiscalService.cancel(nfe, "Cancelamento de teste com justificativa")


@pytest.mark.django_db
def test_emissao_de_nfe_e_nfce_levanta_sem_chamar_o_emissor(config_propria, monkeypatch):
    from apps.fiscal.exceptions import FiscalValidationError

    def _nao_deve_abrir(*a: Any, **k: Any) -> None:
        raise AssertionError("emissor aberto")

    monkeypatch.setattr(NfseNacionalEmissor, "__init__", _nao_deve_abrir)
    with pytest.raises(FiscalValidationError) as nfe:
        FiscalService.emit_nfe(object(), config=config_propria)
    assert str(nfe.value) == "Emissão de NF-e própria ainda não disponível."
    with pytest.raises(FiscalValidationError) as manual:
        FiscalService.emit_manual_nfe({"manual_reason": "x"}, user=None, config=config_propria)
    assert str(manual.value) == "Emissão de NF-e própria ainda não disponível."
    with pytest.raises(FiscalValidationError) as nfce:
        FiscalService.emit_nfce([], config=config_propria)
    assert str(nfce.value) == "Emissão de NFC-e própria ainda não disponível."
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
    config_propria, os_particular, monkeypatch, agendadas, http
):
    from apps.fiscal.tests.proprio.test_nfse_nacional import FakeResp

    _emissor_com_sessao(monkeypatch, {("POST", "/nfse"): FakeResp(http, None)})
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
