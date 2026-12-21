"""Emissor próprio de NF-e/NFC-e na SEFAZ-AM (sessão falsa: registra chamadas, sem rede)."""

from datetime import timedelta
from decimal import Decimal

import pytest
import requests
from lxml import etree

from django.core.files.storage import default_storage
from django.utils import timezone

from apps.fiscal.proprio.manifesto import guardar_xml
from apps.fiscal.proprio.nfe_sefaz import X_COND_USO, NfeSefazEmissor
from apps.fiscal.proprio.sefaz_am import XSD_ENV_CANC, XSD_ENV_CCE, XSD_INUT
from apps.fiscal.proprio.sefaz_soap import validar_xsd
from apps.fiscal.services.nfce_builder import NfceBuilder, NfceItem
from apps.fiscal.tests.proprio import test_nfe_xml, test_nfse_nacional
from apps.fiscal.tests.proprio.test_nfe_xml import _dados, _item, _payload_nfe, _pessoa

config_nfe = test_nfe_xml.config_nfe  # fixtures reaproveitadas
storage_memoria = test_nfse_nacional.storage_memoria

NFE = "http://www.portalfiscal.inf.br/nfe"
DS = "http://www.w3.org/2000/09/xmldsig#"
NSS = {"n": NFE, "ds": DS}
WSDL = "http://www.portalfiscal.inf.br/nfe/wsdl/"
PROT = "113260000000001"
ESQ = XSD_INUT.parent.parent


class _Resp:
    def __init__(self, content: bytes) -> None:
        self.status_code, self.content = 200, content


class SessaoFalsa:
    """Respostas por serviço (último trecho da URL), em fila; exceções são levantadas."""

    def __init__(self, **respostas: list) -> None:
        self.respostas = respostas
        self.chamadas: list[tuple[str, etree._Element]] = []

    def post(self, url, data=None, headers=None, timeout=None, **kw):
        servico = url.rsplit("/", 1)[1]
        corpo = etree.fromstring(data).xpath("//*[local-name()='nfeDadosMsg']/*")[0]
        self.chamadas.append((url, corpo))
        resp = self.respostas[servico].pop(0)
        if isinstance(resp, Exception):
            raise resp
        return _Resp(
            (
                '<soap:Envelope xmlns:soap="http://www.w3.org/2003/05/soap-envelope"><soap:Body>'
                f'<nfeResultMsg xmlns="{WSDL}X">{resp}</nfeResultMsg></soap:Body></soap:Envelope>'
            ).encode()
        )

    def close(self) -> None:
        pass

    def servicos(self) -> list[str]:
        return [u.rsplit("/", 1)[1] for u, _ in self.chamadas]


def _prot(chave: str, cstat: str = "100", motivo: str = "Autorizado o uso da NF-e") -> str:
    autorizado = cstat in ("100", "150")
    return (
        f'<protNFe versao="4.00"><infProt><tpAmb>2</tpAmb><verAplic>AM4.00</verAplic>'
        f"<chNFe>{chave}</chNFe><dhRecbto>2026-12-18T10:31:00-04:00</dhRecbto>"
        + (
            f"<nProt>{PROT}</nProt>"
            if autorizado
            else ""
        )
        + f"<cStat>{cstat}</cStat><xMotivo>{motivo}</xMotivo></infProt></protNFe>"
    )


def _ret_envi(chave: str, cstat: str = "100", motivo: str = "Autorizado o uso da NF-e") -> str:
    return (
        f'<retEnviNFe xmlns="{NFE}" versao="4.00"><tpAmb>2</tpAmb><verAplic>AM4.00</verAplic>'
        "<cStat>104</cStat><xMotivo>Lote processado</xMotivo><cUF>13</cUF>"
        f"<dhRecbto>2026-12-18T10:31:00-04:00</dhRecbto>{_prot(chave, cstat, motivo)}</retEnviNFe>"
    )


