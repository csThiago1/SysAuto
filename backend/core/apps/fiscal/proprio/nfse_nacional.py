"""Emissor próprio da NFS-e nacional (Sefin Nacional), em substituição ao Focus NFe.

Substitui os métodos de NFS-e do ``FocusNFeClient`` (``emit_nfse``, ``consult_nfse``,
``cancel_nfse``, ``close``) devolvendo o mesmo ``FocusResponse``, com ``data`` no formato
que ``FiscalService._apply_focus_data`` já lê. O envio usa TLS mútuo com o certificado A1
da empresa e corpo JSON com o XML assinado em GZip + Base64.

Formatos da Sefin assumidos (a CONFIRMAR NA HOMOLOGAÇÃO, Task 9):
  * URLs base (``URL_SEFIN``): a nfelib usa ``adn...//contribuinte`` para emitir, o
    manual cita a Sefin; ficam em constantes para troca fácil.
  * Sucesso do POST ``/nfse``: ``{"chaveAcesso", "idDps", "nfseXmlGZipB64", ...}``.
  * GET ``/dps/{id}``: ``{"chaveAcesso", ...}``; GET ``/nfse/{chave}``:
    ``{"nfseXmlGZipB64", ...}``.
  * Erro: ``{"erros": [{"Codigo", "Descricao"}]}`` (também aceita minúsculas).
  * Duplicidade de DPS: HTTP 409 ou código em ``CODIGOS_DUPLICIDADE``.
  * Algoritmo da assinatura (``ALGORITMO_ASSINATURA``) e resposta do cancelamento (2xx).

Nada de XML, certificado, chave ou CPF/CNPJ de pessoas vai para log.
"""
import base64
import gzip
import logging
import os
import tempfile
import time
from typing import Any, Literal

import requests
from cryptography.hazmat.primitives import serialization
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from lxml import etree

from apps.fiscal.clients.focus_nfe_client import FocusResponse
from apps.fiscal.models import FiscalConfigModel, FiscalDocument
from apps.fiscal.proprio.assinatura import assinar
from apps.fiscal.proprio.certificado import CertificadoCarregado, certificado_do_emissor
from apps.fiscal.proprio.dps import dps_id, montar_cancelamento, montar_dps

logger = logging.getLogger(__name__)

URL_SEFIN = {
    "producao": "https://sefin.nfse.gov.br/SefinNacional",
    "homologacao": "https://sefin.producaorestrita.nfse.gov.br/SefinNacional",
}
URL_ADN = {
    "producao": "https://adn.nfse.gov.br",
    "homologacao": "https://adn.producaorestrita.nfse.gov.br",
}
ALGORITMO_ASSINATURA: Literal["sha1", "sha256"] = "sha1"
CODIGOS_DUPLICIDADE = frozenset({"E0014"})
TIMEOUT = (10, 60)  # (conexão, leitura) em segundos

_MSG_TIMEOUT = "Sem resposta da Sefin; tente de novo."


def _resp(status: int, data: dict[str, Any], inicio: float) -> FocusResponse:
    return FocusResponse(
        status_code=status, data=data, duration_ms=int((time.monotonic() - inicio) * 1000)
    )


def _erro(codigo: str, mensagem: str) -> dict[str, Any]:
    return {"erros": [{"codigo": codigo, "mensagem": mensagem}]}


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
            saida.append({"codigo": str(codigo), "mensagem": str(msg)})
    if not saida:
        saida.append({"codigo": f"HTTP_{status}", "mensagem": "A Sefin recusou a requisição."})
    return saida


def _numero_e_chave(xml: bytes) -> tuple[str, str]:
    """Extrai (nNFSe, chave de 50 dígitos) do XML da NFS-e; vazios se não achar."""
    try:
        raiz = etree.fromstring(xml, etree.XMLParser(resolve_entities=False, no_network=True))
    except etree.XMLSyntaxError:
        return "", ""
    numero = raiz.xpath("string(//*[local-name()='nNFSe'])")
    ident = raiz.xpath("string(//*[local-name()='infNFSe']/@Id)")
    return numero.strip(), ident[3:] if ident.startswith("NFS") else ""


