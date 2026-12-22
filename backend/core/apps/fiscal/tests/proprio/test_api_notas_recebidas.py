"""API das notas recebidas, sincronização completa, tarefa e PDF sem a logo da DS Car."""
from datetime import datetime, timezone
from pathlib import Path

import pytest
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage

from apps.fiscal.models import EstadoDistribuicao, EventoNotaRecebida, FiscalConfigModel, NotaRecebida
from apps.fiscal.proprio import manifesto
from apps.fiscal.proprio.certificado import CertificadoInvalido
from apps.fiscal.proprio.distribuicao_nfe import ResultadoSincronizacao
from apps.fiscal.proprio.manifestacao import ResultadoManifestacao
from apps.fiscal.tests.proprio.conftest import _cliente_api

BASE = "/api/v1/fiscal/notas-recebidas/"
FIXTURES = Path(__file__).parent / "fixtures"
CHAVE = "13261211111111000111550010000001231000001230"


@pytest.fixture(autouse=True)
def storage(settings):
    settings.STORAGES = {
        **settings.STORAGES,
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    }


def _nota(config, chave=CHAVE, **kw) -> NotaRecebida:
    base = dict(
        tipo="nfe", ambiente=config.environment, empresa_cnpj=config.cnpj, chave=chave,
        situacao="autorizada", emitente_nome="Fornecedor", numero="123",
        data_emissao=datetime(2026, 12, 10, 15, tzinfo=timezone.utc),
    )
    return NotaRecebida.objects.create(**{**base, **kw})


def _com_xml(nota: NotaRecebida, arquivo: str) -> NotaRecebida:
    nota.caminho_xml = default_storage.save(
        f"fiscal-proprio/recebidas/{nota.chave}.xml", ContentFile((FIXTURES / arquivo).read_bytes())
    )
    nota.xml_completo = True
    nota.save()
    return nota


@pytest.mark.django_db
def test_lista_filtra_por_cnpj_e_periodo(fiscal_config, manager_client):
    _nota(fiscal_config)
    _nota(fiscal_config, chave="2" * 44, data_emissao=datetime(2026, 11, 1, tzinfo=timezone.utc))
    _nota(fiscal_config, chave="3" * 44, empresa_cnpj="99999999000199")
    EventoNotaRecebida.objects.create(
        nota=NotaRecebida.objects.get(chave=CHAVE), chave=CHAVE, ambiente="homologacao",
        tp_evento="210210", descricao="Ciencia da Operacao",
    )
    r = manager_client.get(BASE, {"empresa_cnpj": fiscal_config.cnpj, "de": "2026-12-01"})
    assert r.status_code == 200
    corpo = r.json()
    assert [n["chave"] for n in corpo["results"]] == [CHAVE]
    assert corpo["results"][0]["eventos"][0]["tp_evento"] == "210210"
    assert corpo["results"][0]["prazo_manifestacao"] == "2027-03-10"
    assert corpo["results"][0]["manifestacao_label"] == "Sem manifestação"
    r = manager_client.get(BASE, {"ate": "2026-11-30", "busca": "Fornec"})
    assert [n["chave"] for n in r.json()["results"]] == ["2" * 44]


@pytest.mark.django_db
def test_consultor_le_mas_nao_sincroniza_nem_manifesta(fiscal_config, settings, monkeypatch):
    consultor = _cliente_api("CONSULTANT", settings)
    nota = _nota(fiscal_config)
    assert consultor.get(BASE).status_code == 200
    assert consultor.get(BASE + "estado/").status_code == 200
    assert consultor.post(BASE + "sincronizar/", {}, format="json").status_code == 403
    r = consultor.post(f"{BASE}{nota.pk}/manifestar/", {"evento": "confirmacao"}, format="json")
    assert r.status_code == 403


@pytest.mark.django_db
def test_estado_lista_distribuicao(fiscal_config, manager_client):
    EstadoDistribuicao.objects.create(
        cnpj=fiscal_config.cnpj, ambiente="homologacao", servico="nfe", ultimo_cstat="656"
    )
    r = manager_client.get(BASE + "estado/")
    assert r.json()[0]["ultimo_cstat"] == "656"
    assert {"cnpj", "servico", "ambiente", "proxima_consulta_em"} <= set(r.json()[0])