def _ret_cons(chave: str, cstat: str = "100", motivo: str = "Autorizado o uso da NF-e") -> str:
    prot = _prot(chave, cstat, motivo) if cstat in ("100", "150") else ""
    return (
        f'<retConsSitNFe xmlns="{NFE}" versao="4.00"><tpAmb>2</tpAmb><verAplic>AM4.00</verAplic>'
        f"<cStat>{cstat}</cStat><xMotivo>{motivo}</xMotivo><cUF>13</cUF>"
        f"<dhRecbto>2026-12-18T10:40:00-04:00</dhRecbto><chNFe>{chave}</chNFe>{prot}"
        "</retConsSitNFe>"
    )


def _ret_evento(chave: str, tp: str, cstat: str = "135", seq: str = "1") -> str:
    return (
        f'<retEnvEvento xmlns="{NFE}" versao="1.00"><idLote>1</idLote><tpAmb>2</tpAmb>'
        "<verAplic>AM</verAplic><cOrgao>13</cOrgao><cStat>128</cStat>"
        '<xMotivo>Lote de Evento Processado</xMotivo><retEvento versao="1.00"><infEvento>'
        "<tpAmb>2</tpAmb><verAplic>AM</verAplic><cOrgao>13</cOrgao>"
        f"<cStat>{cstat}</cStat><xMotivo>Evento registrado e vinculado a NF-e</xMotivo>"
        f"<chNFe>{chave}</chNFe><tpEvento>{tp}</tpEvento><nSeqEvento>{seq}</nSeqEvento>"
        "<dhRegEvento>2026-12-18T11:00:05-04:00</dhRegEvento>"
        "<nProt>113260000000099</nProt></infEvento></retEvento></retEnvEvento>"
    )


@pytest.fixture
def logs(caplog):
    """Captura o logger do emissor (o logger ``apps`` não propaga para o root)."""
    import logging

    from apps.fiscal.proprio import nfe_sefaz

    nfe_sefaz.logger.addHandler(caplog.handler)
    yield caplog
    nfe_sefaz.logger.removeHandler(caplog.handler)


@pytest.fixture
def nota55(config_nfe):
    payload = _payload_nfe(config_nfe, _pessoa(), [_item("Parachoque", "1", "150.00")])
    return payload, _dados("55", config_nfe)


def _emissor(config, sessao, modelo: str = "55") -> NfeSefazEmissor:
    return NfeSefazEmissor(config, modelo, session=sessao)


def _ler(caminho: str) -> bytes:
    with default_storage.open(caminho) as f:
        return f.read()


@pytest.mark.django_db
def test_autorizada_grava_procnfe_e_pdf(config_nfe, certificado_ativo, nota55, storage_memoria):
    payload, dados = nota55
    sessao = SessaoFalsa(NfeAutorizacao4=[_ret_envi(dados.chave)])
    with _emissor(config_nfe, sessao) as em:
        resp = em.emitir(payload, dados)

    assert resp.status_code == 200
    d = resp.data
    assert d["status"] == "autorizado"
    assert (d["chave_nfe"], d["numero"], d["serie"], d["protocolo"]) == (
        dados.chave,
        "1",
        "2",
        PROT,
    )
    assert d["mensagem_sefaz"] == "Autorizado o uso da NF-e"
    base = f"fiscal-proprio/nfe/homologacao/{dados.chave}"
    assert d["caminho_xml_nota_fiscal"] == f"{base}-procNFe.xml"
    proc = etree.fromstring(_ler(d["caminho_xml_nota_fiscal"]))
    assert proc.tag == f"{{{NFE}}}nfeProc"
    assert proc.findtext("n:protNFe/n:infProt/n:nProt", namespaces=NSS) == PROT
    assert _ler(d["caminho_danfe"]).startswith(b"%PDF")
    assert default_storage.exists(f"{base}-NFe.xml")  # NFe assinada guardada antes do envio

    url, corpo = sessao.chamadas[0]
    assert url == "https://homnfe.sefaz.am.gov.br/services2/services/NfeAutorizacao4"
    assert corpo.tag == f"{{{NFE}}}enviNFe"
    assert corpo.findtext("n:indSinc", namespaces=NSS) == "1"
    assert len(corpo.findtext("n:idLote", namespaces=NSS)) == 15
    assert corpo.find("n:NFe/ds:Signature", NSS) is not None


