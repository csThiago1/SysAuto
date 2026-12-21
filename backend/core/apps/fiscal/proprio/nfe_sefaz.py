"""Emissor próprio de NF-e (55) e NFC-e (65) direto na SEFAZ-AM.

Emite (``NfeAutorizacao4``, ``indSinc=1``), consulta (``NfeConsulta4``), cancela (evento
110111), corrige (CC-e, evento 110110) e inutiliza faixas (``NfeInutilizacao4``). Devolve
``RespostaEmissor`` com ``data`` nas chaves que o ``FiscalService`` lê.

Códigos HTTP da resposta (a SEFAZ sempre responde 200 no SOAP; o código é nosso):
  * 200: a SEFAZ decidiu (``autorizado``, ``denegado``, ``erro_autorizacao``, ``cancelado``).
  * 202: ``processando_autorizacao`` (sem resposta, lote assíncrono ou SEFAZ indisponível):
    consultar depois pela mesma chave.
  * 400: recusado aqui, nada foi enviado (XSD, texto, prazo, nota não autorizada).
  * 404: consulta com cStat 217 (a nota não existe na SEFAZ).
  * 422: a SEFAZ recusou um evento ou a inutilização.
  * 503: falha de transporte num evento/inutilização ou ao guardar a NF-e antes do envio.

Nada de certificado, senha ou CPF/CNPJ de pessoas vai para log ou resposta.
"""

import copy
import logging
import time
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import requests
from lxml import etree

from django.core.files.storage import default_storage
from django.utils import timezone

from apps.fiscal.models import FiscalConfigModel
from apps.fiscal.proprio.assinatura import NS_NFE, assinar
from apps.fiscal.proprio.certificado import (
    CertificadoCarregado,
    CertificadoInvalido,
    certificado_do_emissor,
)
from apps.fiscal.proprio.dacce import gerar_dacce_pdf
from apps.fiscal.proprio.danfce import gerar_danfce_pdf
from apps.fiscal.proprio.danfe import gerar_danfe_pdf
from apps.fiscal.proprio.manifesto import guardar_xml
from apps.fiscal.proprio.mtls import SessaoMtls
from apps.fiscal.proprio.nfe_xml import (
    C_UF_AM,
    DadosEmissao,
    NfeXmlInvalido,
    _txt,
    assinar_nfe,
    lote_envi,
    montar_nfe,
    montar_nfe_proc,
)
from apps.fiscal.proprio.nfse_nacional import RespostaEmissor, _digitos, _erro, _mascarar, _resp
from apps.fiscal.proprio.sefaz_am import (
    XSD_CONS_SIT,
    XSD_ENV_CANC,
    XSD_ENV_CCE,
    XSD_INUT,
    chamar_sefaz_am,
)
from apps.fiscal.proprio.sefaz_soap import FalhaTransporte, validar_xsd

logger = logging.getLogger(__name__)

TP_AMB = {"producao": "1", "homologacao": "2"}
AUTORIZADA = frozenset({"100", "150"})
DENEGADA = frozenset({"110", "301", "302", "303"})
CANCELADA = frozenset({"101", "151", "135", "155"})
PRAZO_CANCELAMENTO = timedelta(hours=24)
MSG_SEM_RESPOSTA = "Sem resposta da SEFAZ; consultando…"
# Texto fixo do xCondUso (Ajuste SINIEF / e110110_v1.00.xsd), na forma sem acentos aceita pelo XSD.
X_COND_USO = (
    "A Carta de Correcao e disciplinada pelo paragrafo 1o-A do art. 7o do Convenio S/N, "
    "de 15 de dezembro de 1970 e pode ser utilizada para regularizacao de erro ocorrido na "
    "emissao de documento fiscal, desde que o erro nao esteja relacionado com: I - as "
    "variaveis que determinam o valor do imposto tais como: base de calculo, aliquota, "
    "diferenca de preco, quantidade, valor da operacao ou da prestacao; II - a correcao de "
    "dados cadastrais que implique mudanca do remetente ou do destinatario; III - a data de "
    "emissao ou de saida."
)
_NS = {"n": NS_NFE}
_NS_DS = {"ds": "http://www.w3.org/2000/09/xmldsig#"}
_MANAUS = ZoneInfo("America/Manaus")


