"""Testes do emissor NFS-e nacional próprio (sessão ``requests`` falsa injetada)."""
import base64
import gzip
import os

import pytest
import requests
from django.core.files.storage import default_storage

from apps.fiscal.models import FiscalDocument
from apps.fiscal.proprio.certificado import CertificadoInvalido
from apps.fiscal.proprio.dps import dps_id
from apps.fiscal.proprio.nfse_nacional import NfseNacionalEmissor

CHAVE = "13026032" + "2" * 42  # 50 dígitos


def _xml_nota(toma: str = "12345678909", valor: str = "250.00") -> str:
    return (
        '<NFSe xmlns="http://www.sped.fazenda.gov.br/nfse"><infNFSe Id="NFS' + CHAVE + '">'
        "<nNFSe>77</nNFSe><DPS><infDPS><prest><CNPJ>12345678000195</CNPJ></prest>"
        f"<toma><CPF>{toma}</CPF></toma>"
        f"<valores><vServPrest><vServ>{valor}</vServ></vServPrest></valores>"
        "</infDPS></DPS></infNFSe></NFSe>"
    )


XML_NOTA = _xml_nota()


def _b64gz(texto: str) -> str:
    return base64.b64encode(gzip.compress(texto.encode())).decode()


class FakeResp:
    def __init__(self, status: int, body: dict | None = None) -> None:
        self.status_code = status
        self._body = body
        self.text = ""
        self.content = b""
        self.headers: dict = {}

    def json(self) -> dict:
        if self._body is None:
            raise ValueError("sem corpo")
        return self._body


class FakeSession:
    """Respostas por (método, sufixo da URL); exceções são levantadas."""

    def __init__(self, respostas: dict) -> None:
        self.respostas = respostas
        self.chamadas: list[tuple[str, str, dict | None]] = []

    def request(self, method, url, json=None, **kw):
        self.chamadas.append((method, url, json))
        for (m, sufixo), resp in self.respostas.items():
            if m == method and url.endswith(sufixo):
                if isinstance(resp, Exception):
                    raise resp
                return resp
        return FakeResp(404, {"erros": [{"Codigo": "E404", "Descricao": "não encontrado"}]})

    def close(self) -> None:
        pass

    def posts(self) -> list:
        return [c for c in self.chamadas if c[0] == "POST"]


@pytest.fixture
def storage_memoria(settings):
    settings.STORAGES = {
        **settings.STORAGES,
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    }


def _ok() -> FakeResp:
    return FakeResp(
        201, {"idDps": "x", "chaveAcesso": CHAVE, "nfseXmlGZipB64": _b64gz(XML_NOTA)}
    )


@pytest.mark.django_db
def test_emite_e_guarda_xml(fiscal_config, certificado_ativo, payload_particular, storage_memoria):
    sessao = FakeSession({("POST", "/nfse"): _ok()})
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.emit_nfse("ref-1", payload_particular)
    assert resp.status_code == 201
    assert resp.data["status"] == "autorizado"
    assert resp.data["chave_nfse"] == CHAVE
    assert resp.data["numero_nfse"] == "77"
    assert default_storage.exists(resp.data["caminho_xml_nota_fiscal"])
    assert resp.data["caminho_xml_nota_fiscal"] == (
        f"fiscal-proprio/{fiscal_config.cnpj}/nfse/{CHAVE}.xml"
    )
    corpo = sessao.posts()[0][2]
    xml = gzip.decompress(base64.b64decode(corpo["dpsXmlGZipB64"]))
    assert b"<Signature" in xml
    assert xml.startswith(b'<?xml version="1.0" encoding="UTF-8"?><DPS ')
    assert b'versao="1.02"' in xml


# Formato da resposta 400 real da Sefin restrita (16/12/2026): o Complemento traz o detalhe.
CORPO_400_REAL = {
    "tipoAmbiente": 2,
    "versaoAplicativo": "SefinNacional_1.8.0",
    "erros": [
        {
            "Codigo": "E1235",
            "Descricao": "Falha no esquema XML do DPS.",
            "Complemento": (
                "The element 'infDPS' in namespace 'http://www.sped.fazenda.gov.br/nfse' "
                "has invalid child element 'serv'. List of possible elements expected: "
                "'indDest'."
            ),
        }
    ],
}
MSG_400_REAL = (
    "Falha no esquema XML do DPS. — The element 'infDPS' in namespace "
    "'http://www.sped.fazenda.gov.br/nfse' has invalid child element 'serv'. "
    "List of possible elements expected: 'indDest'."
)