@pytest.mark.django_db
def test_validar_devolve_a_mesma_recusa_do_emitir_sem_gravar_nem_enviar(
    config_nfe, certificado_ativo, nota55, storage_memoria
):
    payload, dados = nota55
    sessao = SessaoFalsa()  # sem respostas: qualquer chamada à SEFAZ quebraria o teste
    sem_itens = {k: v for k, v in payload.items() if k != "items"}
    outro_modelo = _dados("65", config_nfe)
    with _emissor(config_nfe, sessao) as em:
        assert em.validar(payload, dados) is None
        for pl, dd in ((sem_itens, dados), (payload, outro_modelo)):
            recusa = em.validar(pl, dd)
            assert recusa is not None and recusa.status_code == 400
            assert recusa.data == em.emitir(pl, dd).data

    assert sessao.chamadas == []
    assert not default_storage.exists(f"fiscal-proprio/nfe/homologacao/{dados.chave}-NFe.xml")


@pytest.mark.django_db
def test_rejeicao_devolve_erro_mascarado(config_nfe, certificado_ativo, nota55, storage_memoria):
    payload, dados = nota55
    motivo = "Rejeicao: CNPJ do destinatario 12345678000199 invalido"
    sessao = SessaoFalsa(NfeAutorizacao4=[_ret_envi(dados.chave, "208", motivo)])
    with _emissor(config_nfe, sessao) as em:
        resp = em.emitir(payload, dados)

    assert resp.data["status"] == "erro_autorizacao"
    erro = resp.data["erros"][0]
    assert erro["codigo"] == "208"
    assert "12345678000199" not in erro["mensagem"] and "***" in erro["mensagem"]
    assert "12345678000199" not in str(resp.data)


@pytest.mark.django_db
def test_timeout_devolve_processando(config_nfe, certificado_ativo, nota55, storage_memoria):
    payload, dados = nota55
    sessao = SessaoFalsa(NfeAutorizacao4=[requests.Timeout()])
    with _emissor(config_nfe, sessao) as em:
        resp = em.emitir(payload, dados)
    assert resp.status_code == 202
    assert resp.data["status"] == "processando_autorizacao"
    assert resp.data["mensagem_sefaz"] == "Sem resposta da SEFAZ; consultando…"
    assert resp.data["chave_nfe"] == dados.chave
    assert default_storage.exists(f"fiscal-proprio/nfe/homologacao/{dados.chave}-NFe.xml")

    # nova tentativa: a nota foi autorizada durante o timeout → consulta e não reenvia
    sessao = SessaoFalsa(NfeConsulta4=[_ret_cons(dados.chave)])
    with _emissor(config_nfe, sessao) as em:
        resp = em.emitir(payload, dados)
    assert sessao.servicos() == ["NfeConsulta4"]
    assert resp.data["status"] == "autorizado"
    assert resp.data["chave_nfe"] == dados.chave
    assert etree.fromstring(_ler(resp.data["caminho_xml_nota_fiscal"])).tag == f"{{{NFE}}}nfeProc"

    # SEFAZ diz que não existe (217) → reenvia a mesma nota (mesma chave e número)
    sessao = SessaoFalsa(
        NfeConsulta4=[_ret_cons(dados.chave, "217", "Rejeicao: NF-e nao consta na base")],
        NfeAutorizacao4=[_ret_envi(dados.chave)],
    )
    with _emissor(config_nfe, sessao) as em:
        resp = em.emitir(payload, dados)
    assert sessao.servicos() == ["NfeConsulta4", "NfeAutorizacao4"]
    inf = sessao.chamadas[1][1].find("n:NFe/n:infNFe", NSS)
    assert inf.get("Id") == f"NFe{dados.chave}"
    assert inf.findtext("n:ide/n:nNF", namespaces=NSS) == "1"
    assert resp.data["status"] == "autorizado"


