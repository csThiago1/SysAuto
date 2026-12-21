"""Emissor próprio da NFS-e nacional (Sefin Nacional, leiaute 1.02).

Expõe ``emit_nfse``, ``consult_nfse``, ``cancel_nfse`` e ``close`` devolvendo um
``RespostaEmissor``, com ``data`` no formato que ``FiscalService._aplicar_resposta`` lê.
O envio usa TLS mútuo com o certificado A1 da empresa e corpo JSON com o XML assinado em
GZip + Base64.

Confirmado na homologação de 16/12/2026 (produção restrita, SefinNacional_1.8.0):
  * POST ``{URL_SEFIN}/nfse`` com mTLS; só aceita ``versao="1.02"`` e exige a declaração
    XML com encoding UTF-8 (E1229 sem ela).
  * Erro 400: ``{"erros": [{"Codigo", "Descricao", "Complemento"}]}``.
  * Retenções: GET ``{URL_ADN}/parametrizacao/{mun}/{AAAA-MM-01}/retencoes`` devolve as
    regras municipais (não uma lista de CNPJs).
Ainda a confirmar: as bases v2 de produção, o sucesso do POST
(``{"chaveAcesso", "nfseXmlGZipB64", ...}``), a duplicidade (409 ou
``CODIGOS_DUPLICIDADE``) e a resposta do cancelamento (2xx).

Nada de XML, certificado, chave ou CPF/CNPJ de pessoas vai para log.
"""
import base64
import binascii
import gzip
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal

import requests
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from lxml import etree

from apps.fiscal.models import FiscalConfigModel, FiscalDocument
from apps.fiscal.proprio.assinatura import assinar
from apps.fiscal.proprio.certificado import (
    CertificadoCarregado,
    CertificadoInvalido,
    certificado_do_emissor,
)
from apps.fiscal.proprio.danfse import gerar_danfse_pdf
from apps.fiscal.proprio.dps import Dps, dps_id, montar_cancelamento, montar_dps
from apps.fiscal.proprio.mtls import SessaoMtls

logger = logging.getLogger(__name__)

# Produção: bases do leiaute 1.02 (gov.br, 16/12/2026) — confirmar na 1ª emissão de produção.
URL_SEFIN = {
    "producao": "https://sefin.nfse.gov.br/v2",
    "homologacao": "https://sefin.producaorestrita.nfse.gov.br/SefinNacional",
}
URL_ADN = {
    "producao": "https://adn.nfse.gov.br/v2",
    "homologacao": "https://adn.producaorestrita.nfse.gov.br",
}
# Parametrização municipal de retenções do ISS (base ADN, competência AAAA-MM-01).
CAMINHO_RETENCOES = "/parametrizacao/{municipio}/{competencia}/retencoes"
ALGORITMO_ASSINATURA: Literal["sha1", "sha256"] = "sha1"
CODIGOS_DUPLICIDADE = frozenset({"E0014"})
TIMEOUT = (10, 60)  # (conexão, leitura) em segundos

_MSG_TIMEOUT = "Sem resposta da Sefin; tente de novo."
_MSG_CERTIFICADO = (
    "A Receita recusou o certificado (HTTP 401/403): confira o certificado do emissor."
)
# Falhas ao ler o XML compactado que a Sefin devolveu (base64/GZip corrompidos).
_ERROS_DESCOMPACTAR = (binascii.Error, OSError, EOFError, ValueError)


@dataclass
class RespostaEmissor:
    """Resposta normalizada de uma chamada ao emissor; nunca levanta em 4xx/5xx."""

    status_code: int
    data: dict[str, Any] | None
    duration_ms: int
    raw_text: str = ""
    headers: dict[str, str] = field(default_factory=dict)


def _resp(status: int, data: dict[str, Any], inicio: float) -> RespostaEmissor:
    return RespostaEmissor(
        status_code=status, data=data, duration_ms=int((time.monotonic() - inicio) * 1000)
    )


# CPF/CNPJ (11 ou 14 dígitos, com ou sem máscara) citados em mensagens de erro.
_DOC_PESSOA = re.compile(
    r"(?<!\d)(?:\d{3}\.\d{3}\.\d{3}-\d{2}|\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}"
    r"|\d{14}|\d{11})(?!\d)"
)


def _mascarar(texto: str) -> str:
    """Troca CPF/CNPJ da mensagem por ``***`` antes de gravar ou devolver."""
    return _DOC_PESSOA.sub("***", texto)


