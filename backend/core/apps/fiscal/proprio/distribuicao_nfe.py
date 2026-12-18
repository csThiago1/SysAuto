"""Distribuição DF-e da NF-e (Ambiente Nacional) por CNPJ, com a regra do consumo indevido.

Depois de 137, de ``ultNSU >= maxNSU`` ou de 656, o CNPJ/ambiente só volta a consultar
depois de ``ESPERA_SEM_DOCUMENTOS``; 656 nunca mexe no ``ultNSU`` guardado.
"""
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

import requests
from django.db import OperationalError, transaction
from django.utils import timezone
from lxml import etree

from apps.fiscal.models import EstadoDistribuicao, FiscalConfigModel
from apps.fiscal.proprio.assinatura import NS_NFE
from apps.fiscal.proprio.certificado import CertificadoInvalido, certificado_do_emissor
from apps.fiscal.proprio.leitura_recebidas import DocumentoIlegivel, ler_doc_zip
from apps.fiscal.proprio.manifesto import guardar_xml, registrar_documento_nfe
from apps.fiscal.proprio.mtls import SessaoMtls
from apps.fiscal.proprio.sefaz_soap import (
    XSD_DIST,
    FalhaTransporte,
    chamar_soap,
    validar_xsd,
)

logger = logging.getLogger(__name__)

URL_DIST = {
    "homologacao": "https://hom1.nfe.fazenda.gov.br/NFeDistribuicaoDFe/NFeDistribuicaoDFe.asmx",
    "producao": "https://www1.nfe.fazenda.gov.br/NFeDistribuicaoDFe/NFeDistribuicaoDFe.asmx",
}
WSDL_DIST = "http://www.portalfiscal.inf.br/nfe/wsdl/NFeDistribuicaoDFe"
ACAO_DIST = "nfeDistDFeInteresse"
C_UF_AUTOR = "13"
TP_AMB = {"producao": "1", "homologacao": "2"}
ESPERA_SEM_DOCUMENTOS = timedelta(minutes=65)
MAX_PAGINAS = 20
LOCK_NAO_DISPONIVEL = "55P03"


@dataclass
class ResultadoSincronizacao:
    """Resultado de uma sincronização; ``pulado`` = não chamou a Receita."""

    cnpj: str
    servico: str
    novos: int
    cstat: str
    mensagem: str
    proxima_consulta_em: datetime | None
    pulado: bool


Consulta = Callable[
    [EstadoDistribuicao, requests.Session, ResultadoSincronizacao, datetime], None
]


def _filho(el: etree._Element, nome: str) -> etree._Element | None:
    return next(
        (c for c in el if isinstance(c.tag, str) and etree.QName(c).localname == nome), None
    )


def _texto(el: etree._Element, nome: str) -> str:
    filho = _filho(el, nome)
    return (filho.text or "").strip() if filho is not None else ""


def _pedido(cnpj: str, ambiente: str, ult_nsu: str) -> bytes:
    return (
        f'<distDFeInt xmlns="{NS_NFE}" versao="1.01"><tpAmb>{TP_AMB[ambiente]}</tpAmb>'
        f"<cUFAutor>{C_UF_AUTOR}</cUFAutor><CNPJ>{cnpj}</CNPJ>"
        f"<distNSU><ultNSU>{ult_nsu.zfill(15)}</ultNSU></distNSU></distDFeInt>"
    ).encode()


def sincronizar_nfe(
    config: FiscalConfigModel, session: requests.Session | None = None
) -> ResultadoSincronizacao:
    """Baixa da Receita as NF-e e eventos do CNPJ do emissor (ver ``sincronizar_servico``)."""
    return sincronizar_servico(config, session, "nfe", _consultar)


def sincronizar_servico(
    config: FiscalConfigModel,
    session: requests.Session | None,
    servico: str,
    consultar: Consulta,
) -> ResultadoSincronizacao:
    """Baixa da Receita os documentos do CNPJ do emissor e grava no manifesto.

    A linha de ``EstadoDistribuicao`` fica travada (``nowait``) durante toda a execução:
    uma segunda sincronização simultânea do mesmo CNPJ volta como pulada.

    Args:
        config: Emissor (CNPJ e ambiente).
        session: Sessão mTLS; sem ela, abre uma com o A1 do emissor e fecha no fim.
        servico: ``nfe`` ou ``nfse``: chave do ``EstadoDistribuicao``.
        consultar: Função que pagina a consulta, grava os documentos e atualiza o estado.

    Raises:
        CertificadoInvalido: sem A1 ativo e válido (só quando ``session`` é None).
        Exception: qualquer erro inesperado é relançado depois de gravar a espera
            (``proxima_consulta_em``), para não repetir a consulta antes da hora.
    """
    cnpj, ambiente = config.cnpj, config.environment
    chave_estado = {"cnpj": cnpj, "ambiente": ambiente, "servico": servico}
    EstadoDistribuicao.objects.get_or_create(**chave_estado)
    agora = timezone.now()
    try:
        return _sincronizar(config, session, chave_estado, agora, consultar)
    except CertificadoInvalido:
        raise  # a Receita não foi chamada: nada a esperar
    except Exception:
        # a transação voltou atrás; a espera é gravada à parte para não violar o 656
        try:
            EstadoDistribuicao.objects.filter(**chave_estado).update(
                proxima_consulta_em=agora + ESPERA_SEM_DOCUMENTOS
            )
        except Exception as exc:  # noqa: BLE001 - melhor esforço, o erro original sobe
            logger.error("Distribuição: espera não gravada (%s)", type(exc).__name__)
        raise