@pytest.mark.django_db
def test_duplicidade_consulta_pela_chave(config_nfe, certificado_ativo, nota55, storage_memoria):
    payload, dados = nota55
    sessao = SessaoFalsa(
        NfeAutorizacao4=[_ret_envi(dados.chave, "204", "Rejeicao: Duplicidade de NF-e")],
        NfeConsulta4=[_ret_cons(dados.chave)],
    )
    with _emissor(config_nfe, sessao) as em:
        resp = em.emitir(payload, dados)
    assert sessao.servicos() == ["NfeAutorizacao4", "NfeConsulta4"]
    assert sessao.chamadas[1][1].findtext("n:chNFe", namespaces=NSS) == dados.chave
    assert resp.data["status"] == "autorizado"
    assert resp.data["protocolo"] == PROT


@pytest.mark.django_db
def test_consulta_217_devolve_404(config_nfe, certificado_ativo, nota55, storage_memoria):
    _, dados = nota55
    sessao = SessaoFalsa(NfeConsulta4=[_ret_cons(dados.chave, "217", "NF-e nao consta")])
    with _emissor(config_nfe, sessao) as em:
        resp = em.consultar(dados.chave)
    assert resp.status_code == 404
    url, corpo = sessao.chamadas[0]
    assert url.endswith("/services2/services/NfeConsulta4")
    assert corpo.tag == f"{{{NFE}}}consSitNFe"


@pytest.mark.django_db
def test_cancelamento_135(config_nfe, certificado_ativo, nota55, storage_memoria):
    _, dados = nota55
    sessao = SessaoFalsa(RecepcaoEvento4=[_ret_evento(dados.chave, "110111")])
    autorizada_em = timezone.now() - timedelta(hours=1)
    with _emissor(config_nfe, sessao) as em:
        resp = em.cancelar(
            dados.chave, PROT, "Cliente desistiu da compra", autorizada_em=autorizada_em
        )

    assert resp.status_code == 200
    assert resp.data["status"] == "cancelado"
    proc = etree.fromstring(_ler(resp.data["caminho_xml_cancelamento"]))
    assert proc.tag == f"{{{NFE}}}procEventoNFe"
    assert (
        validar_xsd(etree.tostring(proc), ESQ / "nfe_canc_v1_00" / "procEventoCancNFe_v1.00.xsd")
        == []
    )
    url, corpo = sessao.chamadas[0]
    assert url == "https://homnfe.sefaz.am.gov.br/services2/services/RecepcaoEvento4"
    assert validar_xsd(etree.tostring(corpo), XSD_ENV_CANC) == []
    inf = corpo.find("n:evento/n:infEvento", NSS)
    assert inf.get("Id") == f"ID110111{dados.chave}01"
    assert inf.findtext("n:cOrgao", namespaces=NSS) == "13"
    assert inf.findtext("n:nSeqEvento", namespaces=NSS) == "1"
    assert inf.findtext("n:detEvento/n:descEvento", namespaces=NSS) == "Cancelamento"
    assert inf.findtext("n:detEvento/n:nProt", namespaces=NSS) == PROT
    assert inf.findtext("n:dhEvento", namespaces=NSS).endswith("-04:00")
    assert corpo.find("n:evento/ds:Signature", NSS) is not None