def _erro(codigo: str, mensagem: str) -> dict[str, Any]:
    return {"erros": [{"codigo": codigo, "mensagem": _mascarar(mensagem)}]}


def _digitos(valor: Any) -> str:
    return "".join(c for c in str(valor or "") if c.isdigit())


# TSChaveNFSe 1.02: o trecho de 4 posições antes do DV pode ter letras.
_CHAVE_NFSE = re.compile(r"[0-9]{9}[0-9A-Z]{14}[0-9]{22}[0-9A-Z]{4}[0-9]")


def _chave_valida(chave: str) -> bool:
    return bool(_CHAVE_NFSE.fullmatch(chave or ""))


def _compactar(xml: bytes) -> str:
    return base64.b64encode(gzip.compress(xml)).decode("ascii")


def _descompactar(b64: str) -> bytes:
    return gzip.decompress(base64.b64decode(b64))


def _corpo(r: Any) -> dict[str, Any]:
    try:
        corpo = r.json()
    except ValueError:
        return {}
    return corpo if isinstance(corpo, dict) else {}


def _erros(corpo: dict[str, Any], status: int) -> list[dict[str, str]]:
    """Traduz a lista de erros da Sefin para ``[{"codigo", "mensagem"}]``."""
    brutos = corpo.get("erros") or corpo.get("Erros") or []
    saida = []
    for e in brutos if isinstance(brutos, list) else []:
        if isinstance(e, dict):
            codigo = e.get("Codigo") or e.get("codigo") or ""
            msg = e.get("Descricao") or e.get("descricao") or e.get("mensagem") or ""
            complemento = e.get("Complemento") or e.get("complemento")
            if complemento:
                msg = f"{msg} — {complemento}"
            saida.append({"codigo": str(codigo), "mensagem": _mascarar(str(msg))})
    if not saida:
        saida.append({"codigo": f"HTTP_{status}", "mensagem": "A Sefin recusou a requisição."})
    return saida


def _regras_retencao(corpo: Any) -> list[dict[str, Any]]:
    """Regras de ``{"retencoes": {"retencoesMunicipais": [...]}}``.

    Raises:
        ValueError: formato inesperado (nunca devolve lista parcial).
    """
    retencoes = corpo.get("retencoes") if isinstance(corpo, dict) else None
    regras = retencoes.get("retencoesMunicipais") if isinstance(retencoes, dict) else None
    if not isinstance(regras, list) or not all(isinstance(r, dict) for r in regras):
        raise ValueError("Resposta de retenções em formato inesperado.")
    return regras


def _numero_e_chave(xml: bytes) -> tuple[str, str]:
    """Extrai o nNFSe e a chave de 50 caracteres (alfanumérica no leiaute 1.02) do XML.

    Devolve vazios se não achar.
    """
    try:
        raiz = etree.fromstring(xml, etree.XMLParser(resolve_entities=False, no_network=True))
    except etree.XMLSyntaxError:
        return "", ""
    numero = raiz.xpath("string(//*[local-name()='nNFSe'])")
    ident = raiz.xpath("string(//*[local-name()='infNFSe']/@Id)")
    return numero.strip(), ident[3:] if ident.startswith("NFS") else ""