@pytest.mark.django_db
def test_rejeicao_junta_descricao_e_complemento(
    fiscal_config, certificado_ativo, payload_particular
):
    sessao = FakeSession({("POST", "/nfse"): FakeResp(400, CORPO_400_REAL)})
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.emit_nfse("ref-1", payload_particular)
    assert resp.data["erros"] == [{"codigo": "E1235", "mensagem": MSG_400_REAL}]


def test_urls_da_sefin_e_do_adn() -> None:
    from apps.fiscal.proprio.nfse_nacional import CAMINHO_RETENCOES, URL_ADN, URL_SEFIN

    assert URL_SEFIN == {
        "producao": "https://sefin.nfse.gov.br/v2",
        "homologacao": "https://sefin.producaorestrita.nfse.gov.br/SefinNacional",
    }
    assert URL_ADN == {
        "producao": "https://adn.nfse.gov.br/v2",
        "homologacao": "https://adn.producaorestrita.nfse.gov.br",
    }
    assert CAMINHO_RETENCOES == "/parametrizacao/{municipio}/{competencia}/retencoes"


@pytest.mark.parametrize(
    ("chave", "valida"),
    [
        (CHAVE, True),
        ("420240422000000000000000000000000001260300007K2Q93", True),  # 1.02 alfanumérica
        ("420240422000000000000000000000000001260300007k2q93", False),
        ("1" * 49, False),
        ("", False),
    ],
)
def test_chave_valida_segue_o_padrao_1_02(chave, valida) -> None:
    from apps.fiscal.proprio.nfse_nacional import _chave_valida

    assert _chave_valida(chave) is valida


@pytest.mark.django_db
def test_rejeicao_vira_erros(fiscal_config, certificado_ativo, payload_particular):
    sessao = FakeSession(
        {("POST", "/nfse"): FakeResp(400, {"erros": [{"Codigo": "E0312", "Descricao": "Falha"}]})}
    )
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.emit_nfse("ref-1", payload_particular)
    assert resp.status_code == 400
    assert resp.data == {
        "status": "erro_autorizacao",
        "erros": [{"codigo": "E0312", "mensagem": "Falha"}],
    }


def _id_dps(fiscal_config, payload) -> str:
    return dps_id(
        payload["codigo_municipio_emissora"],
        fiscal_config.cnpj,
        payload["serie_dps"],
        payload["numero_dps"],
    )


@pytest.mark.django_db
def test_timeout_consulta_e_adota_nota_existente(
    fiscal_config, certificado_ativo, payload_particular, storage_memoria
):
    id_dps = _id_dps(fiscal_config, payload_particular)
    sessao = FakeSession(
        {
            ("POST", "/nfse"): requests.Timeout("lento"),
            ("GET", f"/dps/{id_dps}"): FakeResp(200, {"idDps": id_dps, "chaveAcesso": CHAVE}),
            ("GET", f"/nfse/{CHAVE}"): FakeResp(
                200, {"chaveAcesso": CHAVE, "nfseXmlGZipB64": _b64gz(XML_NOTA)}
            ),
        }
    )
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.emit_nfse("ref-1", payload_particular)
    assert resp.data["status"] == "autorizado"
    assert resp.data["chave_nfse"] == CHAVE
    assert len(sessao.posts()) == 1


@pytest.mark.django_db
def test_duplicidade_cai_na_consulta(
    fiscal_config, certificado_ativo, payload_particular, storage_memoria
):
    id_dps = _id_dps(fiscal_config, payload_particular)
    sessao = FakeSession(
        {
            ("POST", "/nfse"): FakeResp(409, {"erros": [{"Codigo": "E0014", "Descricao": "dup"}]}),
            ("GET", f"/dps/{id_dps}"): FakeResp(200, {"chaveAcesso": CHAVE}),
            ("GET", f"/nfse/{CHAVE}"): FakeResp(200, {"nfseXmlGZipB64": _b64gz(XML_NOTA)}),
        }
    )
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.emit_nfse("ref-1", payload_particular)
    assert resp.data["status"] == "autorizado"


