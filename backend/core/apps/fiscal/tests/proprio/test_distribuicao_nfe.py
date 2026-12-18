"""Distribuição DF-e da NF-e por CNPJ (sessão falsa, sem rede)."""
import base64
import gzip
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import requests
from django.core.files.storage import default_storage
from django.db import OperationalError
from django.db.models import QuerySet
from lxml import etree

from apps.fiscal.models import EstadoDistribuicao, EventoNotaRecebida, NotaRecebida
from apps.fiscal.proprio import distribuicao_nfe
from apps.fiscal.proprio.distribuicao_nfe import (
    ESPERA_SEM_DOCUMENTOS,
    URL_DIST,
    sincronizar_nfe,
)

AMOSTRAS = Path(__file__).parent / "amostras" / "recebidas"
NS = "http://www.portalfiscal.inf.br/nfe"
WSDL = "http://www.portalfiscal.inf.br/nfe/wsdl/NFeDistribuicaoDFe"
CHAVE = "13261211111111000111550010000001231000001230"
OUTRA_CHAVE = "13261211111111000111550010000009991000009990"
AGORA = datetime(2026, 12, 18, 10, 0, tzinfo=ZoneInfo("America/Manaus"))


def _doc(nsu: int, schema: str, nome: str, chave: str = CHAVE) -> str:
    xml = (AMOSTRAS / nome).read_bytes().replace(CHAVE.encode(), chave.encode())
    b64 = base64.b64encode(gzip.compress(xml)).decode()
    return f'<docZip NSU="{nsu:015d}" schema="{schema}">{b64}</docZip>'


def _ret(
    cstat: str, ult: int, maximo: int, docs: tuple[str, ...] = (), motivo: str = "ok"
) -> bytes:
    lote = f"<loteDistDFeInt>{''.join(docs)}</loteDistDFeInt>" if docs else ""
    ret = (
        f'<retDistDFeInt xmlns="{NS}" versao="1.01"><tpAmb>2</tpAmb><verAplic>1.0</verAplic>'
        f"<cStat>{cstat}</cStat><xMotivo>{motivo}</xMotivo>"
        f"<dhResp>2026-12-18T10:00:00-04:00</dhResp>"
        f"<ultNSU>{ult:015d}</ultNSU><maxNSU>{maximo:015d}</maxNSU>{lote}</retDistDFeInt>"
    )
    return (
        '<soap:Envelope xmlns:soap="http://www.w3.org/2003/05/soap-envelope"><soap:Body>'
        f'<nfeDistDFeInteresseResponse xmlns="{WSDL}"><nfeDistDFeInteresseResult>{ret}'
        "</nfeDistDFeInteresseResult></nfeDistDFeInteresseResponse></soap:Body></soap:Envelope>"
    ).encode()


class _LockNotAvailable(Exception):
    sqlstate = "55P03"


class _Resp:
    def __init__(self, content: bytes) -> None:
        self.status_code, self.content = 200, content


class SessaoFalsa:
    """Devolve as respostas na ordem; ``erro`` é levantado em vez de responder."""

    def __init__(self, *respostas: bytes | Exception, erro: Exception | None = None) -> None:
        self.respostas, self.erro, self.chamadas = list(respostas), erro, []

    def post(self, url, data=None, headers=None, timeout=None):
        self.chamadas.append((url, data))
        if self.erro:
            raise self.erro
        resposta = self.respostas.pop(0)
        if isinstance(resposta, Exception):
            raise resposta
        return _Resp(resposta)

    def ult_nsu_enviado(self, i: int) -> str:
        return etree.fromstring(self.chamadas[i][1]).xpath("//*[local-name()='ultNSU']")[0].text


@pytest.fixture(autouse=True)
def ambiente(settings, monkeypatch):
    settings.STORAGES = {
        **settings.STORAGES,
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    }
    monkeypatch.setattr(distribuicao_nfe.timezone, "now", lambda: AGORA)


def _estado(fiscal_config) -> EstadoDistribuicao:
    return EstadoDistribuicao.objects.get(
        cnpj=fiscal_config.cnpj, ambiente="homologacao", servico="nfe"
    )