@pytest.mark.django_db
def test_cancelamento_fora_do_prazo_ou_nao_autorizada_sem_rede(
    config_nfe, certificado_ativo, nota55, storage_memoria
):
    _, dados = nota55
    sessao = SessaoFalsa()
    just = "Cliente desistiu da compra"
    with _emissor(config_nfe, sessao) as em:
        fora = em.cancelar(
            dados.chave, PROT, just, autorizada_em=timezone.now() - timedelta(hours=25)
        )
        sem_prot = em.cancelar(dados.chave, "", just, autorizada_em=timezone.now())
        sem_data = em.cancelar(dados.chave, PROT, just, autorizada_em=None)
        curta = em.cancelar(dados.chave, PROT, "curta", autorizada_em=timezone.now())
    for resp in (fora, sem_prot, sem_data, curta):
        assert resp.status_code == 400
        assert resp.data["status"] == "erro_cancelamento"
    assert "24" in fora.data["erros"][0]["mensagem"]
    assert sessao.chamadas == []


@pytest.mark.django_db
def test_cce_sequencia_e_texto(config_nfe, certificado_ativo, nota55, storage_memoria):
    from apps.fiscal.proprio.nfe_xml import assinar_nfe, montar_nfe

    payload, dados = nota55
    em_cert = NfeSefazEmissor(config_nfe, "55", session=SessaoFalsa())
    nfe = assinar_nfe(montar_nfe(payload, dados, config_nfe), em_cert._cert)
    guardar_xml(f"fiscal-proprio/nfe/homologacao/{dados.chave}-NFe.xml", nfe)

    texto = "Corrigir o endereco de entrega para a Rua B, 100"
    sessao = SessaoFalsa(RecepcaoEvento4=[_ret_evento(dados.chave, "110110", seq="2")])
    with _emissor(config_nfe, sessao) as em:
        curta = em.carta_correcao(dados.chave, "curto", 2)
        assert curta.status_code == 400 and sessao.chamadas == []
        resp = em.carta_correcao(dados.chave, texto, 2)
    with _emissor(config_nfe, SessaoFalsa(), "65") as em65:
        assert em65.carta_correcao(dados.chave, texto, 1).status_code == 400

    assert resp.status_code == 200
    assert resp.data["status"] == "autorizado"
    assert etree.fromstring(_ler(resp.data["caminho_xml_carta_correcao"])).tag == (
        f"{{{NFE}}}procEventoNFe"
    )
    assert _ler(resp.data["caminho_pdf_carta_correcao"]).startswith(b"%PDF")
    _, corpo = sessao.chamadas[0]
    assert validar_xsd(etree.tostring(corpo), XSD_ENV_CCE) == []
    inf = corpo.find("n:evento/n:infEvento", NSS)
    assert inf.get("Id") == f"ID110110{dados.chave}02"
    assert inf.findtext("n:nSeqEvento", namespaces=NSS) == "2"
    assert inf.findtext("n:detEvento/n:xCorrecao", namespaces=NSS) == texto
    assert inf.findtext("n:detEvento/n:xCondUso", namespaces=NSS) == X_COND_USO