@pytest.mark.django_db
def test_timeout_sem_nota_devolve_503(fiscal_config, certificado_ativo, payload_particular):
    sessao = FakeSession({("POST", "/nfse"): requests.ConnectionError("caiu")})
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.emit_nfse("ref-1", payload_particular)
    assert resp.status_code == 503
    assert resp.data["erros"][0]["codigo"] == "TIMEOUT"


@pytest.mark.django_db
def test_xsd_invalido_nao_chama_rede(fiscal_config, certificado_ativo, payload_particular):
    payload_particular.pop("cnpj_prestador")
    sessao = FakeSession({})
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.emit_nfse("ref-1", payload_particular)
    assert resp.status_code == 400
    assert resp.data["erros"][0]["codigo"] == "XSD"
    assert sessao.chamadas == []


@pytest.mark.django_db
def test_valueerror_do_dps_vira_dados(fiscal_config, certificado_ativo, payload_particular):
    payload_particular["chave_nfse_substituida"] = "1" * 50
    payload_particular["codigo_justificativa_substituicao"] = "77"
    sessao = FakeSession({})
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.emit_nfse("ref-1", payload_particular)
    assert resp.status_code == 400
    assert resp.data["erros"][0]["codigo"] == "DADOS"
    assert "77" in resp.data["erros"][0]["mensagem"]
    assert sessao.chamadas == []


@pytest.mark.django_db
def test_certificado_vencido_nao_envia(
    fiscal_config, certificado_vencido_salvo, payload_particular
):
    sessao = FakeSession({})
    with pytest.raises(CertificadoInvalido, match="vencido em"):
        with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
            em.emit_nfse("ref-1", payload_particular)
    assert sessao.chamadas == []


@pytest.mark.django_db
def test_close_apaga_pem(fiscal_config, certificado_ativo):
    em = NfseNacionalEmissor(fiscal_config)
    caminhos = list(em._mtls.session.cert)
    assert len(caminhos) == 2
    for c in caminhos:
        assert os.path.exists(c)
        assert os.stat(c).st_mode & 0o777 == 0o600
    em.close()
    em.close()  # idempotente
    assert not any(os.path.exists(c) for c in caminhos)


@pytest.mark.django_db
def test_exit_apaga_pem(fiscal_config, certificado_ativo):
    with NfseNacionalEmissor(fiscal_config) as em:
        caminhos = list(em._mtls.session.cert)
    assert not any(os.path.exists(c) for c in caminhos)


def _doc(fiscal_config, payload, key=CHAVE):
    return FiscalDocument.objects.create(
        document_type="nfse",
        ref="ref-doc",
        config=fiscal_config,
        key=key,
        payload_enviado=payload,
        manual_reason="teste",
        environment="homologacao",
    )


@pytest.mark.django_db
def test_cancelamento_envia_evento(fiscal_config, certificado_ativo, payload_particular):
    _doc(fiscal_config, payload_particular)
    sessao = FakeSession({("POST", f"/nfse/{CHAVE}/eventos"): FakeResp(201, {})})
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.cancel_nfse("ref-doc", "Erro na emissão da nota fiscal")
    assert resp.data == {"status": "cancelado"}
    corpo = sessao.posts()[0][2]
    xml = gzip.decompress(base64.b64decode(corpo["pedidoRegistroEventoXmlGZipB64"]))
    assert b"<Signature" in xml and b"e101101" in xml
    assert xml.startswith(b'<?xml version="1.0" encoding="UTF-8"?><pedRegEvento ')
    assert b'versao="1.02"' in xml


@pytest.mark.django_db
def test_cancelamento_rejeitado(fiscal_config, certificado_ativo, payload_particular):
    _doc(fiscal_config, payload_particular)
    sessao = FakeSession(
        {
            ("POST", f"/nfse/{CHAVE}/eventos"): FakeResp(
                400, {"erros": [{"Codigo": "E1", "Descricao": "não"}]}
            )
        }
    )
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.cancel_nfse("ref-doc", "Erro na emissão da nota fiscal")
    assert resp.status_code == 400
    assert resp.data["erros"] == [{"codigo": "E1", "mensagem": "não"}]


@pytest.mark.django_db
def test_cancelamento_rejeitado_traz_o_complemento(
    fiscal_config, certificado_ativo, payload_particular
):
    _doc(fiscal_config, payload_particular)
    sessao = FakeSession({("POST", f"/nfse/{CHAVE}/eventos"): FakeResp(400, CORPO_400_REAL)})
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.cancel_nfse("ref-doc", "Erro na emissão da nota fiscal")
    assert resp.data["erros"] == [{"codigo": "E1235", "mensagem": MSG_400_REAL}]