@pytest.mark.django_db
def test_manifestar_usa_o_usuario_da_requisicao(fiscal_config, manager_client, monkeypatch):
    nota = _nota(fiscal_config)
    visto = {}

    def falso(config, notas, evento, *, usuario, justificativa="", session=None):
        visto.update(usuario=usuario, evento=evento, justificativa=justificativa, cnpj=config.cnpj)
        NotaRecebida.objects.filter(pk=notas[0].pk).update(manifestacao="confirmada")
        return [ResultadoManifestacao(notas[0].chave, evento, True, "135", "ok", "1")]

    monkeypatch.setattr("apps.fiscal.views.manifestar", falso)
    r = manager_client.post(f"{BASE}{nota.pk}/manifestar/", {"evento": "confirmacao"}, format="json")
    assert r.status_code == 200, r.content
    assert r.json()["manifestacao"] == "confirmada"
    assert visto["usuario"] is manager_client.handler._force_user
    assert visto["cnpj"] == fiscal_config.cnpj


@pytest.mark.django_db
def test_manifestar_recusada_422_e_validacao(fiscal_config, manager_client, monkeypatch):
    nota = _nota(fiscal_config)
    monkeypatch.setattr(
        "apps.fiscal.views.manifestar",
        lambda *a, **k: [ResultadoManifestacao(CHAVE, "confirmacao", False, "650", "Recusado", "")],
    )
    r = manager_client.post(f"{BASE}{nota.pk}/manifestar/", {"evento": "confirmacao"}, format="json")
    assert r.status_code == 422 and r.json() == {"detail": "Recusado", "cstat": "650"}
    r = manager_client.post(f"{BASE}{nota.pk}/manifestar/", {"evento": "xis"}, format="json")
    assert r.status_code == 400


@pytest.mark.django_db
def test_manifestar_nota_cancelada_400(fiscal_config, certificado_ativo, manager_client):
    nota = _nota(fiscal_config, situacao="cancelada")
    r = manager_client.post(f"{BASE}{nota.pk}/manifestar/", {"evento": "confirmacao"}, format="json")
    assert r.status_code == 400
    assert "cancelada" in r.json()["detail"]


@pytest.mark.django_db
def test_manifestar_sem_certificado_400(fiscal_config, manager_client):
    nota = _nota(fiscal_config, empresa_cnpj="99999999000199")
    r = manager_client.post(f"{BASE}{nota.pk}/manifestar/", {"evento": "ciencia"}, format="json")
    assert r.status_code == 400
    assert "certificado" in r.json()["detail"].lower()


@pytest.mark.django_db
def test_manifestar_empresa_so_com_certificado_usa_cnpj_e_ambiente_da_nota(
    fiscal_config, certificado_ativo, manager_client, monkeypatch
):
    fiscal_config.is_active = False
    fiscal_config.save(update_fields=["is_active"])
    nota = _nota(fiscal_config, ambiente="producao")
    visto = {}

    def falso(config, notas, evento, *, usuario, justificativa="", session=None):
        visto.update(cnpj=config.cnpj, ambiente=config.environment)
        return [ResultadoManifestacao(notas[0].chave, evento, True, "135", "ok", "1")]

    monkeypatch.setattr("apps.fiscal.views.manifestar", falso)
    r = manager_client.post(f"{BASE}{nota.pk}/manifestar/", {"evento": "confirmacao"}, format="json")
    assert r.status_code == 200, r.content
    assert visto == {"cnpj": fiscal_config.cnpj, "ambiente": "producao"}


@pytest.mark.django_db
def test_xml_e_pdf_404_sem_xml(fiscal_config, manager_client):
    nota = _nota(fiscal_config)
    for fim in ("xml/", "pdf/"):
        r = manager_client.get(f"{BASE}{nota.pk}/{fim}")
        assert r.status_code == 404
        assert r.json() == {"detail": "XML completo ainda não recebido."}