def _t(el: etree._Element | None, caminho: str) -> str:
    return (el.findtext(caminho, namespaces=_NS) or "").strip() if el is not None else ""


def _el(pai: etree._Element, nome: str, texto: str | None = None, **attrs: str):
    el = etree.SubElement(pai, f"{{{NS_NFE}}}{nome}", **attrs)
    if texto is not None:
        el.text = texto
    return el


def _sem_declaracao(xml: bytes) -> bytes:
    return xml.split(b"?>", 1)[1] if xml.startswith(b"<?xml") else xml


def _limpo(el: etree._Element) -> bytes:
    """Serializa um ``ret…`` da SEFAZ sem os namespaces herdados do envelope SOAP."""
    copia = copy.deepcopy(el)
    etree.cleanup_namespaces(copia, top_nsmap={None: NS_NFE})
    return etree.tostring(copia, encoding="UTF-8")


def _id_lote() -> str:
    return str(time.time_ns() % 10**15).zfill(15)


def _agora() -> str:
    return timezone.now().astimezone(_MANAUS).isoformat(timespec="seconds")


def _texto_livre(valor: str, minimo: int, maximo: int) -> str | None:
    """Texto limpo (sem controle, espaços simples) ou ``None`` fora de ``minimo..maximo``."""
    texto = _txt(valor, maximo + 1)
    return texto if minimo <= len(texto) <= maximo else None