@pytest.mark.django_db
def test_consulta_por_chave(fiscal_config, certificado_ativo, payload_particular, storage_memoria):
    _doc(fiscal_config, payload_particular)
    sessao = FakeSession(
        {("GET", f"/nfse/{CHAVE}"): FakeResp(200, {"nfseXmlGZipB64": _b64gz(XML_NOTA)})}
    )
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.consult_nfse("ref-doc")
    assert resp.data["status"] == "autorizado"
    assert resp.data["numero_nfse"] == "77"


@pytest.mark.django_db
def test_consulta_sem_chave_usa_dps(
    fiscal_config, certificado_ativo, payload_particular, storage_memoria
):
    _doc(fiscal_config, payload_particular, key="")
    id_dps = _id_dps(fiscal_config, payload_particular)
    sessao = FakeSession(
        {
            ("GET", f"/dps/{id_dps}"): FakeResp(200, {"chaveAcesso": CHAVE}),
            ("GET", f"/nfse/{CHAVE}"): FakeResp(200, {"nfseXmlGZipB64": _b64gz(XML_NOTA)}),
        }
    )
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.consult_nfse("ref-doc")
    assert resp.data["status"] == "autorizado"


def _dps_ok(id_dps: str, xml: str = XML_NOTA) -> dict:
    return {
        ("GET", f"/dps/{id_dps}"): FakeResp(200, {"chaveAcesso": CHAVE}),
        ("GET", f"/nfse/{CHAVE}"): FakeResp(200, {"nfseXmlGZipB64": _b64gz(xml)}),
    }


@pytest.mark.django_db
def test_5xx_adota_nota_existente(
    fiscal_config, certificado_ativo, payload_particular, storage_memoria
):
    id_dps = _id_dps(fiscal_config, payload_particular)
    sessao = FakeSession({("POST", "/nfse"): FakeResp(504, None), **_dps_ok(id_dps)})
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.emit_nfse("ref-1", payload_particular)
    assert resp.data["status"] == "autorizado"
    assert len(sessao.posts()) == 1


@pytest.mark.django_db
def test_5xx_sem_nota_devolve_503(fiscal_config, certificado_ativo, payload_particular):
    sessao = FakeSession({("POST", "/nfse"): FakeResp(502, None)})
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.emit_nfse("ref-1", payload_particular)
    assert resp.status_code == 503
    assert resp.data["erros"][0]["codigo"] == "TIMEOUT"


@pytest.mark.django_db
def test_certificado_de_outro_cnpj_nao_cria_emissor(
    fiscal_config, certificado_ativo, payload_particular
):
    fiscal_config.cnpj = "11222333000181"
    sessao = FakeSession({})
    with pytest.raises(CertificadoInvalido):
        NfseNacionalEmissor(fiscal_config, session=sessao)
    assert sessao.chamadas == []


@pytest.mark.django_db
def test_prestador_diferente_do_certificado(fiscal_config, certificado_ativo, payload_particular):
    payload_particular["cnpj_prestador"] = "11222333000181"
    sessao = FakeSession({})
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.emit_nfse("ref-1", payload_particular)
    assert resp.status_code == 400
    assert resp.data["erros"][0]["codigo"] == "DADOS"
    assert sessao.chamadas == []


@pytest.mark.django_db
def test_nota_de_outro_tomador_nao_e_adotada(
    fiscal_config, certificado_ativo, payload_particular, storage_memoria
):
    id_dps = _id_dps(fiscal_config, payload_particular)
    sessao = FakeSession(
        {
            ("POST", "/nfse"): FakeResp(409, {"erros": [{"Codigo": "E0014", "Descricao": "dup"}]}),
            **_dps_ok(id_dps, _xml_nota(toma="98765432100")),
        }
    )
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.emit_nfse("ref-1", payload_particular)
    assert resp.status_code == 409
    assert resp.data["erros"][0]["codigo"] == "DPS_DE_OUTRA_NOTA"
    assert not default_storage.exists(f"fiscal-proprio/{fiscal_config.cnpj}/nfse/{CHAVE}.xml")