@pytest.mark.django_db
def test_xml_e_pdf_da_nfe_e_da_nfse(fiscal_config, manager_client):
    nfe = _com_xml(_nota(fiscal_config), "nfe_proc_amostra.xml")
    r = manager_client.get(f"{BASE}{nfe.pk}/xml/")
    assert r.status_code == 200 and r["Content-Type"].startswith("application/xml")
    assert r.content == (FIXTURES / "nfe_proc_amostra.xml").read_bytes()
    r = manager_client.get(f"{BASE}{nfe.pk}/pdf/")
    assert r.status_code == 200 and r["Content-Type"] == "application/pdf"
    assert r.content.startswith(b"%PDF")
    nfse = _com_xml(_nota(fiscal_config, chave="4" * 50, tipo="nfse"), "nfse_v1_02_amostra.xml")
    r = manager_client.get(f"{BASE}{nfse.pk}/pdf/")
    assert r.status_code == 200 and r.content.startswith(b"%PDF")


@pytest.mark.django_db
def test_caminho_fora_do_prefixo_404_e_falha_do_gerador_500(fiscal_config, manager_client, monkeypatch):
    nota = _com_xml(_nota(fiscal_config), "nfe_proc_amostra.xml")
    monkeypatch.setattr(
        "apps.fiscal.views.gerar_danfe_pdf", lambda *a, **k: (_ for _ in ()).throw(ValueError("x"))
    )
    r = manager_client.get(f"{BASE}{nota.pk}/pdf/")
    assert r.status_code == 500 and r.json() == {"detail": "Não foi possível gerar o PDF."}
    NotaRecebida.objects.filter(pk=nota.pk).update(caminho_xml="../etc/passwd")
    assert manager_client.get(f"{BASE}{nota.pk}/xml/").status_code == 404


def test_pdf_sem_logo(monkeypatch):
    from apps.fiscal.proprio import danfe, danfse

    def nao_deve(*a, **k):
        raise AssertionError("logo da DS Car usada")

    monkeypatch.setattr(danfe, "logo_dscar_png", nao_deve)
    monkeypatch.setattr(danfse, "logo_dscar_png", nao_deve)
    assert danfe.gerar_danfe_pdf((FIXTURES / "nfe_proc_amostra.xml").read_bytes(), logo=False)
    assert danfse.gerar_danfse_pdf((FIXTURES / "nfse_v1_02_amostra.xml").read_bytes(), logo=False)


class _ThreadFalsa:
    """Guarda o alvo da thread; ``rodar()`` executa na hora (sem concorrência)."""

    criadas: list["_ThreadFalsa"] = []

    def __init__(self, target=None, daemon=None, **_):
        self.target, self.daemon = target, daemon
        _ThreadFalsa.criadas.append(self)

    def start(self):
        pass

    def rodar(self):
        self.target()


@pytest.fixture
def thread_falsa(monkeypatch):
    _ThreadFalsa.criadas = []
    monkeypatch.setattr("apps.fiscal.views.threading.Thread", _ThreadFalsa)
    monkeypatch.setattr("apps.fiscal.views.connection.close", lambda: None)
    from apps.fiscal import views

    views._SINCRONIZANDO.clear()
    yield _ThreadFalsa
    views._SINCRONIZANDO.clear()


@pytest.mark.django_db
def test_sincronizar_endpoint_dispara_thread_e_responde_202(
    fiscal_config, manager_client, monkeypatch, thread_falsa
):
    chamado = {}
    monkeypatch.setattr(
        "apps.fiscal.views.sincronizar_empresas", lambda cnpj=None: chamado.setdefault("cnpj", cnpj)
    )
    r = manager_client.post(BASE + "sincronizar/", {"empresa_cnpj": fiscal_config.cnpj}, format="json")
    assert r.status_code == 202 and r.json() == {"detail": "Sincronização iniciada."}
    assert len(thread_falsa.criadas) == 1 and thread_falsa.criadas[0].daemon is True
    thread_falsa.criadas[0].rodar()
    assert chamado["cnpj"] == fiscal_config.cnpj

    # a thread terminou: o mesmo CNPJ pode sincronizar de novo
    r = manager_client.post(BASE + "sincronizar/", {"empresa_cnpj": fiscal_config.cnpj}, format="json")
    assert r.json()["detail"] == "Sincronização iniciada."