@pytest.mark.django_db
def test_inutilizacao_id_e_assinatura(config_nfe, certificado_ativo, storage_memoria):
    ret = (
        f'<retInutNFe xmlns="{NFE}" versao="4.00"><infInut><tpAmb>2</tpAmb>'
        "<verAplic>AM</verAplic><cStat>102</cStat><xMotivo>Inutilizacao de numero homologado"
        "</xMotivo><cUF>13</cUF><ano>26</ano><CNPJ>12345678000195</CNPJ><mod>55</mod>"
        "<serie>2</serie><nNFIni>5</nNFIni><nNFFin>7</nNFFin>"
        "<dhRecbto>2026-12-18T12:00:00-04:00</dhRecbto><nProt>113260000000077</nProt>"
        "</infInut></retInutNFe>"
    )
    sessao = SessaoFalsa(NfeInutilizacao4=[ret])
    with _emissor(config_nfe, sessao) as em:
        resp = em.inutilizar("2", 5, 7, "Numeracao pulada por falha do sistema", 2026)

    assert resp.status_code == 200
    assert resp.data["status"] == "autorizado"
    assert resp.data["protocolo"] == "113260000000077"
    proc = etree.fromstring(_ler(resp.data["caminho_xml"]))
    assert proc.tag == f"{{{NFE}}}ProcInutNFe"
    assert validar_xsd(etree.tostring(proc), ESQ / "nfe_v4_00" / "procInutNFe_v4.00.xsd") == []
    url, corpo = sessao.chamadas[0]
    assert url.endswith("/services2/services/NfeInutilizacao4")
    assert validar_xsd(etree.tostring(corpo), XSD_INUT) == []
    id_ = corpo.find("n:infInut", NSS).get("Id")
    assert id_ == "ID" + "13" + "26" + "12345678000195" + "55" + "002" + "000000005" + "000000007"
    assert len(id_) - 2 == 41
    ref = corpo.find("ds:Signature/ds:SignedInfo/ds:Reference", NSS)
    assert ref.get("URI") == f"#{id_}"


@pytest.mark.django_db
def test_nfce_vai_para_url_da_nfce(config_nfe, certificado_ativo, storage_memoria):
    itens = [
        NfceItem(
            codigo_produto="CERA",
            descricao="Cera automotiva",
            ncm="34052000",
            unidade="UN",
            quantidade=Decimal("1"),
            valor_unitario=Decimal("39.90"),
        )
    ]
    tax = NfceBuilder.tax_config_from_fiscal_config(config_nfe)
    payload = NfceBuilder.build(itens, config_nfe, tax, "ref-nfce", forma_pagamento="01")
    dados = _dados("65", config_nfe)
    sessao = SessaoFalsa(NfeAutorizacao4=[_ret_envi(dados.chave)])
    with _emissor(config_nfe, sessao, "65") as em:
        resp = em.emitir(payload, dados)
    url, _ = sessao.chamadas[0]
    assert url == "https://homnfce.sefaz.am.gov.br/nfce-services/services/NfeAutorizacao4"
    assert resp.data["status"] == "autorizado"
    assert _ler(resp.data["caminho_danfe"]).startswith(b"%PDF")


# ── Fix round 1: consulta inconclusiva nunca libera o número ──────────────────


def _nfe_guardada(config, payload, dados) -> None:
    from apps.fiscal.proprio.nfe_xml import assinar_nfe, montar_nfe

    cert = NfeSefazEmissor(config, "55", session=SessaoFalsa())._cert
    nfe = assinar_nfe(montar_nfe(payload, dados, config), cert)
    guardar_xml(f"fiscal-proprio/nfe/homologacao/{dados.chave}-NFe.xml", nfe)


@pytest.mark.django_db
def test_consulta_autorizada_sem_xml_guardado_fica_processando(
    config_nfe, certificado_ativo, nota55, storage_memoria
):
    _, dados = nota55
    sessao = SessaoFalsa(NfeConsulta4=[_ret_cons(dados.chave)])
    with _emissor(config_nfe, sessao) as em:
        resp = em.consultar(dados.chave)
    assert resp.status_code == 202
    assert resp.data["status"] == "processando_autorizacao"
    assert PROT in resp.data["prot_nfe"]  # a autorização não se perde


@pytest.mark.django_db
@pytest.mark.parametrize("cstat", ["252", "226", "236", "478", "280", "108", "999", ""])
def test_consulta_inconclusiva_fica_processando(
    cstat, config_nfe, certificado_ativo, nota55, storage_memoria
):
    _, dados = nota55
    sessao = SessaoFalsa(NfeConsulta4=[_ret_cons(dados.chave, cstat, "Rejeicao: qualquer")])
    with _emissor(config_nfe, sessao) as em:
        resp = em.consultar(dados.chave)
    assert resp.status_code == 202
    assert resp.data["status"] == "processando_autorizacao"


