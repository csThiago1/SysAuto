"""Manifestação do destinatário da NF-e (Recepção de Evento do Ambiente Nacional).

Ciência (210210) pode ser automática; confirmação, desconhecimento e operação não
realizada só por pedido de uma pessoa. O evento é assinado com o A1 da empresa.
"""
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests
from django.db import transaction
from django.utils import timezone
from lxml import etree

from apps.authentication.models import GlobalUser
from apps.fiscal.exceptions import FiscalValidationError
from apps.fiscal.models import EventoNotaRecebida, FiscalConfigModel, NotaRecebida
from apps.fiscal.proprio.assinatura import NS_NFE, assinar
from apps.fiscal.proprio.certificado import certificado_do_emissor
from apps.fiscal.proprio.manifesto import guardar_xml
from apps.fiscal.proprio.mtls import SessaoMtls
from apps.fiscal.proprio.nfse_nacional import _mascarar
from apps.fiscal.proprio.sefaz_soap import (
    XSD_ENV_EVENTO,
    FalhaTransporte,
    chamar_soap,
    validar_xsd,
)

logger = logging.getLogger(__name__)

URL_EVENTO = {
    "homologacao": "https://hom1.nfe.fazenda.gov.br/NFeRecepcaoEvento4/NFeRecepcaoEvento4.asmx",
    "producao": "https://www.nfe.fazenda.gov.br/NFeRecepcaoEvento4/NFeRecepcaoEvento4.asmx",
}
WSDL_EVENTO = "http://www.portalfiscal.inf.br/nfe/wsdl/NFeRecepcaoEvento4"
ACAO_EVENTO = "nfeRecepcaoEvento"
C_ORGAO_AN = "91"
TP_AMB = {"producao": "1", "homologacao": "2"}
MAX_POR_LOTE = 20
EVENTOS = {
    "ciencia": ("210210", "Ciencia da Operacao"),
    "confirmacao": ("210200", "Confirmacao da Operacao"),
    "desconhecimento": ("210220", "Desconhecimento da Operacao"),
    "nao_realizada": ("210240", "Operacao nao Realizada"),
}
_M = NotaRecebida.Manifestacao
MANIFESTACAO_DO_EVENTO = {
    "ciencia": _M.CIENCIA,
    "confirmacao": _M.CONFIRMADA,
    "desconhecimento": _M.DESCONHECIDA,
    "nao_realizada": _M.NAO_REALIZADA,
}
CONCLUSIVAS = (_M.CONFIRMADA, _M.DESCONHECIDA, _M.NAO_REALIZADA)
_MANAUS = ZoneInfo("America/Manaus")


class ManifestacaoRecusada(FiscalValidationError):
    """Pedido recusado antes de chamar a SEFAZ; a mensagem já está pronta para o usuário."""


@dataclass
class ResultadoManifestacao:
    """Resultado da manifestação de uma nota."""

    chave: str
    evento: str
    ok: bool
    cstat: str
    mensagem: str
    protocolo: str


def _el(pai: etree._Element, nome: str, texto: str | None = None, **attrs: str):
    el = etree.SubElement(pai, f"{{{NS_NFE}}}{nome}", **attrs)
    if texto is not None:
        el.text = texto
    return el


def _validar(
    config: FiscalConfigModel,
    notas: list[NotaRecebida],
    evento: str,
    usuario: GlobalUser | None,
    justificativa: str,
) -> None:
    if evento not in EVENTOS:
        raise ManifestacaoRecusada("Evento de manifestação desconhecido.")
    conclusivo = evento != "ciencia"
    if conclusivo and usuario is None:
        raise ManifestacaoRecusada(
            "Confirmação, desconhecimento e operação não realizada só podem ser feitos "
            "por uma pessoa."
        )
    if evento == "nao_realizada" and not 15 <= len(justificativa) <= 255:
        raise ManifestacaoRecusada("A justificativa deve ter de 15 a 255 caracteres.")
    if not notas:
        raise ManifestacaoRecusada("Nenhuma nota selecionada.")
    if len(notas) > MAX_POR_LOTE:
        raise ManifestacaoRecusada(f"No máximo {MAX_POR_LOTE} notas por vez.")
    for n in notas:
        if n.tipo != NotaRecebida.Tipo.NFE:
            raise ManifestacaoRecusada("Só NF-e aceita manifestação do destinatário.")
        if n.empresa_cnpj != config.cnpj or n.ambiente != config.environment:
            raise ManifestacaoRecusada("A nota pertence a outra empresa ou outro ambiente.")
        if conclusivo and n.situacao in (
            NotaRecebida.Situacao.CANCELADA,
            NotaRecebida.Situacao.DENEGADA,
        ):
            raise ManifestacaoRecusada("Nota cancelada ou denegada não aceita manifestação.")
        if n.manifestacao in CONCLUSIVAS or (n.manifestacao != _M.SEM and not conclusivo):
            raise ManifestacaoRecusada("A nota já tem manifestação registrada.")


