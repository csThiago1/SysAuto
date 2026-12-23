"""Distribuição das NFS-e de tomador pelo ADN (sessão falsa, sem rede)."""
import base64
import gzip
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import requests

from apps.fiscal.models import (
    EstadoDistribuicao,
    EventoNotaRecebida,
    FiscalDocument,
    NotaRecebida,
)
from apps.fiscal.proprio import distribuicao_nfe, distribuicao_nfse
from apps.fiscal.proprio.distribuicao_nfe import ESPERA_SEM_DOCUMENTOS
from apps.fiscal.proprio.distribuicao_nfse import URL_ADN_CONTRIBUINTES, sincronizar_nfse

AMOSTRAS = Path(__file__).parent / "amostras" / "recebidas"
CHAVE = "1302603221111111100011100000000000012612000020OQC2"
OUTRA = "1302603221111111100011100000000000012612000021OQC3"
AGORA = datetime(2026, 12, 18, 10, 0, tzinfo=ZoneInfo("America/Manaus"))


def _b64(nome: str, chave: str = CHAVE) -> str:
    xml = (AMOSTRAS / nome).read_bytes().replace(CHAVE.encode(), chave.encode())
    return base64.b64encode(gzip.compress(xml)).decode()


def _item(nsu: int, tipo: str = "NFSE", nome: str = "nfse_tomador.xml", chave: str = CHAVE):
    return {
        "NSU": nsu, "ChaveAcesso": chave, "TipoDocumento": tipo,
        "ArquivoXml": _b64(nome, chave), "DataHoraGeracao": "2026-12-18T10:00:00",
    }


class _Resp:
    def __init__(self, status: int, corpo: dict | None) -> None:
        self.status_code, self._corpo = status, corpo

    def json(self) -> dict:
        if self._corpo is None:
            raise ValueError("sem json")
        return self._corpo


def _lote(*itens: dict) -> _Resp:
    return _Resp(200, {
        "StatusProcessamento": "DOCUMENTOS_LOCALIZADOS", "LoteDFe": list(itens),
        "Alertas": [], "Erros": [],
    })


def _vazio() -> _Resp:
    return _Resp(404, {
        "StatusProcessamento": "NENHUM_DOCUMENTO_LOCALIZADO",
        "Erros": [{"Codigo": "E2220", "Descricao": "Nenhum documento localizado"}],
    })


class SessaoFalsa:
    def __init__(self, *respostas: _Resp | Exception) -> None:
        self.respostas, self.chamadas = list(respostas), []

    def get(self, url, params=None, timeout=None):
        self.chamadas.append((url, params))
        r = self.respostas.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


@pytest.fixture(autouse=True)
def ambiente(settings, monkeypatch):
    settings.STORAGES = {
        **settings.STORAGES,
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    }
    monkeypatch.setattr(distribuicao_nfe.timezone, "now", lambda: AGORA)


def _estado(fiscal_config) -> EstadoDistribuicao:
    return EstadoDistribuicao.objects.get(
        cnpj=fiscal_config.cnpj, ambiente="homologacao", servico="nfse"
    )


def test_nfse_recebida_e_emitida_vao_cada_uma_para_o_seu_lugar(fiscal_config):
    s = SessaoFalsa(
        _lote(
            _item(1),
            _item(2, nome="nfse_prestador.xml", chave="1302603221234567800019500000000000012612000020OQC2"),
        ),
        _vazio(),
    )
    r = sincronizar_nfse(fiscal_config, session=s)
    assert r.servico == "nfse" and r.novos == 2 and not r.pulado
    assert FiscalDocument.objects.get().importada
    n = NotaRecebida.objects.get()
    assert n.tipo == "nfse" and n.chave == CHAVE and n.empresa_cnpj == fiscal_config.cnpj
    assert n.xml_completo and n.caminho_xml.endswith(f"{CHAVE}-nfse.xml")
    assert n.emitente_cnpj == "11111111000111" and n.valor_total > 0
    assert _estado(fiscal_config).ult_nsu == "000000000000002"
    url, params = s.chamadas[0]
    assert url == f"{URL_ADN_CONTRIBUINTES['homologacao']}/DFe/0"
    assert params == {"cnpjConsulta": fiscal_config.cnpj, "lote": "true"}
    assert s.chamadas[1][0].endswith("/DFe/2")