@pytest.mark.django_db
def test_consulta_chave_invalida_fica_processando_sem_rede(
    config_nfe, certificado_ativo, storage_memoria
):
    sessao = SessaoFalsa()
    with _emissor(config_nfe, sessao) as em:
        resp = em.consultar("123")
    assert resp.status_code == 202 and sessao.chamadas == []


@pytest.mark.django_db
def test_reenvio_com_consulta_inconclusiva_nao_reenvia(
    config_nfe, certificado_ativo, nota55, storage_memoria
):
    payload, dados = nota55
    _nfe_guardada(config_nfe, payload, dados)
    sessao = SessaoFalsa(NfeConsulta4=[_ret_cons(dados.chave, "226", "Rejeicao: UF")])
    with _emissor(config_nfe, sessao) as em:
        resp = em.emitir(payload, dados)
    assert sessao.servicos() == ["NfeConsulta4"]
    assert resp.status_code == 202
    assert resp.data["status"] == "processando_autorizacao"


@pytest.mark.django_db
@pytest.mark.parametrize("consulta", ["226", "217"])
def test_duplicidade_com_consulta_inconclusiva_fica_processando(
    consulta, config_nfe, certificado_ativo, nota55, storage_memoria
):
    payload, dados = nota55
    sessao = SessaoFalsa(
        NfeAutorizacao4=[_ret_envi(dados.chave, "204", "Rejeicao: Duplicidade de NF-e")],
        NfeConsulta4=[_ret_cons(dados.chave, consulta, "Rejeicao")],
    )
    with _emissor(config_nfe, sessao) as em:
        resp = em.emitir(payload, dados)
    assert resp.status_code == 202
    assert resp.data["status"] == "processando_autorizacao"


@pytest.mark.django_db
def test_lote_104_sem_protnfe_fica_processando(
    config_nfe, certificado_ativo, nota55, storage_memoria
):
    payload, dados = nota55
    ret = _ret_envi(dados.chave).replace(_prot(dados.chave), "")
    sessao = SessaoFalsa(NfeAutorizacao4=[ret])
    with _emissor(config_nfe, sessao) as em:
        resp = em.emitir(payload, dados)
    assert resp.status_code == 202
    assert resp.data["status"] == "processando_autorizacao"


@pytest.mark.django_db
def test_consulta_100_com_evento_de_cancelamento(
    config_nfe, certificado_ativo, nota55, storage_memoria
):
    _, dados = nota55
    evento = (
        '<procEventoNFe versao="1.00"><evento versao="1.00"><infEvento>'
        '<tpEvento>110111</tpEvento></infEvento></evento><retEvento versao="1.00">'
        "<infEvento><cStat>135</cStat><tpEvento>110111</tpEvento></infEvento></retEvento>"
        "</procEventoNFe>"
    )
    ret = _ret_cons(dados.chave).replace("</retConsSitNFe>", evento + "</retConsSitNFe>")
    sessao = SessaoFalsa(NfeConsulta4=[ret])
    with _emissor(config_nfe, sessao) as em:
        resp = em.consultar(dados.chave)
    assert resp.status_code == 200
    assert resp.data["status"] == "cancelado"


@pytest.mark.django_db
def test_cce_duplicidade_573_nao_vale_como_registrada(
    config_nfe, certificado_ativo, nota55, storage_memoria
):
    _, dados = nota55
    sessao = SessaoFalsa(RecepcaoEvento4=[_ret_evento(dados.chave, "110110", "573", "1")])
    with _emissor(config_nfe, sessao) as em:
        resp = em.carta_correcao(dados.chave, "Corrigir o endereco de entrega para a Rua B", 1)
    assert resp.status_code == 422
    assert resp.data["sequencia_consumida"] == 1
    erro = resp.data["erros"][0]
    assert erro["codigo"] == "CCE_SEQUENCIA_DUPLICADA"
    assert "envie a carta de novo" in erro["mensagem"]