@pytest.mark.django_db
def test_sincronizar_em_andamento_nao_cria_segunda_thread(fiscal_config, manager_client, thread_falsa):
    corpo = {"empresa_cnpj": fiscal_config.cnpj}
    assert manager_client.post(BASE + "sincronizar/", corpo, format="json").status_code == 202
    r = manager_client.post(BASE + "sincronizar/", corpo, format="json")
    assert r.status_code == 202 and r.json() == {"detail": "Sincronização já em andamento."}
    assert len(thread_falsa.criadas) == 1


@pytest.mark.django_db
def test_sincronizar_erro_na_thread_e_registrado_sem_derrubar(
    fiscal_config, manager_client, monkeypatch, thread_falsa
):
    def estoura(cnpj=None):
        raise RuntimeError("boom")

    monkeypatch.setattr("apps.fiscal.views.sincronizar_empresas", estoura)
    manager_client.post(BASE + "sincronizar/", {}, format="json")
    thread_falsa.criadas[0].rodar()  # não levanta


@pytest.mark.django_db
def test_gerar_estoque_de_entrada_cancelada_e_recusado(fiscal_config, manager_client):
    from apps.fiscal.models import NFeEntrada

    entrada = NFeEntrada.objects.create(chave_acesso=CHAVE, numero="123")
    _nota(fiscal_config, situacao="cancelada", nfe_entrada=entrada)
    r = manager_client.post(f"/api/v1/fiscal/nfe-entrada/{entrada.pk}/gerar-estoque/", {}, format="json")
    assert r.status_code == 400
    assert r.json()["detail"] == "NF-e cancelada pelo emitente; não gera estoque."


@pytest.mark.django_db
@pytest.mark.parametrize("situacao", ["cancelada", "denegada"])
def test_gerar_estoque_de_entrada_manual_com_nota_cancelada_nao_ligada(
    fiscal_config, manager_client, situacao
):
    from apps.fiscal.models import NFeEntrada

    entrada = NFeEntrada.objects.create(chave_acesso=CHAVE, numero="123")
    _nota(fiscal_config, situacao=situacao)  # cancelada antes do XML: sem ligação
    r = manager_client.post(f"/api/v1/fiscal/nfe-entrada/{entrada.pk}/gerar-estoque/", {}, format="json")
    assert r.status_code == 400


@pytest.mark.django_db
def test_entrada_duplicada_por_chave_e_recusada(fiscal_config, manager_client):
    from apps.fiscal.models import NFeEntrada

    NFeEntrada.objects.create(chave_acesso=CHAVE, numero="123")
    r = manager_client.post(
        "/api/v1/fiscal/nfe-entrada/", {"chave_acesso": CHAVE, "numero": "9"}, format="json"
    )
    assert r.status_code == 400
    assert "Já existe entrada para esta chave." in str(r.json())


@pytest.mark.django_db
def test_busca_por_chave(fiscal_config, manager_client):
    _nota(fiscal_config)
    r = manager_client.get(BASE, {"busca": CHAVE[10:30]})
    assert [n["chave"] for n in r.json()["results"]] == [CHAVE]


@pytest.mark.django_db
def test_ciencia_com_falha_nao_pula_a_nfse(fiscal_config, certificado_ativo, monkeypatch):
    chamadas = []

    def sync(config, session=None):
        chamadas.append(config.cnpj)
        return ResultadoSincronizacao(config.cnpj, "nfe", 0, "137", "", None, False)

    def ciencia(config, session=None):
        raise RuntimeError("falhou")

    monkeypatch.setattr("apps.fiscal.proprio.distribuicao_nfe.sincronizar_nfe", sync)
    monkeypatch.setattr("apps.fiscal.proprio.distribuicao_nfse.sincronizar_nfse", sync)
    monkeypatch.setattr("apps.fiscal.proprio.manifestacao.ciencia_automatica", ciencia)
    res = manifesto.sincronizar_empresas(fiscal_config.cnpj)
    assert len(res) == 2 and len(chamadas) == 2 and not any(r.pulado for r in res)