class NfseNacionalEmissor:
    """Cliente da NFS-e nacional com a mesma interface de NFS-e do ``FocusNFeClient``.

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
        self._pem_paths: list[str] = []
        if session is None:
            session = self._sessao_mtls()
        self._session = session

    # ── infraestrutura ──────────────────────────────────────────────────────────

    def _sessao_mtls(self) -> requests.Session:
        cert_pem = self._cert.certificate.public_bytes(serialization.Encoding.PEM)
        key_pem = self._cert.private_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        )
        try:
            for conteudo in (cert_pem, key_pem):
                with tempfile.NamedTemporaryFile(delete=False, suffix=".pem") as tmp:
                    self._pem_paths.append(tmp.name)
                    os.chmod(tmp.name, 0o600)
                    tmp.write(conteudo)
        except Exception:
            self.close()
            raise
        sessao = requests.Session()
        sessao.cert = (self._pem_paths[0], self._pem_paths[1])
        sessao.verify = True
        return sessao

    def close(self) -> None:
        """Fecha a sessão e apaga os PEM temporários (idempotente)."""
        sessao, self._session = getattr(self, "_session", None), None
        if sessao is not None:
            sessao.close()
        while self._pem_paths:
            caminho = self._pem_paths.pop()
            try:
                os.remove(caminho)
            except FileNotFoundError:
                pass

    def __enter__(self) -> "NfseNacionalEmissor":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _req(self, metodo: str, caminho: str, json: dict[str, Any] | None = None) -> Any:
        return self._session.request(
            metodo, f"{self.base}{caminho}", json=json, timeout=TIMEOUT
        )

    # ── armazenamento e tradução ────────────────────────────────────────────────

    def _guardar_xml(self, chave: str, xml: bytes) -> str:
        caminho = f"fiscal-proprio/{self.config.cnpj}/nfse/{chave}.xml"
        if default_storage.exists(caminho):
            default_storage.delete(caminho)
        return default_storage.save(caminho, ContentFile(xml))

    def _autorizada(
        self, chave: str, xml_b64: str | None, inicio: float, status: int = 200
    ) -> FocusResponse:
        """Monta a resposta 'autorizado', guardando o XML quando veio na resposta."""
        xml = _descompactar(xml_b64) if xml_b64 else b""
        numero, chave_xml = _numero_e_chave(xml) if xml else ("", "")
        chave = chave or chave_xml
        caminho = self._guardar_xml(chave, xml) if xml else ""
        data = {
            "status": "autorizado",
            "chave_nfse": chave,
            "numero_nfse": numero,
            "caminho_xml_nota_fiscal": caminho,
            "caminho_pdf": "",  # DANFSe: Task 7
        }
        return _resp(status, data, inicio)

    def _rejeitada(self, status: int, corpo: dict[str, Any], inicio: float) -> FocusResponse:
        data = {"status": "erro_autorizacao", "erros": _erros(corpo, status)}
        return _resp(status, data, inicio)

    def _id_dps(self, payload: dict[str, Any]) -> str:
        return dps_id(
            payload["codigo_municipio_emissora"],
            "".join(c for c in str(payload["cnpj_prestador"]) if c.isdigit()),
            payload["serie_dps"],
            payload["numero_dps"],
        )

    def _por_chave(self, chave: str, inicio: float) -> FocusResponse | None:
        r = self._req("GET", f"/nfse/{chave}")
        if r.status_code != 200:
            return None
        return self._autorizada(chave, _corpo(r).get("nfseXmlGZipB64"), inicio)

    def _por_dps(self, id_dps: str, inicio: float) -> FocusResponse | None:
        """Resolve a DPS em nota; ``None`` se a Sefin não conhece essa DPS."""
        r = self._req("GET", f"/dps/{id_dps}")
        if r.status_code != 200:
            return None
        chave = str(_corpo(r).get("chaveAcesso") or "")
        if not chave:
            return None
        return self._por_chave(chave, inicio) or self._autorizada(chave, None, inicio)

    # ── operações públicas ──────────────────────────────────────────────────────

    def emit_nfse(self, ref: str, payload: dict[str, Any]) -> FocusResponse:
        """Emite a NFS-e: monta, valida (XSD), assina e envia a DPS.

        Args:
            ref: Referência de idempotência do documento (só para log).
            payload: Dicionário do ``ManausNfseBuilder``.

        Returns:
            ``FocusResponse``; 400 sem rede se os dados/XSD falham; 503 se a Sefin não
            respondeu e a DPS não virou nota.
        """
        inicio = time.monotonic()
        try:
            dps = montar_dps(payload, self.ambiente)
        except ValueError as exc:
            return _resp(400, _erro("DADOS", str(exc)), inicio)
        except KeyError as exc:
            return _resp(400, _erro("XSD", f"Campo obrigatório ausente: {exc.args[0]}."), inicio)
        problemas = dps.validate_xml()
        if problemas:
            return _resp(400, _erro("XSD", str(problemas[0])), inicio)

        xml = assinar(dps.to_xml().encode(), dps.infDPS.Id, self._cert, ALGORITMO_ASSINATURA)
        id_dps = dps.infDPS.Id
        try:
            r = self._req("POST", "/nfse", {"dpsXmlGZipB64": _compactar(xml)})
        except (requests.Timeout, requests.ConnectionError):
            logger.warning("Sefin sem resposta no envio ref=%s; consultando a DPS", ref)
            return self._adotar_ou_503(id_dps, inicio)

        corpo = _corpo(r)
        logger.info("Sefin emissão ref=%s status=%s", ref, r.status_code)
        if 200 <= r.status_code < 300:
            return self._autorizada(
                str(corpo.get("chaveAcesso") or ""),
                corpo.get("nfseXmlGZipB64"),
                inicio,
                r.status_code,
            )
        codigos = {e["codigo"] for e in _erros(corpo, r.status_code)}
        if r.status_code == 409 or codigos & CODIGOS_DUPLICIDADE:
            adotada = self._por_dps(id_dps, inicio)
            if adotada is not None:
                return adotada
        return self._rejeitada(r.status_code, corpo, inicio)

    def _adotar_ou_503(self, id_dps: str, inicio: float) -> FocusResponse:
        try:
            adotada = self._por_dps(id_dps, inicio)
        except (requests.Timeout, requests.ConnectionError):
            adotada = None
        if adotada is not None:
            return adotada
        return _resp(503, _erro("TIMEOUT", _MSG_TIMEOUT), inicio)

    def consult_nfse(self, ref: str) -> FocusResponse:
        """Consulta a NFS-e do documento ``ref`` (pela chave ou, sem ela, pelo Id da DPS)."""
        inicio = time.monotonic()
        doc = FiscalDocument.objects.get(ref=ref)
        try:
            if doc.key:
                achada = self._por_chave(doc.key, inicio)
            elif doc.payload_enviado:
                achada = self._por_dps(self._id_dps(doc.payload_enviado), inicio)
            else:
                achada = None
        except (requests.Timeout, requests.ConnectionError):
            return _resp(503, _erro("TIMEOUT", _MSG_TIMEOUT), inicio)
        if achada is not None:
            return achada
        return _resp(404, _erro("NAO_ENCONTRADA", "NFS-e não encontrada na Sefin."), inicio)

    def cancel_nfse(self, ref: str, justificativa: str) -> FocusResponse:
        """Registra o evento de cancelamento (e101101) da NFS-e do documento ``ref``."""
        inicio = time.monotonic()
        doc = FiscalDocument.objects.get(ref=ref)
        if not doc.key:
            return _resp(400, _erro("DADOS", "Documento sem chave de acesso."), inicio)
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
        data = {"status": "erro_cancelamento", "erros": _erros(_corpo(r), r.status_code)}
        return _resp(r.status_code, data, inicio)