@pytest.mark.django_db
def test_duplicidade_com_timeout_na_consulta_vira_503(
    fiscal_config, certificado_ativo, payload_particular
):
    id_dps = _id_dps(fiscal_config, payload_particular)
    sessao = FakeSession(
        {
            ("POST", "/nfse"): FakeResp(409, {"erros": [{"Codigo": "E0014", "Descricao": "d"}]}),
            ("GET", f"/dps/{id_dps}"): requests.Timeout("x"),
        }
    )
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.emit_nfse("ref-1", payload_particular)
    assert resp.status_code == 503


@pytest.mark.django_db
def test_chave_obtida_mas_nota_com_timeout_guarda_chave(
    fiscal_config, certificado_ativo, payload_particular
):
    id_dps = _id_dps(fiscal_config, payload_particular)
    sessao = FakeSession(
        {
            ("POST", "/nfse"): requests.Timeout("x"),
            ("GET", f"/dps/{id_dps}"): FakeResp(200, {"chaveAcesso": CHAVE}),
            ("GET", f"/nfse/{CHAVE}"): requests.Timeout("x"),
        }
    )
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.emit_nfse("ref-1", payload_particular)
    assert resp.status_code == 503
    assert resp.data["chave_nfse"] == CHAVE
    assert resp.data["status"] != "autorizado"


@pytest.mark.django_db
def test_2xx_sem_chave_cai_na_consulta(
    fiscal_config, certificado_ativo, payload_particular, storage_memoria
):
    id_dps = _id_dps(fiscal_config, payload_particular)
    sessao = FakeSession({("POST", "/nfse"): FakeResp(201, {}), **_dps_ok(id_dps)})
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.emit_nfse("ref-1", payload_particular)
    assert resp.data["status"] == "autorizado"
    assert resp.data["chave_nfse"] == CHAVE


@pytest.mark.django_db
def test_2xx_sem_chave_e_sem_nota_devolve_503(
    fiscal_config, certificado_ativo, payload_particular
):
    sessao = FakeSession({("POST", "/nfse"): FakeResp(201, {})})
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.emit_nfse("ref-1", payload_particular)
    assert resp.status_code == 503


@pytest.mark.django_db
def test_consulta_e_cancelamento_sem_documento(fiscal_config, certificado_ativo):
    with NfseNacionalEmissor(fiscal_config, session=FakeSession({})) as em:
        assert em.consult_nfse("nada").status_code == 404
        assert em.cancel_nfse("nada", "Erro na emissão da nota").data["erros"][0][
            "codigo"
        ] == "NAO_ENCONTRADA"


@pytest.mark.django_db
def test_cancelamento_sem_chave_de_50_digitos(
    fiscal_config, certificado_ativo, payload_particular
):
    _doc(fiscal_config, payload_particular, key="1234" * 11)
    sessao = FakeSession({})
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.cancel_nfse("ref-doc", "Erro na emissão da nota fiscal")
    assert resp.status_code == 400
    assert resp.data["erros"][0]["mensagem"] == "Nota sem chave de acesso nacional."
    assert sessao.chamadas == []


@pytest.mark.django_db
@pytest.mark.parametrize(
    "consulta_dps",
    [FakeResp(404, {"erros": [{"Codigo": "E404", "Descricao": "x"}]}), FakeResp(200, {})],
)
def test_duplicidade_nao_adotavel_vira_503_e_nunca_rejeicao(
    fiscal_config, certificado_ativo, payload_particular, consulta_dps
):
    id_dps = _id_dps(fiscal_config, payload_particular)
    sessao = FakeSession(
        {
            ("POST", "/nfse"): FakeResp(409, {"erros": [{"Codigo": "E0014", "Descricao": "d"}]}),
            ("GET", f"/dps/{id_dps}"): consulta_dps,
        }
    )
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.emit_nfse("ref-1", payload_particular)
    assert resp.status_code == 503
    assert resp.data["erros"][0]["codigo"] == "TIMEOUT"
    assert resp.data.get("status") != "erro_autorizacao"


@pytest.mark.django_db
def test_duplicidade_com_xml_corrompido_vira_503_pendente(
    fiscal_config, certificado_ativo, payload_particular
):
    id_dps = _id_dps(fiscal_config, payload_particular)
    sessao = FakeSession(
        {
            ("POST", "/nfse"): FakeResp(409, {"erros": [{"Codigo": "E0014", "Descricao": "d"}]}),
            ("GET", f"/dps/{id_dps}"): FakeResp(200, {"chaveAcesso": CHAVE}),
            ("GET", f"/nfse/{CHAVE}"): FakeResp(200, {"nfseXmlGZipB64": "@@nao-e-base64@@"}),
        }
    )
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.emit_nfse("ref-1", payload_particular)
    assert resp.status_code == 503
    assert resp.data["status"] == "pendente"
    assert resp.data["chave_nfse"] == CHAVE