def test_138_grava_notas_e_nsu(fiscal_config):
    s = SessaoFalsa(_ret("138", 3, 3, (
        _doc(1, "resNFe_v1.01.xsd", "resNFe.xml", OUTRA_CHAVE),
        _doc(2, "procNFe_v4.00.xsd", "procNFe_st.xml"),
        _doc(3, "procEventoNFe_v1.00.xsd", "procEventoNFe_cancelamento.xml"),
    ), motivo="Documento(s) localizado(s)"))
    r = sincronizar_nfe(fiscal_config, session=s)
    assert not r.pulado and r.cstat == "138" and r.novos == 3 and r.servico == "nfe"
    assert NotaRecebida.objects.count() == 2 and EventoNotaRecebida.objects.count() == 1
    assert NotaRecebida.objects.get(chave=CHAVE).situacao == "cancelada"
    e = _estado(fiscal_config)
    assert e.ult_nsu == e.max_nsu == "000000000000003"
    assert e.proxima_consulta_em == AGORA + ESPERA_SEM_DOCUMENTOS == r.proxima_consulta_em
    assert e.ultimo_cstat == "138" and e.ultima_consulta_em == AGORA
    url, corpo = s.chamadas[0]
    assert url == URL_DIST["homologacao"]
    pedido = etree.fromstring(corpo).xpath("//*[local-name()='distDFeInt']")[0]
    assert [etree.QName(c).localname for c in pedido] == [
        "tpAmb", "cUFAutor", "CNPJ", "distNSU"
    ]
    assert [c.text for c in pedido[:3]] == ["2", "13", fiscal_config.cnpj]
    assert s.ult_nsu_enviado(0) == "000000000000000"


def test_paginas_ate_alcancar_max(fiscal_config):
    s = SessaoFalsa(
        _ret("138", 5, 9, (_doc(5, "resNFe_v1.01.xsd", "resNFe.xml"),)),
        _ret("138", 9, 9, (_doc(9, "resNFe_v1.01.xsd", "resNFe.xml", OUTRA_CHAVE),)),
    )
    sincronizar_nfe(fiscal_config, session=s)
    assert len(s.chamadas) == 2
    assert s.ult_nsu_enviado(1) == "000000000000005"
    assert _estado(fiscal_config).ult_nsu == "000000000000009"


def test_137_e_656_esperam_e_656_nao_zera_nsu(fiscal_config):
    EstadoDistribuicao.objects.create(
        cnpj=fiscal_config.cnpj, ambiente="homologacao", servico="nfe", ult_nsu="000000000000042"
    )
    s = SessaoFalsa(_ret("656", 0, 0, motivo="Consumo Indevido"))
    r = sincronizar_nfe(fiscal_config, session=s)
    e = _estado(fiscal_config)
    assert e.ult_nsu == "000000000000042" and e.ultimo_cstat == "656"
    assert e.proxima_consulta_em >= AGORA + timedelta(minutes=65)
    assert r.cstat == "656" and r.mensagem == "Consumo Indevido" and not r.pulado

    e.proxima_consulta_em = None
    e.save()
    sincronizar_nfe(fiscal_config, session=SessaoFalsa(_ret("137", 42, 42)))
    e = _estado(fiscal_config)
    assert e.ult_nsu == "000000000000042" and e.ultimo_cstat == "137"
    assert e.proxima_consulta_em == AGORA + ESPERA_SEM_DOCUMENTOS


def test_outro_cstat_tambem_espera(fiscal_config):
    sincronizar_nfe(fiscal_config, session=SessaoFalsa(_ret("589", 0, 0, motivo="NSU maior")))
    e = _estado(fiscal_config)
    assert e.ultimo_cstat == "589" and e.ultima_mensagem == "NSU maior"
    assert e.proxima_consulta_em == AGORA + ESPERA_SEM_DOCUMENTOS
    assert e.ult_nsu == "000000000000000"


def test_espera_nao_chama_receita(fiscal_config):
    EstadoDistribuicao.objects.create(
        cnpj=fiscal_config.cnpj, ambiente="homologacao", servico="nfe",
        proxima_consulta_em=AGORA + timedelta(minutes=30),
    )
    s = SessaoFalsa()
    r = sincronizar_nfe(fiscal_config, session=s)
    assert r.pulado and s.chamadas == []
    assert r.mensagem == "Aguardando a Receita até 10:30."


def test_lock_em_andamento(fiscal_config, monkeypatch):
    original = QuerySet.select_for_update

    def ocupado(self, *a, **kw):
        if kw.get("nowait"):
            raise OperationalError("could not obtain lock on row") from _LockNotAvailable()
        return original(self, *a, **kw)

    monkeypatch.setattr(QuerySet, "select_for_update", ocupado)
    s = SessaoFalsa()
    r = sincronizar_nfe(fiscal_config, session=s)
    assert r.pulado and r.mensagem == "Sincronização em andamento." and s.chamadas == []