def _montar_lote(
    config: FiscalConfigModel, notas: list[NotaRecebida], evento: str, justificativa: str, cert
) -> bytes:
    tp, descricao = EVENTOS[evento]
    agora = timezone.now().astimezone(_MANAUS).isoformat(timespec="seconds")
    raiz = etree.Element(f"{{{NS_NFE}}}envEvento", versao="1.00", nsmap={None: NS_NFE})
    _el(raiz, "idLote", str(time.time_ns() % 10**15).zfill(15))
    for n in notas:
        ev = _el(raiz, "evento", versao="1.00")
        inf = _el(ev, "infEvento", Id=f"ID{tp}{n.chave}01")
        _el(inf, "cOrgao", C_ORGAO_AN)
        _el(inf, "tpAmb", TP_AMB[config.environment])
        _el(inf, "CNPJ", config.cnpj)
        _el(inf, "chNFe", n.chave)
        _el(inf, "dhEvento", agora)
        _el(inf, "tpEvento", tp)
        _el(inf, "nSeqEvento", "1")
        _el(inf, "verEvento", "1.00")
        det = _el(inf, "detEvento", versao="1.00")
        _el(det, "descEvento", descricao)
        if evento == "nao_realizada":
            _el(det, "xJust", justificativa)
    xml = etree.tostring(raiz)
    for n in notas:
        xml = assinar(xml, f"ID{tp}{n.chave}01", cert, "sha1", "inclusiva")
    return xml


def _filho(el: etree._Element, nome: str) -> etree._Element | None:
    return next(
        (c for c in el if isinstance(c.tag, str) and etree.QName(c).localname == nome), None
    )


def _texto(el: etree._Element | None, nome: str) -> str:
    filho = _filho(el, nome) if el is not None else None
    return (filho.text or "").strip() if filho is not None else ""


def _dh_registro(inf: etree._Element | None) -> datetime | None:
    try:
        return datetime.fromisoformat(_texto(inf, "dhRegEvento"))
    except ValueError:
        return None


def _gravar(
    nota: NotaRecebida,
    evento: str,
    protocolo: str,
    usuario: GlobalUser | None,
    justificativa: str,
    proc_xml: bytes | None,
    dh_evento: datetime | None = None,
) -> None:
    tp, descricao = EVENTOS[evento]
    agora = timezone.now()
    with transaction.atomic():
        nota = NotaRecebida.objects.select_for_update().get(pk=nota.pk)
        # ciência que chega depois de uma conclusiva não a desfaz
        if not (evento == "ciencia" and nota.manifestacao in CONCLUSIVAS):
            nota.manifestacao = MANIFESTACAO_DO_EVENTO[evento]
            nota.manifestacao_em = agora
            if protocolo:
                nota.manifestacao_protocolo = protocolo
            nota.manifestacao_justificativa = justificativa if evento == "nao_realizada" else ""
            nota.manifestacao_por = usuario
            nota.save()
            if evento in ("desconhecimento", "nao_realizada"):
                from apps.accounts_payable.da_nota import cancelar_contas_da_nota

                cancelar_contas_da_nota(nota, f"NF-e: {descricao}")
        if proc_xml is None:
            return
        caminho = guardar_xml(
            f"fiscal-proprio/recebidas/{nota.ambiente}/{nota.chave}-{tp}.xml", proc_xml
        )
        EventoNotaRecebida.objects.update_or_create(
            chave=nota.chave,
            ambiente=nota.ambiente,
            tp_evento=tp,
            n_seq=1,
            defaults={
                "nota": nota,
                "descricao": descricao,
                "dh_evento": dh_evento or agora,
                "protocolo": protocolo,
                "cnpj_autor": nota.empresa_cnpj,
                "origem": "manifestacao",
                "caminho_xml": caminho,
            },
        )


def _proc_evento(evento_el: etree._Element, ret_evento: etree._Element) -> bytes:
    proc = etree.Element(f"{{{NS_NFE}}}procEventoNFe", versao="1.00", nsmap={None: NS_NFE})
    proc.append(evento_el)
    proc.append(ret_evento)
    return etree.tostring(proc, encoding="UTF-8", xml_declaration=True)