def test_cancelamento_marca_nota(fiscal_config):
    s = SessaoFalsa(
        _lote(_item(1), _item(2, "EVENTO", "evento_nfse_cancelamento.xml")), _vazio()
    )
    sincronizar_nfse(fiscal_config, session=s)
    assert NotaRecebida.objects.get().situacao == "cancelada"
    ev = EventoNotaRecebida.objects.get()
    assert ev.tp_evento == "101101" and ev.nota_id and ev.caminho_xml


def test_evento_de_nota_fora_do_manifesto_e_ignorado(fiscal_config):
    s = SessaoFalsa(_lote(_item(1, "EVENTO", "evento_nfse_cancelamento.xml")), _vazio())
    r = sincronizar_nfse(fiscal_config, session=s)
    assert r.novos == 0 and not EventoNotaRecebida.objects.exists()


def test_nsu_avanca_e_ignora_repetidos(fiscal_config):
    chaves = [f"13026032211111111000111000000000000126120000{i}0OQC2" for i in (1, 2, 3, 4)]
    s = SessaoFalsa(
        _lote(*(_item(i, chave=chaves[i - 1]) for i in (1, 2, 3))),
        _lote(_item(3, chave=chaves[2]), _item(4, chave=chaves[3])),
        _vazio(),
    )
    r = sincronizar_nfse(fiscal_config, session=s)
    assert NotaRecebida.objects.count() == 4 and r.novos == 4
    assert _estado(fiscal_config).ult_nsu == "000000000000004"
    assert s.chamadas[2][0].endswith("/DFe/4")


def test_nenhum_documento_espera(fiscal_config):
    EstadoDistribuicao.objects.create(
        cnpj=fiscal_config.cnpj, ambiente="homologacao", servico="nfse", ult_nsu="000000000000007"
    )
    r = sincronizar_nfse(fiscal_config, session=SessaoFalsa(_vazio()))
    e = _estado(fiscal_config)
    assert e.ult_nsu == "000000000000007"
    assert e.proxima_consulta_em == AGORA + ESPERA_SEM_DOCUMENTOS == r.proxima_consulta_em
    assert e.ultimo_cstat == "E2220" and "E2220" not in r.mensagem and "Nenhum documento localizado" not in r.mensagem
    # dentro da espera não chama o ADN
    s = SessaoFalsa()
    assert sincronizar_nfse(fiscal_config, session=s).pulado and not s.chamadas


def test_timeout_nao_mexe_estado(fiscal_config):
    EstadoDistribuicao.objects.create(
        cnpj=fiscal_config.cnpj, ambiente="homologacao", servico="nfse", ult_nsu="000000000000007"
    )
    r = sincronizar_nfse(fiscal_config, session=SessaoFalsa(requests.ConnectTimeout()))
    e = _estado(fiscal_config)
    assert e.ult_nsu == "000000000000007" and e.proxima_consulta_em is None
    assert "tente de novo" in r.mensagem and not r.pulado


def test_erro_do_adn_mascara_e_nao_mexe_nsu(fiscal_config):
    resp = _Resp(200, {"Erros": [{"Codigo": "E1", "Descricao": "CNPJ 12345678000195 inválido"}]})
    r = sincronizar_nfse(fiscal_config, session=SessaoFalsa(resp))
    assert "12345678000195" not in r.mensagem and "***" in r.mensagem
    e = _estado(fiscal_config)
    assert e.ult_nsu == "000000000000000" and e.proxima_consulta_em == AGORA + ESPERA_SEM_DOCUMENTOS


@pytest.mark.parametrize("resposta", [lambda: _Resp(404, {}), lambda: _Resp(200, {})])
def test_resposta_sem_sinal_nao_e_nenhum_documento(fiscal_config, resposta):
    r = sincronizar_nfse(fiscal_config, session=SessaoFalsa(resposta()))
    e = _estado(fiscal_config)
    assert e.proxima_consulta_em is None and r.novos == 0
    assert "tente de novo" in r.mensagem and "Nenhum documento" not in r.mensagem


def test_doc_que_falha_ao_gravar_nao_trava(fiscal_config, monkeypatch):
    def quebra(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(distribuicao_nfse, "registrar_documento_nfse", quebra)
    sincronizar_nfse(fiscal_config, session=SessaoFalsa(_lote(_item(1)), _vazio()))
    assert _estado(fiscal_config).ult_nsu == "000000000000001"
    from django.core.files.storage import default_storage

    assert default_storage.exists(
        f"fiscal-proprio/recebidas/falhas/homologacao/{fiscal_config.cnpj}-000000000000001.xml"
    )