@pytest.mark.django_db
def test_autorizacao_com_gzip_corrompido_vira_503_pendente(
    fiscal_config, certificado_ativo, payload_particular
):
    ruim = base64.b64encode(b"isto nao e gzip").decode()
    sessao = FakeSession(
        {("POST", "/nfse"): FakeResp(201, {"chaveAcesso": CHAVE, "nfseXmlGZipB64": ruim})}
    )
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.emit_nfse("ref-1", payload_particular)
    assert resp.status_code == 503
    assert resp.data["status"] == "pendente"
    assert resp.data["chave_nfse"] == CHAVE


def _doc_pendente(fiscal_config, payload, ref="ref-pend", key=""):
    return FiscalDocument.objects.create(
        document_type="nfse", status="pending", ref=ref, config=fiscal_config,
        manual_reason="teste", payload_enviado=payload, key=key,
    )


@pytest.mark.django_db
def test_consulta_pendente_sem_dps_no_sefin_reenvia_mesma_dps(
    fiscal_config, certificado_ativo, payload_particular, storage_memoria
):
    id_dps = _id_dps(fiscal_config, payload_particular)
    _doc_pendente(fiscal_config, payload_particular)
    sessao = FakeSession({("POST", "/nfse"): _ok()})  # GET /dps cai no 404 padrão
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.consult_nfse("ref-pend")
    assert resp.data["status"] == "autorizado"
    assert len(sessao.posts()) == 1
    enviado = gzip.decompress(base64.b64decode(sessao.posts()[0][2]["dpsXmlGZipB64"]))
    assert id_dps.encode() in enviado


@pytest.mark.django_db
def test_consulta_pendente_com_dps_no_sefin_adota_sem_post(
    fiscal_config, certificado_ativo, payload_particular, storage_memoria
):
    id_dps = _id_dps(fiscal_config, payload_particular)
    _doc_pendente(fiscal_config, payload_particular)
    sessao = FakeSession(_dps_ok(id_dps))
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.consult_nfse("ref-pend")
    assert resp.data["status"] == "autorizado"
    assert sessao.posts() == []


@pytest.mark.django_db
def test_consulta_pendente_dps_com_erro_nao_404_nao_reenvia(
    fiscal_config, certificado_ativo, payload_particular
):
    id_dps = _id_dps(fiscal_config, payload_particular)
    _doc_pendente(fiscal_config, payload_particular)
    sessao = FakeSession({("GET", f"/dps/{id_dps}"): FakeResp(500, None)})
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.consult_nfse("ref-pend")
    assert sessao.posts() == []
    assert resp.status_code == 404


@pytest.mark.django_db
def test_reenvio_rejeitado_pela_sefin_devolve_erro_autorizacao(
    fiscal_config, certificado_ativo, payload_particular
):
    _doc_pendente(fiscal_config, payload_particular)
    sessao = FakeSession(
        {("POST", "/nfse"): FakeResp(400, {"erros": [{"Codigo": "E9", "Descricao": "ruim"}]})}
    )
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.consult_nfse("ref-pend")
    assert resp.status_code == 400
    assert resp.data["status"] == "erro_autorizacao"
    assert len(sessao.posts()) == 1


@pytest.mark.django_db
def test_nao_reenvia_para_ambiente_diferente_do_documento(
    fiscal_config, certificado_ativo, payload_particular
):
    doc = _doc_pendente(fiscal_config, payload_particular)
    assert doc.environment == "homologacao"
    fiscal_config.environment = "producao"
    fiscal_config.save(update_fields=["environment"])
    sessao = FakeSession({("POST", "/nfse"): _ok()})
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.consult_nfse("ref-pend")
    assert sessao.posts() == []
    assert resp.status_code == 404


# ── Task 14: pendências antes da produção ──────────────────────────────────────


