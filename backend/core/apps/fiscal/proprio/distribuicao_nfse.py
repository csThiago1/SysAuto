"""Distribuição das NFS-e recebidas e emitidas pelo ADN (Ambiente de Dados Nacional).

Mesmo estado, trava e espera da NF-e (``distribuicao_nfe``). As emitidas fora do ERP entram
como histórico em ``FiscalDocument`` (``importada=True``).
"""
import logging
from datetime import datetime
from typing import Any

import requests
from django.db import transaction

from apps.fiscal.models import EstadoDistribuicao, FiscalConfigModel
from apps.fiscal.proprio.distribuicao_nfe import (
    ESPERA_SEM_DOCUMENTOS,
    MAX_PAGINAS,
    ResultadoSincronizacao,
    _guardar_falha,
    sincronizar_servico,
)
from apps.fiscal.proprio.manifesto import registrar_documento_nfse
from apps.fiscal.proprio.nfse_nacional import (
    _ERROS_DESCOMPACTAR,
    TIMEOUT,
    _descompactar,
    _mascarar,
)
from apps.fiscal.proprio.sefaz_soap import FalhaTransporte

logger = logging.getLogger(__name__)

# produção: a confirmar na 1ª consulta real (homologação verificada em 18/12/2026)
URL_ADN_CONTRIBUINTES = {
    "homologacao": "https://adn.producaorestrita.nfse.gov.br/contribuintes",
    "producao": "https://adn.nfse.gov.br/contribuintes",
}
SEM_DOCUMENTOS = "NENHUM_DOCUMENTO_LOCALIZADO"
CODIGO_SEM_DOCUMENTO = "E2220"


def sincronizar_nfse(
    config: FiscalConfigModel, session: requests.Session | None = None
) -> ResultadoSincronizacao:
    """Baixa do ADN as NFS-e recebidas e emitidas e os eventos do CNPJ do emissor.

    Args:
        config: Emissor (CNPJ e ambiente).
        session: Sessão mTLS; sem ela, abre uma com o A1 do emissor e fecha no fim.

    Raises:
        CertificadoInvalido: sem A1 ativo e válido (só quando ``session`` é None).
    """
    return sincronizar_servico(config, session, "nfse", _consultar)


def _pagina(session: requests.Session, estado: EstadoDistribuicao) -> dict[str, Any]:
    url = f"{URL_ADN_CONTRIBUINTES[estado.ambiente]}/DFe/{int(estado.ult_nsu)}"
    try:
        r = session.get(
            url, params={"cnpjConsulta": estado.cnpj, "lote": "true"}, timeout=TIMEOUT
        )
    except requests.Timeout:
        raise FalhaTransporte("O ADN não respondeu a tempo; tente de novo.") from None
    except requests.RequestException:
        raise FalhaTransporte("Não foi possível conectar ao ADN; tente de novo.") from None
    if r.status_code not in (200, 404):
        logger.warning("ADN devolveu HTTP %s na distribuição", r.status_code)
        raise FalhaTransporte(f"O ADN devolveu HTTP {r.status_code}; tente de novo.")
    try:
        corpo = r.json()
    except ValueError:
        raise FalhaTransporte("Resposta ilegível do ADN.") from None
    if not isinstance(corpo, dict) or not (
        _sem_documentos(corpo) or "LoteDFe" in corpo or corpo.get("Erros")
    ):
        # 404 de gateway ou `{}`: sem o sinal do ADN não é "nenhum documento"
        raise FalhaTransporte("Resposta ilegível do ADN; tente de novo.")
    return corpo


def _sem_documentos(corpo: dict[str, Any]) -> bool:
    erros = [e for e in corpo.get("Erros") or [] if isinstance(e, dict)]
    return corpo.get("StatusProcessamento") == SEM_DOCUMENTOS or any(
        e.get("Codigo") == CODIGO_SEM_DOCUMENTO for e in erros
    )


def _consultar(
    estado: EstadoDistribuicao,
    session: requests.Session,
    resultado: ResultadoSincronizacao,
    agora: datetime,
) -> None:
    """Pede páginas até não haver NSU novo, um erro ou ``MAX_PAGINAS``."""
    for _ in range(MAX_PAGINAS):
        corpo = _pagina(session, estado)
        erros = [e for e in corpo.get("Erros") or [] if isinstance(e, dict)]
        sem_docs = _sem_documentos(corpo)
        cstat = CODIGO_SEM_DOCUMENTO if sem_docs else "200"
        resultado.cstat = estado.ultimo_cstat = cstat
        if erros and not all(e.get("Codigo") == CODIGO_SEM_DOCUMENTO for e in erros):
            estado.proxima_consulta_em = agora + ESPERA_SEM_DOCUMENTOS
            texto = _mascarar("; ".join(str(e.get("Descricao") or e.get("Codigo")) for e in erros))
            resultado.mensagem = estado.ultima_mensagem = texto[:255]
            logger.warning("ADN devolveu erro na distribuição (%s)", estado.ambiente)
            return
        lote = corpo.get("LoteDFe") or []
        ult = int(estado.ult_nsu)
        docs = sorted(
            (d for d in lote if isinstance(d, dict) and int(d.get("NSU") or 0) > ult),
            key=lambda d: int(d["NSU"]),
        )
        if not docs:  # E2220, NENHUM_DOCUMENTO_LOCALIZADO ou só repetidos
            resultado.mensagem = estado.ultima_mensagem = "Nenhum documento novo."
            estado.proxima_consulta_em = agora + ESPERA_SEM_DOCUMENTOS
            return
        for doc in docs:
            nsu = f"{int(doc['NSU']):015d}"
            _registrar(estado, resultado, nsu, doc)
            estado.ult_nsu = nsu  # avança mesmo se o documento falhou
        resultado.mensagem = estado.ultima_mensagem = "Documento(s) localizado(s)."


def _registrar(
    estado: EstadoDistribuicao, resultado: ResultadoSincronizacao, nsu: str, doc: dict[str, Any]
) -> None:
    try:
        xml = _descompactar(str(doc.get("ArquivoXml") or ""))
    except _ERROS_DESCOMPACTAR:
        logger.warning("Distribuição NFS-e: ArquivoXml ilegível ignorado (NSU %s)", nsu)
        return
    try:
        with transaction.atomic():
            ok = registrar_documento_nfse(
                estado.cnpj, estado.ambiente, nsu, str(doc.get("TipoDocumento") or ""), xml
            )
    except Exception as exc:  # noqa: BLE001 - um documento não trava o CNPJ
        logger.error(
            "Distribuição NFS-e: falha ao gravar o NSU %s (%s)", nsu, type(exc).__name__
        )
        _guardar_falha(estado, nsu, xml)
        return
    if ok is not None:
        resultado.novos += 1