def manifestar(
    config: FiscalConfigModel,
    notas: list[NotaRecebida],
    evento: str,
    *,
    usuario: GlobalUser | None,
    justificativa: str = "",
    session: requests.Session | None = None,
) -> list[ResultadoManifestacao]:
    """Envia a manifestação do destinatário de até 20 notas num único lote.

    Args:
        config: Emissor (CNPJ e ambiente) da empresa destinatária.
        notas: NF-e recebidas desse CNPJ/ambiente.
        evento: ``ciencia``, ``confirmacao``, ``desconhecimento`` ou ``nao_realizada``.
        usuario: Quem pediu; ``None`` só vale para a ciência automática.
        justificativa: Obrigatória (15 a 255) na operação não realizada.
        session: Sessão mTLS; sem ela, abre uma com o A1 do emissor e fecha no fim.

    Returns:
        Um resultado por nota, na ordem recebida.

    Raises:
        ManifestacaoRecusada: pedido inválido (nada foi enviado).
        CertificadoInvalido: sem A1 ativo e válido.
    """
    justificativa = justificativa.strip()
    _validar(config, notas, evento, usuario, justificativa)
    tp = EVENTOS[evento][0]
    cert = certificado_do_emissor(config)
    corpo = _montar_lote(config, notas, evento, justificativa, cert)
    erros = validar_xsd(corpo, XSD_ENV_EVENTO)
    if erros:
        logger.error("XSD recusou evento tp=%s", tp)
        raise ManifestacaoRecusada(f"Evento inválido: {_mascarar(erros[0])}")

    def falha(msg: str, cstat: str = "") -> list[ResultadoManifestacao]:
        if evento == "ciencia":  # a automática não repete a cada hora
            NotaRecebida.objects.filter(
                pk__in=[n.pk for n in notas], manifestacao=_M.SEM
            ).update(manifestacao_em=timezone.now())
        return [ResultadoManifestacao(n.chave, evento, False, cstat, msg, "") for n in notas]

    mtls = SessaoMtls(cert) if session is None else None
    try:
        ret = chamar_soap(
            mtls.session if mtls else session,
            URL_EVENTO[config.environment],
            ACAO_EVENTO,
            WSDL_EVENTO,
            corpo,
            envolver_em=None,
        )
    except FalhaTransporte as exc:
        return falha(str(exc))
    finally:
        if mtls is not None:
            mtls.close()

    cstat_lote = _texto(ret, "cStat")
    if cstat_lote != "128":
        return falha(_mascarar(_texto(ret, "xMotivo")) or "Lote recusado.", cstat_lote)
    enviados = {
        _texto(_filho(e, "infEvento"), "chNFe"): e
        for e in etree.fromstring(corpo)
        if isinstance(e.tag, str) and etree.QName(e).localname == "evento"
    }
    retornos = {
        _texto(_filho(r, "infEvento"), "chNFe"): r
        for r in ret
        if isinstance(r.tag, str) and etree.QName(r).localname == "retEvento"
    }
    resultados = []
    for nota in notas:
        ret_ev = retornos.get(nota.chave)
        inf = _filho(ret_ev, "infEvento") if ret_ev is not None else None
        cstat, motivo, nprot = _texto(inf, "cStat"), _texto(inf, "xMotivo"), _texto(inf, "nProt")
        if cstat in ("135", "136"):
            _gravar(
                nota, evento, nprot, usuario, justificativa,
                _proc_evento(enviados[nota.chave], ret_ev), _dh_registro(inf),
            )
            resultados.append(ResultadoManifestacao(nota.chave, evento, True, cstat, motivo, nprot))
        elif cstat == "573":  # duplicidade: o evento já estava registrado
            _gravar(nota, evento, "", usuario, justificativa, None)
            resultados.append(ResultadoManifestacao(nota.chave, evento, True, cstat, motivo, ""))
        else:
            if evento == "ciencia":
                NotaRecebida.objects.filter(pk=nota.pk, manifestacao=_M.SEM).update(
                    manifestacao_em=timezone.now()
                )
            msg = _mascarar(motivo) or "A SEFAZ não devolveu o resultado desta nota."
            logger.warning("Manifestação %s recusada: cStat %s", tp, cstat or "?")
            resultados.append(ResultadoManifestacao(nota.chave, evento, False, cstat, msg, ""))
    return resultados


def ciencia_automatica(
    config: FiscalConfigModel, session: requests.Session | None = None
) -> int:
    """Dá ciência da operação nas NF-e do CNPJ que ainda só têm o resumo.

    Returns:
        Quantas notas ficaram com a ciência registrada.
    """
    pendentes = list(
        NotaRecebida.objects.filter(
            tipo=NotaRecebida.Tipo.NFE,
            empresa_cnpj=config.cnpj,
            ambiente=config.environment,
            manifestacao=_M.SEM,
            situacao=NotaRecebida.Situacao.AUTORIZADA,
            xml_completo=False,
        )
        .exclude(manifestacao_em__gt=timezone.now() - timedelta(hours=24))
        .order_by("pk")
    )
    if not pendentes:
        return 0
    mtls = SessaoMtls(certificado_do_emissor(config)) if session is None else None
    ok = 0
    try:
        for i in range(0, len(pendentes), MAX_POR_LOTE):
            lote = pendentes[i : i + MAX_POR_LOTE]
            resultados = manifestar(
                config, lote, "ciencia", usuario=None, session=mtls.session if mtls else session
            )
            ok += sum(r.ok for r in resultados)
    finally:
        if mtls is not None:
            mtls.close()
    return ok