class _StorageQuebrado:
    """Storage fora do ar (S3/disco): toda operação levanta."""

    def exists(self, caminho: str) -> bool:
        raise OSError("storage fora do ar")

    def delete(self, caminho: str) -> None:
        raise OSError("storage fora do ar")

    def save(self, caminho: str, conteudo) -> str:
        raise OSError("storage fora do ar")


@pytest.mark.django_db
def test_falha_ao_guardar_xml_mantem_autorizada_com_o_xml_na_resposta(
    fiscal_config, certificado_ativo, payload_particular, monkeypatch
):
    from apps.fiscal.proprio import nfse_nacional

    monkeypatch.setattr(nfse_nacional, "default_storage", _StorageQuebrado())
    sessao = FakeSession({("POST", "/nfse"): _ok()})
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.emit_nfse("ref-1", payload_particular)
    assert resp.status_code == 201
    assert resp.data["status"] == "autorizado"
    assert resp.data["chave_nfse"] == CHAVE
    assert resp.data["numero_nfse"] == "77"
    assert resp.data["caminho_xml_nota_fiscal"] == ""
    assert resp.data["caminho_pdf"] == ""
    xml = gzip.decompress(base64.b64decode(resp.data["nfse_xml_gzip_b64"]))
    assert xml == XML_NOTA.encode()


@pytest.mark.django_db
def test_erro_da_sefin_mascara_cpf_e_cnpj_e_mantem_o_codigo(
    fiscal_config, certificado_ativo, payload_particular
):
    corpo = {
        "erros": [
            {
                "Codigo": "E0116",
                "Descricao": "Tomador 12345678909 inválido.",
                "Complemento": "CNPJ 11.222.333/0001-81, CPF 123.456.789-09, 11222333000181",
            }
        ]
    }
    sessao = FakeSession({("POST", "/nfse"): FakeResp(400, corpo)})
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.emit_nfse("ref-1", payload_particular)
    assert resp.data["erros"] == [
        {
            "codigo": "E0116",
            "mensagem": "Tomador *** inválido. — CNPJ ***, CPF ***, ***",
        }
    ]


@pytest.mark.django_db
def test_erro_de_xsd_local_mascara_o_documento(
    fiscal_config, certificado_ativo, payload_particular
):
    payload_particular["cep_tomador"] = "12345678909"  # 11 dígitos: o XSD cita o valor
    sessao = FakeSession({})
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.emit_nfse("ref-1", payload_particular)
    erro = resp.data["erros"][0]
    assert erro["codigo"] == "XSD"
    assert "12345678909" not in erro["mensagem"]
    assert "***" in erro["mensagem"]


@pytest.mark.django_db
@pytest.mark.parametrize("http", [401, 403])
def test_certificado_recusado_fica_pendente_com_mensagem(
    fiscal_config, certificado_ativo, payload_particular, http
):
    sessao = FakeSession({("POST", "/nfse"): FakeResp(http, None)})
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.emit_nfse("ref-1", payload_particular)
    assert resp.status_code == 503
    assert resp.data["status"] == "pendente"
    assert resp.data["erros"] == [
        {
            "codigo": f"HTTP_{http}",
            "mensagem": (
                "A Receita recusou o certificado (HTTP 401/403): "
                "confira o certificado do emissor."
            ),
        }
    ]


@pytest.mark.django_db
def test_429_sem_nota_fica_pendente(fiscal_config, certificado_ativo, payload_particular):
    id_dps = _id_dps(fiscal_config, payload_particular)
    sessao = FakeSession({("POST", "/nfse"): FakeResp(429, None)})
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.emit_nfse("ref-1", payload_particular)
    assert resp.status_code == 503
    assert resp.data["erros"][0]["codigo"] == "TIMEOUT"
    assert ("GET", f"{em.base}/dps/{id_dps}", None) in sessao.chamadas


@pytest.mark.django_db
def test_429_adota_nota_existente(
    fiscal_config, certificado_ativo, payload_particular, storage_memoria
):
    id_dps = _id_dps(fiscal_config, payload_particular)
    sessao = FakeSession({("POST", "/nfse"): FakeResp(429, None), **_dps_ok(id_dps)})
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.emit_nfse("ref-1", payload_particular)
    assert resp.data["status"] == "autorizado"