class NfseNacionalEmissor:
    """Cliente da NFS-e nacional de emissão, consulta e cancelamento.

    Uso:
        with NfseNacionalEmissor(config) as emissor:
            resp = emissor.emit_nfse(ref, payload)

    Args:
        config: Configuração fiscal do emissor (CNPJ e ambiente).
        session: Sessão ``requests`` já pronta (testes). Sem ela, é criada uma sessão com
            TLS mútuo a partir de dois PEM temporários (0600), apagados em ``close()``.

    Raises:
        CertificadoInvalido: Sem certificado ativo ou vencido (propaga ao chamador).
    """

    def __init__(
        self, config: FiscalConfigModel, session: requests.Session | None = None
    ) -> None:
        self.config = config
        self.ambiente = config.environment
        self.base = URL_SEFIN[self.ambiente]
        self._cert: CertificadoCarregado = certificado_do_emissor(config)
        if self._cert.cnpj != _digitos(config.cnpj):
            raise CertificadoInvalido(
                f"O certificado ativo é do CNPJ {self._cert.cnpj}, "
                f"não do emissor {config.cnpj}."
            )
        self._mtls: SessaoMtls | None = None
        if session is None:
            session = self._sessao_mtls()
        self._session = session

    # ── infraestrutura ──────────────────────────────────────────────────────────

    def _sessao_mtls(self) -> requests.Session:
        self._mtls = SessaoMtls(self._cert)
        return self._mtls.session

    def close(self) -> None:
        """Fecha a sessão e apaga os PEM temporários (idempotente)."""
        sessao, self._session = getattr(self, "_session", None), None
        mtls, self._mtls = getattr(self, "_mtls", None), None
        if mtls is not None:
            mtls.close()  # fecha a sessão e apaga os PEM
        elif sessao is not None:
            sessao.close()

    def __enter__(self) -> "NfseNacionalEmissor":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _req(self, metodo: str, caminho: str, json: dict[str, Any] | None = None) -> Any:
        return self._session.request(
            metodo, f"{self.base}{caminho}", json=json, timeout=TIMEOUT
        )

    def consultar_retencoes(self, municipio: str, competencia: date) -> list[dict[str, Any]]:
        """Regras municipais de retenção do ISS (``retencoesMunicipais``) da competência.

        Raises:
            ValueError: HTTP diferente de 200 ou corpo ilegível (o chamador bloqueia a emissão).
            requests.RequestException: falha de rede.
        """
        caminho = CAMINHO_RETENCOES.format(
            municipio=municipio, competencia=competencia.replace(day=1).isoformat()
        )
        r = self._session.request("GET", f"{URL_ADN[self.ambiente]}{caminho}", timeout=TIMEOUT)
        if r.status_code != 200:
            raise ValueError(f"Parametrização de retenções devolveu HTTP {r.status_code}.")
        return _regras_retencao(r.json())

    # ── armazenamento e tradução ────────────────────────────────────────────────

    def _guardar_xml(self, chave: str, xml: bytes) -> str:
        caminho = f"fiscal-proprio/{self.config.cnpj}/nfse/{chave}.xml"
        if default_storage.exists(caminho):
            default_storage.delete(caminho)
        return default_storage.save(caminho, ContentFile(xml))

    def _guardar_pdf(self, chave: str, xml: bytes) -> str:
        """Gera o DANFSe e guarda ao lado do XML; ``""`` se falhar (nunca levanta)."""
        try:
            pdf = gerar_danfse_pdf(xml)
            caminho = f"fiscal-proprio/{self.config.cnpj}/nfse/{chave}.pdf"
            if default_storage.exists(caminho):
                default_storage.delete(caminho)
            return default_storage.save(caminho, ContentFile(pdf))
        except Exception:  # noqa: BLE001 - PDF quebrado não pode derrubar nota autorizada
            logger.warning("Falha ao gerar o DANFSe da NFS-e; nota segue autorizada")
            return ""

    def _autorizada(
        self, chave: str, xml_b64: str | None, inicio: float, status: int = 200
    ) -> RespostaEmissor:
        """Monta a resposta 'autorizado', guardando o XML quando veio na resposta."""
        try:
            xml = _descompactar(xml_b64) if xml_b64 else b""
        except _ERROS_DESCOMPACTAR:
            logger.warning("XML da NFS-e ilegível na resposta da Sefin")
            return self._pendente(chave, inicio)
        numero, chave_xml = _numero_e_chave(xml) if xml else ("", "")
        chave = chave or chave_xml
        data: dict[str, Any] = {
            "status": "autorizado",
            "chave_nfse": chave,
            "numero_nfse": numero,
            "caminho_xml_nota_fiscal": "",
            "caminho_pdf": self._guardar_pdf(chave, xml) if xml else "",
        }
        try:
            data["caminho_xml_nota_fiscal"] = self._guardar_xml(chave, xml) if xml else ""
        except Exception as exc:  # noqa: BLE001 - a nota existe na Receita; nunca desfazer
            # O XML segue na resposta (vai para ultima_resposta) para ser guardado depois.
            logger.error("Falha ao guardar o XML da NFS-e autorizada: %s", type(exc).__name__)
            data["nfse_xml_gzip_b64"] = xml_b64
        return _resp(status, data, inicio)

    def _rejeitada(self, status: int, corpo: dict[str, Any], inicio: float) -> RespostaEmissor:
        data = {"status": "erro_autorizacao", "erros": _erros(corpo, status)}
        return _resp(status, data, inicio)

    def _id_dps(self, payload: dict[str, Any]) -> str:
        return dps_id(
            payload["codigo_municipio_emissora"],
            _digitos(payload["cnpj_prestador"]),
            payload["serie_dps"],
            payload["numero_dps"],
        )

    def _por_chave(self, chave: str, inicio: float) -> RespostaEmissor | None:
        """Busca a nota pela chave; ``None`` se não veio com XML."""
        r = self._req("GET", f"/nfse/{chave}")
        if r.status_code != 200:
            return None
        xml_b64 = _corpo(r).get("nfseXmlGZipB64")
        if not xml_b64:
            return None
        return self._autorizada(chave, xml_b64, inicio)

    @staticmethod
    def _confere(xml: bytes, payload: dict[str, Any]) -> bool:
        """Confere prestador, tomador e valor do XML da nota com o payload."""
        try:
            raiz = etree.fromstring(
                xml, etree.XMLParser(resolve_entities=False, no_network=True)
            )
        except etree.XMLSyntaxError:
            return False

        def texto(caminho: str) -> str:
            return str(raiz.xpath(f"string({caminho})")).strip()

        prest = texto("//*[local-name()='prest']/*[local-name()='CNPJ']")
        toma = _digitos(
            texto("//*[local-name()='toma']/*[local-name()='CPF']")
            or texto("//*[local-name()='toma']/*[local-name()='CNPJ']")
        )
        valor = texto("//*[local-name()='vServPrest']/*[local-name()='vServ']")
        esperado_toma = _digitos(payload.get("cpf_tomador")) or _digitos(
            payload.get("cnpj_tomador")
        )
        try:
            valor_ok = f"{float(valor):.2f}" == f"{float(payload['valor_servico']):.2f}"
        except (ValueError, KeyError):
            valor_ok = False
        return (
            prest == _digitos(payload["cnpj_prestador"])
            and toma == esperado_toma
            and valor_ok
        )

    def _pendente(
        self, chave: str, inicio: float, codigo: str = "TIMEOUT", mensagem: str = _MSG_TIMEOUT
    ) -> RespostaEmissor:
        data = _erro(codigo, mensagem)
        data.update({"status": "pendente", "chave_nfse": chave})
        return _resp(503, data, inicio)

    def _adotar(
        self,
        id_dps: str,
        inicio: float,
        ref: str,
        payload: dict[str, Any] | None,
        r_dps: Any = None,
    ) -> RespostaEmissor | None:
        """Tenta adotar a nota já existente para a DPS.

        ``r_dps``: resposta do GET /dps já feito pelo chamador (evita repetir a chamada).

        Returns:
            Autorizada; 409 se a nota é de outro documento (só com ``payload``); 503 se a
            Sefin não respondeu ou a nota veio sem XML; ``None`` se a DPS não existe.
        """
        try:
            r = r_dps if r_dps is not None else self._req("GET", f"/dps/{id_dps}")
            if r.status_code != 200:
                return None
            chave = str(_corpo(r).get("chaveAcesso") or "")
            if not chave:
                return None
        except (requests.Timeout, requests.ConnectionError):
            return _resp(503, _erro("TIMEOUT", _MSG_TIMEOUT), inicio)
        try:
            rn = self._req("GET", f"/nfse/{chave}")
        except (requests.Timeout, requests.ConnectionError):
            return self._pendente(chave, inicio)
        xml_b64 = _corpo(rn).get("nfseXmlGZipB64") if rn.status_code == 200 else None
        if not xml_b64:
            return self._pendente(chave, inicio)
        try:
            xml_nota = _descompactar(xml_b64)
        except _ERROS_DESCOMPACTAR:
            logger.warning("XML da nota ilegível ao adotar ref=%s", ref)
            return self._pendente(chave, inicio)
        if payload is not None and not self._confere(xml_nota, payload):
            logger.warning("DPS de outra nota ref=%s", ref)
            return _resp(
                409,
                _erro(
                    "DPS_DE_OUTRA_NOTA",
                    "O número da DPS já foi usado por outra nota; emita de novo.",
                ),
                inicio,
            )
        return self._autorizada(chave, xml_b64, inicio)

    # ── operações públicas ──────────────────────────────────────────────────────

    def emit_nfse(self, ref: str, payload: dict[str, Any]) -> RespostaEmissor:
        """Emite a NFS-e: monta, valida (XSD), assina e envia a DPS.

        Args:
            ref: Referência de idempotência do documento (só para log).
            payload: Dicionário do ``ManausNfseBuilder``.

        Returns:
            ``RespostaEmissor``; 400 sem rede se os dados/XSD falham; 503 se a Sefin não
            respondeu (ou deu 5xx) e a DPS não virou nota.
        """
        inicio = time.monotonic()
        return self._enviar(ref, payload, inicio)

    def _montar_valida(
        self, payload: dict[str, Any], inicio: float
    ) -> Dps | RespostaEmissor:
        """Monta a DPS e confere XSD e prestador: a DPS, ou a recusa local (400, sem rede)."""
        try:
            dps = montar_dps(payload, self.ambiente)
        except ValueError as exc:
            return _resp(400, _erro("DADOS", str(exc)), inicio)
        except KeyError as exc:
            return _resp(400, _erro("XSD", f"Campo obrigatório ausente: {exc.args[0]}."), inicio)
        problemas = dps.validate_xml()
        if problemas:
            return _resp(400, _erro("XSD", str(problemas[0])), inicio)

        if _digitos(payload.get("cnpj_prestador")) != self._cert.cnpj:
            return _resp(
                400, _erro("DADOS", "O CNPJ do prestador não é o do certificado."), inicio
            )
        return dps

    def validar(self, payload: dict[str, Any]) -> RespostaEmissor | None:
        """Faz a parte local do ``emit_nfse`` (montar, XSD, prestador) sem assinar nem enviar.

        Args:
            payload: Dicionário do ``ManausNfseBuilder`` (numeração provisória basta).

        Returns:
            A mesma resposta 400 que o ``emit_nfse`` daria numa recusa local, ou None se válida.
        """
        dps = self._montar_valida(payload, time.monotonic())
        return dps if isinstance(dps, RespostaEmissor) else None

    def _enviar(self, ref: str, payload: dict[str, Any], inicio: float) -> RespostaEmissor:
        """Monta, valida, assina e envia a DPS; traduz o desfecho (usado por emissão e reenvio)."""
        dps = self._montar_valida(payload, inicio)
        if isinstance(dps, RespostaEmissor):
            return dps

        xml = assinar(dps.to_xml().encode(), dps.infDPS.Id, self._cert, ALGORITMO_ASSINATURA)
        id_dps = dps.infDPS.Id
        try:
            r = self._req("POST", "/nfse", {"dpsXmlGZipB64": _compactar(xml)})
        except (requests.Timeout, requests.ConnectionError):
            logger.warning("Sefin sem resposta no envio ref=%s; consultando a DPS", ref)
            return self._adotar_ou_503(id_dps, inicio, ref, payload)

        corpo = _corpo(r)
        logger.info("Sefin emissão ref=%s status=%s", ref, r.status_code)
        if r.status_code in (401, 403):
            # mTLS recusado: a nota não tem culpa; fica pendente sem queimar o número.
            return self._pendente("", inicio, f"HTTP_{r.status_code}", _MSG_CERTIFICADO)
        if r.status_code >= 500 or r.status_code == 429:
            return self._adotar_ou_503(id_dps, inicio, ref, payload)
        if 200 <= r.status_code < 300:
            chave = str(corpo.get("chaveAcesso") or "")
            if chave and corpo.get("nfseXmlGZipB64"):
                return self._autorizada(chave, corpo["nfseXmlGZipB64"], inicio, r.status_code)
            # Nossa própria DPS foi aceita, mas sem chave/XML: busca pela consulta.
            return self._adotar(id_dps, inicio, ref, None) or _resp(
                503, _erro("TIMEOUT", _MSG_TIMEOUT), inicio
            )
        codigos = {e["codigo"] for e in _erros(corpo, r.status_code)}
        if r.status_code == 409 or codigos & CODIGOS_DUPLICIDADE:
            # A DPS existe na Sefin: nunca marcar como rejeitada (convidaria a uma 2ª nota).
            return self._adotar_ou_503(id_dps, inicio, ref, payload)
        return self._rejeitada(r.status_code, corpo, inicio)

    def _adotar_ou_503(
        self, id_dps: str, inicio: float, ref: str, payload: dict[str, Any]
    ) -> RespostaEmissor:
        adotada = self._adotar(id_dps, inicio, ref, payload)
        if adotada is not None:
            return adotada
        return _resp(503, _erro("TIMEOUT", _MSG_TIMEOUT), inicio)

    @staticmethod
    def _nao_encontrado(inicio: float) -> RespostaEmissor:
        return _resp(404, _erro("NAO_ENCONTRADA", "Documento não encontrado."), inicio)

    def consult_nfse(self, ref: str) -> RespostaEmissor:
        """Consulta a NFS-e do documento ``ref`` (pela chave ou, sem ela, pelo Id da DPS)."""
        inicio = time.monotonic()
        try:
            doc = FiscalDocument.objects.get(ref=ref)
        except FiscalDocument.DoesNotExist:
            return self._nao_encontrado(inicio)
        try:
            if _chave_valida(doc.key):
                achada = self._por_chave(doc.key, inicio)
            elif doc.payload_enviado:
                id_dps = self._id_dps(doc.payload_enviado)
                r_dps = None
                if (
                    doc.status == FiscalDocument.Status.PENDING
                    and doc.environment == self.ambiente
                ):
                    r_dps = self._req("GET", f"/dps/{id_dps}")
                    if r_dps.status_code == 404:
                        # A DPS nunca chegou à Sefin: reenvia a mesma (mesmo Id).
                        logger.info("Reenviando DPS pendente ref=%s", ref)
                        return self._reenviar(ref, doc.payload_enviado, inicio)
                achada = self._adotar(id_dps, inicio, ref, doc.payload_enviado, r_dps)
            else:
                achada = None
        except (requests.Timeout, requests.ConnectionError):
            return _resp(503, _erro("TIMEOUT", _MSG_TIMEOUT), inicio)
        if achada is not None:
            return achada
        return _resp(404, _erro("NAO_ENCONTRADA", "NFS-e não encontrada na Sefin."), inicio)

    def _reenviar(self, ref: str, payload: dict[str, Any], inicio: float) -> RespostaEmissor:
        """Reenvia a DPS pendente; falha local (400 sem status) vira rejeição.

        A DPS nem chegou à Receita, então o documento pode ser rejeitado sem risco.
        """
        resp = self._enviar(ref, payload, inicio)
        if resp.status_code == 400 and resp.data is not None and "status" not in resp.data:
            resp.data["status"] = "erro_autorizacao"
        return resp

    def cancel_nfse(self, ref: str, justificativa: str) -> RespostaEmissor:
        """Registra o evento de cancelamento (e101101) da NFS-e do documento ``ref``."""
        inicio = time.monotonic()
        try:
            doc = FiscalDocument.objects.get(ref=ref)
        except FiscalDocument.DoesNotExist:
            return self._nao_encontrado(inicio)
        if not _chave_valida(doc.key):
            return _resp(400, _erro("DADOS", "Nota sem chave de acesso nacional."), inicio)
        pedido = montar_cancelamento(doc.key, self.config.cnpj, self.ambiente, justificativa)
        problemas = pedido.validate_xml()
        if problemas:
            return _resp(400, _erro("XSD", str(problemas[0])), inicio)
        xml = assinar(
            pedido.to_xml().encode(), pedido.infPedReg.Id, self._cert, ALGORITMO_ASSINATURA
        )
        try:
            r = self._req(
                "POST",
                f"/nfse/{doc.key}/eventos",
                {"pedidoRegistroEventoXmlGZipB64": _compactar(xml)},
            )
        except (requests.Timeout, requests.ConnectionError):
            return _resp(503, _erro("TIMEOUT", _MSG_TIMEOUT), inicio)
        logger.info("Sefin cancelamento ref=%s status=%s", ref, r.status_code)
        if 200 <= r.status_code < 300:
            return _resp(r.status_code, {"status": "cancelado"}, inicio)
        if self._cancelamento_registrado(doc.key):
            # Pedido repetido (p.ex. depois de um timeout): o cancelamento já vale na Receita.
            logger.info("Sefin cancelamento ref=%s já estava registrado", ref)
            return _resp(200, {"status": "cancelado"}, inicio)
        data = {"status": "erro_cancelamento", "erros": _erros(_corpo(r), r.status_code)}
        return _resp(r.status_code, data, inicio)

    def _cancelamento_registrado(self, chave: str) -> bool:
        """True se a Sefin já tem o evento de cancelamento (101101, sequência 1) da nota."""
        try:
            r = self._req("GET", f"/nfse/{chave}/eventos/101101/1")
        except (requests.Timeout, requests.ConnectionError):
            return False
        if r.status_code != 200:
            return False
        eventos = _corpo(r).get("eventos")  # a Sefin responde 404 quando não há o evento
        return isinstance(eventos, list) and len(eventos) > 0