def _lock_ocupado(exc: OperationalError) -> bool:
    causa = exc.__cause__
    codigo = getattr(causa, "sqlstate", None) or getattr(causa, "pgcode", None)
    return codigo == LOCK_NAO_DISPONIVEL


def _sincronizar(
    config: FiscalConfigModel,
    session: requests.Session | None,
    chave_estado: dict[str, str],
    agora: datetime,
    consultar: Consulta,
) -> ResultadoSincronizacao:
    resultado = ResultadoSincronizacao(
        config.cnpj, chave_estado["servico"], 0, "", "", None, False
    )
    with transaction.atomic():
        try:
            with transaction.atomic():  # savepoint: o erro do nowait não aborta a transação
                estado = EstadoDistribuicao.objects.select_for_update(nowait=True).get(
                    **chave_estado
                )
        except OperationalError as exc:
            if not _lock_ocupado(exc):
                raise
            resultado.pulado, resultado.mensagem = True, "Sincronização em andamento."
            return resultado
        resultado.proxima_consulta_em = estado.proxima_consulta_em
        if estado.proxima_consulta_em and estado.proxima_consulta_em > agora:
            hora = timezone.localtime(estado.proxima_consulta_em).strftime("%H:%M")
            resultado.pulado, resultado.mensagem = True, f"Aguardando a Receita até {hora}."
            return resultado
        mtls = SessaoMtls(certificado_do_emissor(config)) if session is None else None
        try:
            consultar(estado, mtls.session if mtls else session, resultado, agora)
        except FalhaTransporte as exc:
            resultado.mensagem = str(exc)
        finally:
            if mtls is not None:
                mtls.close()
        estado.ultima_consulta_em = agora
        estado.save()
        resultado.proxima_consulta_em = estado.proxima_consulta_em
    return resultado


def _consultar(
    estado: EstadoDistribuicao,
    session: requests.Session,
    resultado: ResultadoSincronizacao,
    agora: datetime,
) -> None:
    """Pede páginas até alcançar o maxNSU, um código de espera ou ``MAX_PAGINAS``."""
    for _ in range(MAX_PAGINAS):
        corpo = _pedido(estado.cnpj, estado.ambiente, estado.ult_nsu)
        if validar_xsd(corpo, XSD_DIST):
            resultado.mensagem = "Pedido de distribuição inválido; confira o CNPJ do emissor."
            logger.error("distDFeInt fora do XSD (%s)", estado.ambiente)
            return
        ret = chamar_soap(
            session, URL_DIST[estado.ambiente], ACAO_DIST, WSDL_DIST, corpo, envolver_em=ACAO_DIST
        )
        cstat, motivo = _texto(ret, "cStat"), _texto(ret, "xMotivo")
        estado.ultimo_cstat, estado.ultima_mensagem = cstat[:10], motivo[:255]
        resultado.cstat, resultado.mensagem = cstat, motivo
        if cstat != "138":
            # 137 sem documentos, 656 consumo indevido (ultNSU vem zerado: não é usado) ou
            # rejeição: espera antes de pedir de novo
            estado.proxima_consulta_em = agora + ESPERA_SEM_DOCUMENTOS
            if cstat in ("137", "656"):
                return
            logger.warning("Distribuição NF-e devolveu cStat %s (%s)", cstat, estado.ambiente)
            return
        lote = _filho(ret, "loteDistDFeInt")
        for doc in lote if lote is not None else ():
            if not isinstance(doc.tag, str):
                continue
            nsu = doc.get("NSU", "")
            try:
                tipo, xml = ler_doc_zip(doc.get("schema", ""), doc.text or "")
            except DocumentoIlegivel:
                logger.warning("Distribuição NF-e: docZip ilegível ignorado (NSU %s)", nsu)
                continue
            try:
                with transaction.atomic():
                    doc_ok = registrar_documento_nfe(
                        estado.cnpj, estado.ambiente, nsu, tipo, xml
                    )
            except Exception as exc:  # noqa: BLE001 - um documento não trava o CNPJ
                # o NSU avança mesmo assim; o XML bruto fica guardado para reprocessar
                logger.error(
                    "Distribuição NF-e: falha ao gravar o NSU %s (%s)", nsu, type(exc).__name__
                )
                _guardar_falha(estado, nsu, xml)
                continue
            if doc_ok is not None:
                resultado.novos += 1
        ult = (_texto(ret, "ultNSU") or estado.ult_nsu).zfill(15)
        maximo = (_texto(ret, "maxNSU") or estado.max_nsu).zfill(15)
        avancou = ult != estado.ult_nsu
        estado.ult_nsu, estado.max_nsu = ult, maximo
        if int(ult) >= int(maximo) or not avancou:  # sem avanço: não repete o mesmo NSU
            estado.proxima_consulta_em = agora + ESPERA_SEM_DOCUMENTOS
            return


def _guardar_falha(estado: EstadoDistribuicao, nsu: str, xml: bytes) -> None:
    """Guarda o XML bruto de um documento que não pôde ser gravado (melhor esforço)."""
    caminho = f"fiscal-proprio/recebidas/falhas/{estado.ambiente}/{estado.cnpj}-{nsu}.xml"
    try:
        guardar_xml(caminho, xml)
    except Exception as exc:  # noqa: BLE001 - melhor esforço
        logger.error(
            "Distribuição: XML do NSU %s não guardado (%s)", nsu, type(exc).__name__
        )