@pytest.mark.django_db
def test_reenvio_com_falha_local_vira_erro_autorizacao(
    fiscal_config, certificado_ativo, payload_particular
):
    payload_particular["cnpj_prestador"] = "11222333000181"  # não é o do certificado
    _doc_pendente(fiscal_config, payload_particular)
    sessao = FakeSession({})  # GET /dps cai no 404 padrão → reenvio
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.consult_nfse("ref-pend")
    assert resp.status_code == 400
    assert resp.data["status"] == "erro_autorizacao"
    assert resp.data["erros"][0]["codigo"] == "DADOS"
    assert sessao.posts() == []


@pytest.mark.django_db
def test_consulta_pendente_faz_um_so_get_da_dps(
    fiscal_config, certificado_ativo, payload_particular, storage_memoria
):
    id_dps = _id_dps(fiscal_config, payload_particular)
    _doc_pendente(fiscal_config, payload_particular)
    sessao = FakeSession(_dps_ok(id_dps))
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.consult_nfse("ref-pend")
    assert resp.data["status"] == "autorizado"
    gets_dps = [c for c in sessao.chamadas if c[0] == "GET" and "/dps/" in c[1]]
    assert len(gets_dps) == 1


# ── validar: a parte local do envio, sem rede (fase 0 da emissão) ─────────────────


@pytest.mark.django_db
@pytest.mark.parametrize(
    "estraga",
    [
        lambda p: p.pop("cnpj_prestador"),  # XSD
        lambda p: p.update(cnpj_prestador="11222333000181"),  # prestador ≠ certificado
        lambda p: p.update(  # ValueError do montar_dps → DADOS
            chave_nfse_substituida="1" * 50, codigo_justificativa_substituicao="77"
        ),
    ],
)
def test_validar_devolve_a_mesma_recusa_do_envio_sem_rede(
    fiscal_config, certificado_ativo, payload_particular, estraga
):
    estraga(payload_particular)
    sessao = FakeSession({})
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        recusa = em.validar(dict(payload_particular))
        envio = em.emit_nfse("ref-1", dict(payload_particular))
    assert recusa is not None and recusa.status_code == 400
    assert recusa.data == envio.data
    assert sessao.chamadas == []


@pytest.mark.django_db
def test_validar_payload_valido_devolve_none_sem_rede(
    fiscal_config, certificado_ativo, payload_particular
):
    sessao = FakeSession({})
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        assert em.validar(payload_particular) is None
    assert sessao.chamadas == []


@pytest.mark.django_db
def test_cancelamento_repetido_ja_registrado_na_sefin_conta_como_cancelado(
    fiscal_config, certificado_ativo, payload_particular
):
    _doc(fiscal_config, payload_particular)
    sessao = FakeSession(
        {
            ("POST", f"/nfse/{CHAVE}/eventos"): FakeResp(
                400, {"erros": [{"Codigo": "E0840", "Descricao": "já existe evento"}]}
            ),
            ("GET", f"/nfse/{CHAVE}/eventos/101101/1"): FakeResp(
                200, {"eventos": [{"tipoEvento": "101101", "arquivoXml": "H4sI"}]}
            ),
        }
    )
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.cancel_nfse("ref-doc", "Erro na emissão da nota fiscal")
    assert (resp.status_code, resp.data) == (200, {"status": "cancelado"})


@pytest.mark.django_db
@pytest.mark.parametrize(
    "consulta",
    [FakeResp(404, {"erros": []}), FakeResp(200, {"eventos": []}), requests.Timeout()],
    ids=["sem-evento", "lista-vazia", "timeout"],
)
def test_cancelamento_recusado_sem_evento_na_sefin_mantem_a_recusa(
    fiscal_config, certificado_ativo, payload_particular, consulta
):
    _doc(fiscal_config, payload_particular)
    sessao = FakeSession(
        {
            ("POST", f"/nfse/{CHAVE}/eventos"): FakeResp(
                400, {"erros": [{"Codigo": "E1", "Descricao": "não"}]}
            ),
            ("GET", f"/nfse/{CHAVE}/eventos/101101/1"): consulta,
        }
    )
    with NfseNacionalEmissor(fiscal_config, session=sessao) as em:
        resp = em.cancel_nfse("ref-doc", "Erro na emissão da nota fiscal")
    assert resp.status_code == 400
    assert resp.data["erros"] == [{"codigo": "E1", "mensagem": "não"}]
    assert ("GET", f"/nfse/{CHAVE}/eventos/101101/1") in [
        (m, u[-len(f"/nfse/{CHAVE}/eventos/101101/1"):]) for m, u, _ in sessao.chamadas
    ]