def test_outro_operational_error_propaga_e_espera(fiscal_config, monkeypatch):
    original = QuerySet.select_for_update

    def quebrado(self, *a, **kw):
        if kw.get("nowait"):
            raise OperationalError("server closed the connection")
        return original(self, *a, **kw)

    monkeypatch.setattr(QuerySet, "select_for_update", quebrado)
    with pytest.raises(OperationalError):
        sincronizar_nfe(fiscal_config, session=SessaoFalsa())
    assert _estado(fiscal_config).proxima_consulta_em == AGORA + ESPERA_SEM_DOCUMENTOS


def test_falha_transporte_nao_mexe_estado(fiscal_config):
    EstadoDistribuicao.objects.create(
        cnpj=fiscal_config.cnpj, ambiente="homologacao", servico="nfe", ult_nsu="000000000000007"
    )
    r = sincronizar_nfe(fiscal_config, session=SessaoFalsa(erro=requests.Timeout()))
    assert not r.pulado and "tente de novo" in r.mensagem
    e = _estado(fiscal_config)
    assert e.ult_nsu == "000000000000007" and e.proxima_consulta_em is None


def test_doc_ilegivel_nao_aborta_pagina(fiscal_config):
    s = SessaoFalsa(_ret("138", 2, 2, (
        '<docZip NSU="000000000000001" schema="resNFe_v1.01.xsd">naoebase64!</docZip>',
        _doc(2, "resNFe_v1.01.xsd", "resNFe.xml"),
    )))
    r = sincronizar_nfe(fiscal_config, session=s)
    assert r.novos == 1 and NotaRecebida.objects.count() == 1
    assert _estado(fiscal_config).ult_nsu == "000000000000002"


def test_doc_que_falha_ao_gravar_nao_trava_o_cnpj(fiscal_config, monkeypatch):
    original = distribuicao_nfe.registrar_documento_nfe

    def registrar(cnpj, amb, nsu, tipo, xml):
        if nsu == "000000000000002":
            raise OSError("S3 fora do ar")
        return original(cnpj, amb, nsu, tipo, xml)

    monkeypatch.setattr(distribuicao_nfe, "registrar_documento_nfe", registrar)
    s = SessaoFalsa(_ret("138", 3, 3, (
        _doc(1, "resNFe_v1.01.xsd", "resNFe.xml", OUTRA_CHAVE),
        _doc(2, "procNFe_v4.00.xsd", "procNFe_st.xml"),
        _doc(3, "resEvento_v1.01.xsd", "resEvento_cancelamento.xml"),
    )))
    r = sincronizar_nfe(fiscal_config, session=s)
    assert r.novos == 2
    assert NotaRecebida.objects.get().chave == OUTRA_CHAVE
    assert EventoNotaRecebida.objects.count() == 1
    e = _estado(fiscal_config)
    assert e.ult_nsu == "000000000000003"
    assert e.proxima_consulta_em == AGORA + ESPERA_SEM_DOCUMENTOS
    falha = f"fiscal-proprio/recebidas/falhas/homologacao/{fiscal_config.cnpj}-000000000000002.xml"
    assert default_storage.open(falha).read() == (AMOSTRAS / "procNFe_st.xml").read_bytes()


def test_erro_inesperado_grava_espera_e_relanca(fiscal_config):
    s = SessaoFalsa(
        _ret("138", 5, 9, (_doc(5, "resNFe_v1.01.xsd", "resNFe.xml"),)),
        ValueError("inesperado"),
    )
    with pytest.raises(ValueError):
        sincronizar_nfe(fiscal_config, session=s)
    e = _estado(fiscal_config)
    assert e.ult_nsu == "000000000000000" and not NotaRecebida.objects.exists()
    assert e.proxima_consulta_em == AGORA + ESPERA_SEM_DOCUMENTOS


def test_138_sem_ult_nsu_mantem_o_guardado(fiscal_config):
    EstadoDistribuicao.objects.create(
        cnpj=fiscal_config.cnpj, ambiente="homologacao", servico="nfe", ult_nsu="000000000000042",
        max_nsu="000000000000042",
    )
    resposta = _ret("138", 0, 42).replace(b"<ultNSU>000000000000000</ultNSU>", b"")
    sincronizar_nfe(fiscal_config, session=SessaoFalsa(resposta))
    assert _estado(fiscal_config).ult_nsu == "000000000000042"


def test_138_sem_avancar_o_nsu_para_e_espera(fiscal_config):
    s = SessaoFalsa(_ret("138", 0, 5, (_doc(1, "resNFe_v1.01.xsd", "resNFe.xml"),)))
    r = sincronizar_nfe(fiscal_config, session=s)  # 2a chamada estouraria a lista vazia
    assert len(s.chamadas) == 1
    assert r.proxima_consulta_em == AGORA + ESPERA_SEM_DOCUMENTOS