@pytest.mark.django_db
def test_sincronizar_empresas_certificado_ausente_segue(fiscal_config, certificado_ativo, monkeypatch):
    FiscalConfigModel.objects.create(
        cnpj="11111111000111", razao_social="Sem Cert", environment="homologacao"
    )
    chamadas = []

    def sync(config, session=None):
        chamadas.append(config.cnpj)
        return ResultadoSincronizacao(config.cnpj, "nfe", 0, "137", "", None, False)

    monkeypatch.setattr("apps.fiscal.proprio.distribuicao_nfe.sincronizar_nfe", sync)
    monkeypatch.setattr("apps.fiscal.proprio.distribuicao_nfse.sincronizar_nfse", sync)
    monkeypatch.setattr("apps.fiscal.proprio.manifestacao.ciencia_automatica", lambda c, session=None: 0)
    res = manifesto.sincronizar_empresas()
    assert len(res) == 3  # nfe + nfse da empresa com certificado, e o erro da outra
    erro = [r for r in res if r.cnpj == "11111111000111"]
    assert len(erro) == 1 and "certificado" in erro[0].mensagem.lower() and erro[0].pulado
    assert fiscal_config.cnpj in chamadas
    assert [r.cnpj for r in manifesto.sincronizar_empresas(fiscal_config.cnpj)] == [fiscal_config.cnpj] * 2


def test_tarefa_recebe_schema(monkeypatch):
    from apps.fiscal import tasks

    visto = {}
    monkeypatch.setattr(
        "apps.fiscal.proprio.manifesto.sincronizar_empresas",
        lambda cnpj=None: visto.setdefault("rodou", True) and [],
    )
    assert tasks.sincronizar_notas_recebidas.run("tenant_dscar") == 0
    assert visto["rodou"]


@pytest.mark.django_db
def test_destinatarios_inclui_empresa_so_com_certificado(
    fiscal_config, certificado_ativo, settings
):
    settings.FISCAL_AMBIENTE_PADRAO = "producao"
    assert fiscal_config.environment == "homologacao"
    # emissor de homologação não desvia o recebimento do ambiente padrão
    assert [(c.cnpj, c.environment, c.pk) for c in manifesto.destinatarios()] == [
        (fiscal_config.cnpj, "producao", None)
    ]
    fiscal_config.is_active = False
    fiscal_config.save(update_fields=["is_active"])
    assert [(c.cnpj, c.environment, c.pk) for c in manifesto.destinatarios()] == [
        (fiscal_config.cnpj, "producao", None)
    ]
    assert manifesto.destinatarios("00000000000000") == []


@pytest.mark.django_db
def test_sincronizar_empresas_sem_emissor_busca_pelo_certificado(
    fiscal_config, certificado_ativo, settings, monkeypatch
):
    settings.FISCAL_AMBIENTE_PADRAO = "producao"
    fiscal_config.is_active = False
    fiscal_config.save(update_fields=["is_active"])
    vistos = []

    def sync(config, session=None):
        vistos.append((config.cnpj, config.environment))
        return ResultadoSincronizacao(config.cnpj, "nfe", 0, "137", "", None, False)

    monkeypatch.setattr("apps.fiscal.proprio.distribuicao_nfe.sincronizar_nfe", sync)
    monkeypatch.setattr("apps.fiscal.proprio.distribuicao_nfse.sincronizar_nfse", sync)
    monkeypatch.setattr("apps.fiscal.proprio.manifestacao.ciencia_automatica", lambda c, session=None: 0)
    res = manifesto.sincronizar_empresas()
    assert vistos == [(fiscal_config.cnpj, "producao")] * 2
    assert not any(r.pulado for r in res)