class NfeSefazEmissor:
    """Cliente da SEFAZ-AM para NF-e (55) ou NFC-e (65) de um emissor.

    Uso:
        with NfeSefazEmissor(config, "55") as emissor:
            resp = emissor.emitir(payload, dados)

    A NFe assinada é guardada em ``fiscal-proprio/nfe/{ambiente}/{chave}-NFe.xml`` antes do
    envio. Se esse arquivo já existe (houve envio antes, com timeout ou rejeição), ``emitir``
    consulta a chave primeiro e só reenvia se a SEFAZ disser que a nota não existe (217);
    o número e a chave vêm sempre de ``DadosEmissao`` (nunca são gerados aqui).

    Args:
        config: ``FiscalConfigModel`` do emissor (CNPJ, ambiente, endereço, IE).
        modelo: ``"55"`` (NF-e) ou ``"65"`` (NFC-e); define as URLs.
        session: Sessão pronta (testes). Sem ela, abre mTLS com o A1 do emissor.

    Raises:
        CertificadoInvalido: sem A1 ativo, vencido ou de outro CNPJ.
        ValueError: modelo diferente de 55/65.
    """

    def __init__(
        self,
        config: FiscalConfigModel,
        modelo: str,
        session: requests.Session | None = None,
    ) -> None:
        if modelo not in ("55", "65"):
            raise ValueError("Modelo deve ser 55 (NF-e) ou 65 (NFC-e).")
        self.config = config
        self.modelo = modelo
        self.ambiente = config.environment
        self._tp_amb = TP_AMB[self.ambiente]
        self._cert: CertificadoCarregado = certificado_do_emissor(config)
        if self._cert.cnpj != _digitos(config.cnpj):
            raise CertificadoInvalido(
                f"O certificado ativo é do CNPJ {self._cert.cnpj}, "
                f"não do emissor {config.cnpj}."
            )
        self._mtls: SessaoMtls | None = None
        if session is None:
            self._mtls = SessaoMtls(self._cert)
            session = self._mtls.session
        self._session = session

    def close(self) -> None:
        """Fecha a sessão e apaga os PEM temporários (idempotente)."""
        sessao, self._session = getattr(self, "_session", None), None
        mtls, self._mtls = getattr(self, "_mtls", None), None
        if mtls is not None:
            mtls.close()
        elif sessao is not None:
            sessao.close()

    def __enter__(self) -> "NfeSefazEmissor":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ── infraestrutura ──────────────────────────────────────────────────────────

    def _chamar(self, servico: str, xml: bytes) -> etree._Element:
        return chamar_sefaz_am(self._session, self.modelo, self.ambiente, servico, xml)

    def _base(self, chave: str) -> str:
        return f"fiscal-proprio/nfe/{self.ambiente}/{chave}"

    @staticmethod
    def _guardar(caminho: str, conteudo: bytes) -> str:
        """Guarda um arquivo de nota/evento já registrado na SEFAZ; ``""`` se falhar."""
        try:
            return guardar_xml(caminho, conteudo)
        except Exception as exc:  # noqa: BLE001 - o registro na SEFAZ já vale; nunca desfazer
            logger.error("Falha ao guardar %s: %s", caminho.rsplit("-", 1)[-1], type(exc).__name__)
            return ""

    @staticmethod
    def _ler(caminho: str) -> bytes | None:
        try:
            with default_storage.open(caminho) as f:
                return f.read()
        except Exception:  # noqa: BLE001 - ausente ou ilegível: o chamador decide
            return None

    @staticmethod
    def _processando(chave: str, t0: float, mensagem: str = MSG_SEM_RESPOSTA) -> RespostaEmissor:
        data = {
            "status": "processando_autorizacao",
            "chave_nfe": chave,
            "mensagem_sefaz": mensagem,
        }
        return _resp(202, data, t0)

    @staticmethod
    def _rejeitada(cstat: str, motivo: str, t0: float) -> RespostaEmissor:
        motivo = motivo or "A SEFAZ recusou a nota."
        data = {"status": "erro_autorizacao", "mensagem_sefaz": _mascarar(motivo)}
        data.update(_erro(cstat or "SEM_CSTAT", motivo))
        return _resp(200, data, t0)

    @staticmethod
    def _recusa(status: str, mensagem: str, t0: float, codigo: str = "DADOS") -> RespostaEmissor:
        return _resp(400, {"status": status, **_erro(codigo, mensagem)}, t0)

    # ── NF-e com protocolo ──────────────────────────────────────────────────────

    def _com_protocolo(
        self, chave: str, nfe: bytes, prot: etree._Element, t0: float
    ) -> RespostaEmissor:
        """Nota autorizada ou denegada: guarda o ``nfeProc`` (e o PDF se autorizada)."""
        cstat = _t(prot, "n:infProt/n:cStat")
        motivo = _t(prot, "n:infProt/n:xMotivo")
        autorizada = cstat in AUTORIZADA
        ide = etree.fromstring(nfe).find("n:infNFe/n:ide", _NS)
        data: dict[str, Any] = {
            "status": "autorizado" if autorizada else "denegado",
            "chave_nfe": chave,
            "numero": _t(ide, "n:nNF"),
            "serie": _t(ide, "n:serie"),
            "protocolo": _t(prot, "n:infProt/n:nProt"),
            "caminho_xml_nota_fiscal": "",
            "caminho_danfe": "",
            "mensagem_sefaz": _mascarar(motivo),
        }
        if not autorizada:
            data.update(_erro(cstat, motivo))
        logger.info("NF-e %s nº %s: cStat %s", self.modelo, data["numero"], cstat)
        dig_nfe = _t(prot, "n:infProt/n:digVal")
        dig_xml = etree.fromstring(nfe).findtext(".//ds:DigestValue", namespaces=_NS_DS)
        if dig_nfe and dig_nfe != dig_xml:
            logger.error(
                "NF-e %s nº %s: digVal do protocolo difere do XML guardado; precisa de conferência",
                self.modelo,
                data["numero"],
            )
            return self._processando(
                chave,
                t0,
                "O protocolo da SEFAZ não confere com o XML guardado; fale com o suporte "
                "antes de emitir de novo.",
            )
        try:
            proc = montar_nfe_proc(nfe, prot)
        except NfeXmlInvalido:
            # a nota vale na SEFAZ: o protocolo fica na resposta (ultima_resposta) para refazer
            data["prot_nfe"] = _limpo(prot).decode()
            return _resp(200, data, t0)
        base = self._base(chave)
        data["caminho_xml_nota_fiscal"] = self._guardar(f"{base}-procNFe.xml", proc)
        if not data["caminho_xml_nota_fiscal"]:
            data["prot_nfe"] = _limpo(prot).decode()
        if autorizada:
            try:
                gerar = gerar_danfce_pdf if self.modelo == "65" else gerar_danfe_pdf
                data["caminho_danfe"] = self._guardar(f"{base}-procNFe.pdf", gerar(proc))
            except Exception as exc:  # noqa: BLE001 - PDF quebrado não derruba nota autorizada
                logger.warning("Falha ao gerar o DANFE: %s", type(exc).__name__)
        return _resp(200, data, t0)

    # ── operações ───────────────────────────────────────────────────────────────

    def _recusa_de_modelo(self, dados: DadosEmissao, t0: float) -> RespostaEmissor | None:
        if dados.modelo != self.modelo or dados.ambiente != self.ambiente:
            return self._recusa(
                "erro_autorizacao", "Modelo ou ambiente da nota não confere com o emissor.", t0
            )
        return None

    def _montar_lote(
        self, payload: dict[str, Any], dados: DadosEmissao, t0: float
    ) -> tuple[bytes, bytes] | RespostaEmissor:
        """Monta, assina e valida no XSD: ``(nfe, lote)`` ou a recusa local (400)."""
        try:
            nfe = assinar_nfe(montar_nfe(payload, dados, self.config), self._cert)
            return nfe, lote_envi(nfe, _id_lote())
        except NfeXmlInvalido as exc:
            return _resp(400, _erro("XSD", str(exc)), t0)
        except KeyError as exc:
            return _resp(400, _erro("DADOS", f"Campo obrigatório ausente: {exc.args[0]}."), t0)
        except ValueError:
            return _resp(400, _erro("DADOS", "Dados inválidos para a nota."), t0)

    def validar(self, payload: dict[str, Any], dados: DadosEmissao) -> RespostaEmissor | None:
        """Faz a parte local do ``emitir`` (montar, assinar, XSD) sem gravar nem enviar.

        Args:
            payload: Dicionário do ``NFeBuilder``/``NfceBuilder``.
            dados: Numeração provisória (nada foi numerado ainda).

        Returns:
            A mesma resposta 400 que o ``emitir`` daria numa recusa local, ou None se válida.
        """
        t0 = time.monotonic()
        recusa = self._recusa_de_modelo(dados, t0)
        if recusa is not None:
            return recusa
        montado = self._montar_lote(payload, dados, t0)
        return montado if isinstance(montado, RespostaEmissor) else None

    def emitir(self, payload: dict[str, Any], dados: DadosEmissao) -> RespostaEmissor:
        """Monta, assina, valida, guarda e envia a nota (lote síncrono de uma NF-e).

        Args:
            payload: Dicionário do ``NFeBuilder``/``NfceBuilder``.
            dados: Série, número, chave e data já gravados no ``FiscalDocument``.

        Returns:
            200 com ``autorizado``/``denegado``/``erro_autorizacao``; 202
            ``processando_autorizacao`` (consultar pela chave depois); 400 sem envio; 503
            se não deu para guardar a NF-e (nada foi enviado).
        """
        t0 = time.monotonic()
        recusa = self._recusa_de_modelo(dados, t0)
        if recusa is not None:
            return recusa
        caminho_nfe = f"{self._base(dados.chave)}-NFe.xml"
        if default_storage.exists(caminho_nfe):
            # já houve envio desta chave: a nota pode existir (timeout) → só reenvia se 217
            anterior = self.consultar(dados.chave)
            if anterior.status_code != 404:
                return anterior
        montado = self._montar_lote(payload, dados, t0)
        if isinstance(montado, RespostaEmissor):
            return montado
        nfe, lote = montado
        try:
            guardar_xml(caminho_nfe, nfe)
        except Exception as exc:  # noqa: BLE001 - sem a NFe guardada não dá para remontar o proc
            logger.error("Falha ao guardar a NF-e antes do envio: %s", type(exc).__name__)
            return _resp(
                503,
                _erro("ARMAZENAMENTO", "Não foi possível guardar o XML; nada foi enviado."),
                t0,
            )
        try:
            ret = self._chamar("autorizacao", lote)
        except FalhaTransporte:
            logger.warning("SEFAZ sem resposta na NF-e %s nº %s", self.modelo, dados.numero)
            return self._processando(dados.chave, t0)
        cstat, motivo = _t(ret, "n:cStat"), _t(ret, "n:xMotivo")
        if cstat in ("103", "105"):
            return self._processando(dados.chave, t0, _mascarar(motivo) or MSG_SEM_RESPOSTA)
        prot = ret.find("n:protNFe", _NS)
        if cstat == "104" and prot is None:  # lote processado sem o resultado da nota
            return self._processando(dados.chave, t0)
        if cstat != "104":
            logger.warning(
                "Lote da NF-e %s nº %s recusado: cStat %s", self.modelo, dados.numero, cstat
            )
            return self._rejeitada(cstat, motivo, t0)
        cstat_nfe = _t(prot, "n:infProt/n:cStat")
        if cstat_nfe in AUTORIZADA | DENEGADA:
            return self._com_protocolo(dados.chave, nfe, prot, t0)
        motivo_nfe = _t(prot, "n:infProt/n:xMotivo")
        if cstat_nfe == "204":  # a chave já existe na SEFAZ: vale o que a consulta disser
            consulta = self.consultar(dados.chave)
            return consulta if consulta.status_code != 404 else self._processando(dados.chave, t0)
        if cstat_nfe == "539":
            # a chave que a SEFAZ cita no motivo (44 dígitos) não é dado pessoal
            logger.error(
                "NF-e %s nº %s: número já usado por outra NF-e na SEFAZ: %s",
                self.modelo,
                dados.numero,
                _mascarar(motivo_nfe),
            )
            data = {"status": "erro_autorizacao", "mensagem_sefaz": _mascarar(motivo_nfe)}
            data.update(
                _erro(
                    "CHAVE_DIFERENTE",
                    f"O número {dados.numero} da série {dados.serie} já está em uso por outra "
                    "NF-e na SEFAZ. Fale com o suporte.",
                )
            )
            return _resp(200, data, t0)
        logger.warning("NF-e %s nº %s rejeitada: cStat %s", self.modelo, dados.numero, cstat_nfe)
        return self._rejeitada(cstat_nfe, motivo_nfe, t0)

    def consultar(self, chave: str) -> RespostaEmissor:
        """Consulta a situação da nota pela chave (``consSitNFe`` 4.00).

        Só respostas conclusivas sobre a nota são terminais; qualquer outra (pedido recusado,
        certificado, SEFAZ indisponível, nota sem o XML guardado) fica ``processando`` para
        nunca liberar um número que pode estar autorizado.

        Returns:
            200 ``autorizado``/``denegado`` (monta o ``nfeProc`` com a NFe guardada antes do
            envio) ou ``cancelado``; 404 se cStat 217 (não existe); 202 nos demais casos.
        """
        t0 = time.monotonic()
        pedido = (
            f'<consSitNFe xmlns="{NS_NFE}" versao="4.00"><tpAmb>{self._tp_amb}</tpAmb>'
            f"<xServ>CONSULTAR</xServ><chNFe>{chave}</chNFe></consSitNFe>"
        ).encode()
        if validar_xsd(pedido, XSD_CONS_SIT):
            logger.warning("Consulta da NF-e %s com chave inválida; nada enviado", self.modelo)
            return self._processando(chave, t0, "Chave de acesso inválida; consulta não enviada.")
        try:
            ret = self._chamar("consulta", pedido)
        except FalhaTransporte:
            return self._processando(chave, t0)
        cstat, motivo = _t(ret, "n:cStat"), _t(ret, "n:xMotivo")
        if cstat == "217":
            return _resp(404, _erro("217", motivo or "NF-e não consta na base da SEFAZ."), t0)
        cancelada_por_evento = any(
            _t(p, "n:evento/n:infEvento/n:tpEvento") == "110111"
            and _t(p, "n:retEvento/n:infEvento/n:cStat") in ("135", "155")
            for p in ret.findall("n:procEventoNFe", _NS)
        )
        if cstat in CANCELADA or (cstat in AUTORIZADA and cancelada_por_evento):
            data = {"status": "cancelado", "chave_nfe": chave, "mensagem_sefaz": _mascarar(motivo)}
            return _resp(200, data, t0)
        prot = ret.find("n:protNFe", _NS)
        if cstat not in AUTORIZADA | DENEGADA or prot is None:
            logger.warning("Consulta da NF-e %s inconclusiva: cStat %s", self.modelo, cstat or "?")
            return self._processando(chave, t0, _mascarar(motivo) or MSG_SEM_RESPOSTA)
        nfe = self._ler(f"{self._base(chave)}-NFe.xml")
        if nfe is None:
            logger.error("NF-e %s registrada na SEFAZ sem o XML assinado guardado", self.modelo)
            resp = self._processando(
                chave,
                t0,
                "A SEFAZ registrou a nota, mas o XML enviado não foi encontrado; "
                "fale com o suporte antes de emitir de novo.",
            )
            resp.data["prot_nfe"] = _limpo(prot).decode()  # a autorização não se perde
            return resp
        return self._com_protocolo(chave, nfe, prot, t0)

    def _evento(
        self,
        chave: str,
        tp: str,
        seq: int,
        detalhe: list[tuple[str, str]],
        xsd: Any,
        aceitos: frozenset[str],
        status_erro: str,
        t0: float,
    ) -> tuple[RespostaEmissor | None, etree._Element | None, bytes]:
        """Assina, valida e envia um evento à RecepcaoEvento4 da SEFAZ-AM.

        Returns:
            ``(erro, infEvento do retorno, procEventoNFe)``; ``erro`` é ``None`` se a SEFAZ
            aceitou (``procEventoNFe`` vazio na duplicidade 573).
        """
        id_ = f"ID{tp}{chave}{seq:02d}"
        evento = etree.Element(f"{{{NS_NFE}}}evento", versao="1.00", nsmap={None: NS_NFE})
        inf = _el(evento, "infEvento", Id=id_)
        for nome, valor in (
            ("cOrgao", C_UF_AM),
            ("tpAmb", self._tp_amb),
            ("CNPJ", self.config.cnpj),
            ("chNFe", chave),
            ("dhEvento", _agora()),
            ("tpEvento", tp),
            ("nSeqEvento", str(seq)),
            ("verEvento", "1.00"),
        ):
            _el(inf, nome, valor)
        det = _el(inf, "detEvento", versao="1.00")
        for nome, valor in detalhe:
            _el(det, nome, valor)
        assinado = _sem_declaracao(
            assinar(etree.tostring(evento), id_, self._cert, "sha1", "inclusiva")
        )
        env = (
            f'<envEvento xmlns="{NS_NFE}" versao="1.00"><idLote>{_id_lote()}</idLote>'.encode()
            + assinado
            + b"</envEvento>"
        )
        erros = validar_xsd(env, xsd)
        if erros:
            logger.error("XSD recusou o evento %s (%d erro(s))", tp, len(erros))
            msg = _mascarar(f"Evento inválido: {erros[0]}")
            return self._recusa(status_erro, msg, t0, "XSD"), None, b""
        try:
            ret = self._chamar("evento", env)
        except FalhaTransporte as exc:
            return _resp(503, {"status": status_erro, **_erro("TIMEOUT", str(exc))}, t0), None, b""
        ret_ev = ret.find("n:retEvento", _NS)
        inf_ret = ret_ev.find("n:infEvento", _NS) if ret_ev is not None else None
        cstat = _t(inf_ret, "n:cStat") or _t(ret, "n:cStat")
        motivo = _t(inf_ret, "n:xMotivo") or _t(ret, "n:xMotivo") or "A SEFAZ recusou o evento."
        if cstat not in aceitos:
            logger.warning("Evento %s recusado: cStat %s", tp, cstat or "?")
            erro = _resp(422, {"status": status_erro, **_erro(cstat or "SEM_CSTAT", motivo)}, t0)
            return erro, inf_ret, b""
        if cstat == "573":  # duplicidade: o evento já estava registrado
            return None, inf_ret, b""
        proc = (
            f'<procEventoNFe xmlns="{NS_NFE}" versao="1.00">'.encode()
            + assinado
            + _limpo(ret_ev)
            + b"</procEventoNFe>"
        )
        return None, inf_ret, proc

    def cancelar(
        self,
        chave: str,
        protocolo: str,
        justificativa: str,
        *,
        autorizada_em: datetime | None,
    ) -> RespostaEmissor:
        """Cancela a nota (evento 110111, nSeqEvento 1).

        Recusa antes da rede nota sem protocolo ou sem data de autorização, fora das 24 h
        da autorização (a SEFAZ é a palavra final) ou com justificativa fora de 15–255.

        Args:
            chave: Chave de acesso de 44 dígitos.
            protocolo: ``nProt`` da autorização.
            justificativa: 15 a 255 caracteres.
            autorizada_em: Data/hora da autorização (``FiscalDocument.authorized_at``).

        Returns:
            200 ``cancelado`` com ``caminho_xml_cancelamento``; 400 sem envio; 422 se a
            SEFAZ recusou; 503 sem resposta.
        """
        t0 = time.monotonic()
        if not protocolo or autorizada_em is None:
            return self._recusa("erro_cancelamento", "Só nota autorizada pode ser cancelada.", t0)
        if timezone.now() - autorizada_em > PRAZO_CANCELAMENTO:
            return self._recusa(
                "erro_cancelamento",
                "Prazo de cancelamento encerrado (24 h da autorização).",
                t0,
                "PRAZO",
            )
        just = _texto_livre(justificativa, 15, 255)
        if just is None:
            return self._recusa(
                "erro_cancelamento", "A justificativa deve ter de 15 a 255 caracteres.", t0
            )
        erro, inf_ret, proc = self._evento(
            chave,
            "110111",
            1,
            [("descEvento", "Cancelamento"), ("nProt", protocolo), ("xJust", just)],
            XSD_ENV_CANC,
            frozenset({"135", "155", "573"}),
            "erro_cancelamento",
            t0,
        )
        if erro is not None:
            return erro
        caminho = self._guardar(f"{self._base(chave)}-110111.xml", proc) if proc else ""
        data = {
            "status": "cancelado",
            "chave_nfe": chave,
            "protocolo": _t(inf_ret, "n:nProt"),
            "caminho_xml_cancelamento": caminho,
        }
        return _resp(200, data, t0)

    def carta_correcao(self, chave: str, texto: str, sequencia: int) -> RespostaEmissor:
        """Registra a carta de correção (evento 110110) e gera o DACC-e. Só NF-e (55).

        Args:
            chave: Chave de acesso de 44 dígitos.
            texto: Correção, 15 a 1000 caracteres.
            sequencia: ``nSeqEvento`` (1 a 20; a última CC-e substitui as anteriores).

        Returns:
            200 ``autorizado`` com ``caminho_xml_carta_correcao`` e
            ``caminho_pdf_carta_correcao``; 400 sem envio; 422 se a SEFAZ recusou.
        """
        t0 = time.monotonic()
        status_erro = "erro_carta_correcao"
        if self.modelo != "55":
            return self._recusa(status_erro, "Carta de correção só existe para NF-e.", t0)
        if not 1 <= sequencia <= 20:
            return self._recusa(status_erro, "No máximo 20 cartas de correção por nota.", t0)
        correcao = _texto_livre(texto, 15, 1000)
        if correcao is None:
            return self._recusa(status_erro, "A correção deve ter de 15 a 1000 caracteres.", t0)
        erro, inf_ret, proc = self._evento(
            chave,
            "110110",
            sequencia,
            [
                ("descEvento", "Carta de Correcao"),
                ("xCorrecao", correcao),
                ("xCondUso", X_COND_USO),
            ],
            XSD_ENV_CCE,
            frozenset({"135", "136", "573"}),
            status_erro,
            t0,
        )
        if erro is not None:
            return erro
        if _t(inf_ret, "n:cStat") == "573":  # a sequência já existe: este texto NÃO foi registrado
            data = {"status": status_erro, "sequencia_consumida": sequencia}
            data.update(
                _erro(
                    "CCE_SEQUENCIA_DUPLICADA",
                    "Já havia uma carta de correção com essa sequência registrada na SEFAZ; "
                    "envie a carta de novo para registrar este texto.",
                )
            )
            return _resp(422, data, t0)
        base = f"{self._base(chave)}-110110-{sequencia:02d}"
        data = {
            "status": "autorizado",
            "chave_nfe": chave,
            "sequencia": sequencia,
            "protocolo": _t(inf_ret, "n:nProt"),
            "caminho_xml_carta_correcao": self._guardar(f"{base}.xml", proc) if proc else "",
            "caminho_pdf_carta_correcao": "",
        }
        xml_nfe = self._ler(f"{self._base(chave)}-procNFe.xml") or self._ler(
            f"{self._base(chave)}-NFe.xml"
        )
        if xml_nfe and proc:
            try:
                data["caminho_pdf_carta_correcao"] = self._guardar(
                    f"{base}.pdf", gerar_dacce_pdf(xml_nfe, proc)
                )
            except Exception as exc:  # noqa: BLE001 - PDF quebrado não desfaz o evento
                logger.warning("Falha ao gerar o DACC-e: %s", type(exc).__name__)
        return _resp(200, data, t0)

    def inutilizar(
        self, serie: str, inicio: int, fim: int, justificativa: str, ano: int
    ) -> RespostaEmissor:
        """Inutiliza a faixa ``inicio..fim`` da série (``inutNFe`` 4.00, assinado em ``infInut``).

        Args:
            serie: Série da numeração.
            inicio: Primeiro número da faixa.
            fim: Último número da faixa.
            justificativa: 15 a 255 caracteres.
            ano: Ano da numeração (2 ou 4 dígitos).

        Returns:
            200 ``autorizado`` com ``protocolo`` e ``caminho_xml`` (``procInutNFe``); 400 sem
            envio; 422 se a SEFAZ recusou; 503 sem resposta.
        """
        t0 = time.monotonic()
        if not 1 <= inicio <= fim <= 999_999_999:
            return self._recusa("erro_inutilizacao", "Faixa de numeração inválida.", t0)
        just = _texto_livre(justificativa, 15, 255)
        if just is None:
            return self._recusa(
                "erro_inutilizacao", "A justificativa deve ter de 15 a 255 caracteres.", t0
            )
        aa = f"{int(ano) % 100:02d}"
        id_ = (
            f"ID{C_UF_AM}{aa}{self.config.cnpj}{self.modelo}{int(serie):03d}"
            f"{inicio:09d}{fim:09d}"
        )
        raiz = etree.Element(f"{{{NS_NFE}}}inutNFe", versao="4.00", nsmap={None: NS_NFE})
        inf = _el(raiz, "infInut", Id=id_)
        for nome, valor in (
            ("tpAmb", self._tp_amb),
            ("xServ", "INUTILIZAR"),
            ("cUF", C_UF_AM),
            ("ano", aa),
            ("CNPJ", self.config.cnpj),
            ("mod", self.modelo),
            ("serie", str(int(serie))),
            ("nNFIni", str(inicio)),
            ("nNFFin", str(fim)),
            ("xJust", just),
        ):
            _el(inf, nome, valor)
        assinado = assinar(etree.tostring(raiz), id_, self._cert, "sha1", "inclusiva")
        erros = validar_xsd(assinado, XSD_INUT)
        if erros:
            logger.error("XSD recusou a inutilização (%d erro(s))", len(erros))
            return self._recusa(
                "erro_inutilizacao", f"Inutilização inválida: {_mascarar(erros[0])}", t0, "XSD"
            )
        try:
            ret = self._chamar("inutilizacao", assinado)
        except FalhaTransporte as exc:
            return _resp(503, {"status": "erro_inutilizacao", **_erro("TIMEOUT", str(exc))}, t0)
        cstat, motivo = _t(ret, "n:infInut/n:cStat"), _t(ret, "n:infInut/n:xMotivo")
        if cstat != "102":
            logger.warning("Inutilização recusada: cStat %s", cstat or "?")
            data = {"status": "erro_inutilizacao"}
            data.update(_erro(cstat or "SEM_CSTAT", motivo or "A SEFAZ recusou a inutilização."))
            return _resp(422, data, t0)
        proc = (
            # raiz com P maiúsculo, como no procInutNFe_v4.00.xsd oficial
            f'<ProcInutNFe xmlns="{NS_NFE}" versao="4.00">'.encode()
            + _sem_declaracao(assinado)
            + _limpo(ret)
            + b"</ProcInutNFe>"
        )
        data = {
            "status": "autorizado",
            "protocolo": _t(ret, "n:infInut/n:nProt"),
            "caminho_xml": self._guardar(
                f"fiscal-proprio/nfe/{self.ambiente}/{id_[2:]}-procInutNFe.xml", proc
            ),
            "mensagem_sefaz": _mascarar(motivo),
        }
        return _resp(200, data, t0)