@pytest.mark.django_db
def test_539_chave_diferente(config_nfe, certificado_ativo, nota55, storage_memoria, logs):
    payload, dados = nota55
    motivo = f"Rejeicao: Duplicidade de NF-e com diferenca na Chave de Acesso [chNFe:{dados.chave}]"
    sessao = SessaoFalsa(NfeAutorizacao4=[_ret_envi(dados.chave, "539", motivo)])
    with _emissor(config_nfe, sessao) as em:
        resp = em.emitir(payload, dados)
    assert sessao.servicos() == ["NfeAutorizacao4"]
    assert resp.status_code == 200
    assert resp.data["status"] == "erro_autorizacao"
    erro = resp.data["erros"][0]
    assert erro["codigo"] == "CHAVE_DIFERENTE"
    assert "já está em uso por outra NF-e" in erro["mensagem"]
    assert "suporte" in erro["mensagem"] and "inutilize" not in erro["mensagem"]
    assert dados.chave in logs.text


def _digest_da_nfe(config, payload, dados) -> str:
    from apps.fiscal.proprio.nfe_xml import assinar_nfe, montar_nfe

    cert = NfeSefazEmissor(config, "55", session=SessaoFalsa())._cert
    nfe = etree.fromstring(assinar_nfe(montar_nfe(payload, dados, config), cert))
    return nfe.findtext(".//ds:DigestValue", namespaces=NSS)


def _com_digval(ret: str, dig: str) -> str:
    return ret.replace(f"<nProt>{PROT}</nProt>", f"<nProt>{PROT}</nProt><digVal>{dig}</digVal>")


@pytest.mark.django_db
def test_digval_de_outro_documento_nao_autoriza_o_xml_guardado(
    config_nfe, certificado_ativo, nota55, storage_memoria, logs
):
    payload, dados = nota55
    _nfe_guardada(config_nfe, payload, dados)
    ret = _com_digval(_ret_cons(dados.chave), "AAAAAAAAAAAAAAAAAAAAAAAAAAA=")
    with _emissor(config_nfe, SessaoFalsa(NfeConsulta4=[ret])) as em:
        resp = em.consultar(dados.chave)
    assert resp.status_code == 202
    assert resp.data["status"] == "processando_autorizacao"
    assert not default_storage.exists(f"fiscal-proprio/nfe/homologacao/{dados.chave}-procNFe.xml")
    assert "digVal" in logs.text


@pytest.mark.django_db
def test_digval_igual_ao_do_xml_guardado_autoriza(
    config_nfe, certificado_ativo, nota55, storage_memoria
):
    payload, dados = nota55
    _nfe_guardada(config_nfe, payload, dados)
    ret = _com_digval(_ret_cons(dados.chave), _digest_da_nfe(config_nfe, payload, dados))
    with _emissor(config_nfe, SessaoFalsa(NfeConsulta4=[ret])) as em:
        resp = em.consultar(dados.chave)
    assert resp.status_code == 200 and resp.data["status"] == "autorizado"


@pytest.mark.django_db
def test_erro_de_xsd_do_evento_sai_mascarado(
    config_nfe, certificado_ativo, nota55, storage_memoria, monkeypatch
):
    from apps.fiscal.proprio import nfe_sefaz

    _, dados = nota55
    monkeypatch.setattr(nfe_sefaz, "validar_xsd", lambda *a, **k: ["valor 12345678000199 ruim"])
    with _emissor(config_nfe, SessaoFalsa()) as em:
        resp = em.cancelar(
            dados.chave, PROT, "Cliente desistiu da compra",
            autorizada_em=timezone.now() - timedelta(hours=1),
        )
    assert resp.status_code == 400
    assert "12345678000199" not in str(resp.data) and "***" in str(resp.data)
