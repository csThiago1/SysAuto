"""Distribuição DF-e da NF-e (Ambiente Nacional) por CNPJ, com a regra do consumo indevido.

Depois de 137, de ``ultNSU >= maxNSU`` ou de 656, o CNPJ/ambiente só volta a consultar
depois de ``ESPERA_SEM_DOCUMENTOS``; 656 nunca mexe no ``ultNSU`` guardado.
"""
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

import requests
from django.db import OperationalError, transaction
from django.utils import timezone
from lxml import etree

from apps.fiscal.models import EstadoDistribuicao, FiscalConfigModel
from apps.fiscal.proprio.assinatura import NS_NFE
from apps.fiscal.proprio.certificado import certificado_do_emissor
from apps.fiscal.proprio.leitura_recebidas import DocumentoIlegivel, ler_doc_zip
from apps.fiscal.proprio.manifesto import registrar_documento_nfe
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
    """Baixa da Receita as NF-e e eventos do CNPJ do emissor e grava no manifesto.

    A linha de ``EstadoDistribuicao`` fica travada (``nowait``) durante toda a execução:
    uma segunda sincronização simultânea do mesmo CNPJ volta como pulada.

    Args:
        config: Emissor (CNPJ e ambiente).
        session: Sessão mTLS; sem ela, abre uma com o A1 do emissor e fecha no fim.

    Raises:
        CertificadoInvalido: sem A1 ativo e válido (só quando ``session`` é None).
    """
    cnpj, ambiente = config.cnpj, config.environment
    chave_estado = {"cnpj": cnpj, "ambiente": ambiente, "servico": "nfe"}
    resultado = ResultadoSincronizacao(cnpj, "nfe", 0, "", "", None, False)
    EstadoDistribuicao.objects.get_or_create(**chave_estado)
    with transaction.atomic():
        try:
            with transaction.atomic():  # savepoint: o erro do nowait não aborta a transação
                estado = EstadoDistribuicao.objects.select_for_update(nowait=True).get(
                    **chave_estado
                )
        except OperationalError:
            resultado.pulado, resultado.mensagem = True, "Sincronização em andamento."
            return resultado
        agora = timezone.now()
        resultado.proxima_consulta_em = estado.proxima_consulta_em
        if estado.proxima_consulta_em and estado.proxima_consulta_em > agora:
            hora = timezone.localtime(estado.proxima_consulta_em).strftime("%H:%M")
            resultado.pulado, resultado.mensagem = True, f"Aguardando a Receita até {hora}."
            return resultado
        mtls = SessaoMtls(certificado_do_emissor(config)) if session is None else None
        try:
            _consultar(estado, mtls.session if mtls else session, resultado, agora)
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
        if cstat in ("137", "656"):  # 656: consumo indevido; o ultNSU devolvido vem zerado
            estado.proxima_consulta_em = agora + ESPERA_SEM_DOCUMENTOS
            return
        if cstat != "138":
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
            if registrar_documento_nfe(estado.cnpj, estado.ambiente, nsu, tipo, xml) is not None:
                resultado.novos += 1
        ult, maximo = _texto(ret, "ultNSU").zfill(15), _texto(ret, "maxNSU").zfill(15)
        estado.ult_nsu, estado.max_nsu = ult, maximo
        if int(ult) >= int(maximo):
            estado.proxima_consulta_em = agora + ESPERA_SEM_DOCUMENTOS
            return
