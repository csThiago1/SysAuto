"""Persistência do que a Receita distribui: notas recebidas, eventos e NFS-e emitidas."""
import logging
from typing import TYPE_CHECKING

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.utils import timezone

from apps.fiscal.models import (
    EventoNotaRecebida,
    FiscalConfigModel,
    FiscalDocument,
    FiscalDocumentItem,
    NFeEntrada,
    NFeEntradaItem,
    NotaRecebida,
)
from apps.fiscal.proprio.danfse import regravar_danfse
from apps.fiscal.proprio.leitura_recebidas import (
    DadosEvento,
    DadosEventoNFSe,
    DadosNFe,
    DadosNFSe,
    DocumentoIlegivel,
    ler_evento_nfe,
    ler_evento_nfse,
    ler_nfse,
    ler_proc_nfe,
    ler_res_nfe,
)

if TYPE_CHECKING:
    from apps.fiscal.proprio.distribuicao_nfe import ResultadoSincronizacao

logger = logging.getLogger(__name__)

EVENTO_CANCELAMENTO = "110111"
CANCELADA = NotaRecebida.Situacao.CANCELADA
DENEGADA = NotaRecebida.Situacao.DENEGADA
OBS_CANCELADA = "NF-e cancelada pelo emitente; não gera estoque."


def _entrada_cancelada(nota: NotaRecebida) -> None:
    """Marca a entrada ligada à nota cancelada para não virar estoque/conta a pagar."""
    entrada = nota.nfe_entrada
    if entrada is None:
        return
    if entrada.estoque_gerado:
        logger.warning(
            "Manifesto: NF-e cancelada depois de gerar estoque (entrada #%s); reversão manual",
            entrada.pk,
        )
        return
    if OBS_CANCELADA not in entrada.observacoes:
        entrada.observacoes = f"{entrada.observacoes}\n{OBS_CANCELADA}".strip()
        entrada.save(update_fields=["observacoes", "updated_at"])


def guardar_xml(caminho: str, xml: bytes) -> str:
    """Grava ``xml`` em ``caminho`` no ``default_storage`` (substitui se já existe)."""
    if default_storage.exists(caminho):
        default_storage.delete(caminho)
    return default_storage.save(caminho, ContentFile(xml))


def registrar_documento_nfe(
    empresa_cnpj: str, ambiente: str, nsu: str, tipo: str, xml: bytes
) -> NotaRecebida | EventoNotaRecebida | None:
    """Grava um documento da distribuição; idempotente (o mesmo NSU pode vir de novo).

    Args:
        empresa_cnpj: CNPJ do grupo que consultou (destinatário/interessado).
        ambiente: ``homologacao`` ou ``producao``.
        nsu: NSU do documento (só para log e rastreio).
        tipo: ``resNFe``, ``procNFe``, ``resEvento``, ``procEvento`` ou ``desconhecido``.
        xml: XML já descompactado.

    Returns:
        A nota ou o evento gravado; ``None`` para documento ilegível ou desconhecido.
    """
    try:
        if tipo in ("resNFe", "procNFe"):
            dados = ler_res_nfe(xml) if tipo == "resNFe" else ler_proc_nfe(xml)
            return _registrar_nota(empresa_cnpj, ambiente, nsu, dados, xml)
        if tipo in ("resEvento", "procEvento"):
            xml_proc = xml if tipo == "procEvento" else None
            return _registrar_evento(ambiente, ler_evento_nfe(xml), xml_proc)
    except DocumentoIlegivel:
        logger.warning("Distribuição NF-e: documento ilegível ignorado (NSU %s, %s)", nsu, tipo)
        return None
    logger.info("Distribuição NF-e: documento de tipo desconhecido ignorado (NSU %s)", nsu)
    return None


_SITUACAO_EVENTO_NFSE = {
    "cancelamento": NotaRecebida.Situacao.CANCELADA,
    "substituicao": NotaRecebida.Situacao.SUBSTITUIDA,
}


@transaction.atomic
def registrar_documento_nfse(
    empresa_cnpj: str, ambiente: str, nsu: str, tipo_documento: str, xml: bytes
) -> NotaRecebida | EventoNotaRecebida | FiscalDocument | None:
    """Grava a NFS-e recebida ou emitida pela empresa, ou o evento de uma nota registrada.

    Args:
        empresa_cnpj: CNPJ do grupo que consultou.
        ambiente: ``homologacao`` ou ``producao``.
        nsu: NSU do ADN (rastreio).
        tipo_documento: ``NFSE`` ou ``EVENTO``.
        xml: XML já descompactado.

    Returns:
        A nota ou o evento gravado; ``None`` quando a nota não é da empresa ou já é do ERP,
        é evento de nota desconhecida, tipo desconhecido ou XML ilegível.
    """
    try:
        if tipo_documento == "NFSE":
            dados = ler_nfse(xml)
            # emit pode ser o tomador (tpEmit=2): aí a nota é recebida, não receita
            if dados.prestador_cnpj == empresa_cnpj != dados.tomador_cnpj:
                return _registrar_nfse_emitida(ambiente, dados, xml)
            return _registrar_nfse(empresa_cnpj, ambiente, nsu, dados, xml)
        if tipo_documento == "EVENTO":
            evento = ler_evento_nfse(xml)
            # nota entre empresas do grupo está nos dois lados
            emitida = _cancelar_nfse_emitida(ambiente, evento)
            return _registrar_evento_nfse(ambiente, evento, xml) or emitida
    except DocumentoIlegivel:
        logger.warning("Distribuição NFS-e: documento ilegível ignorado (NSU %s)", nsu)
        return None
    logger.info("Distribuição NFS-e: tipo desconhecido ignorado (NSU %s)", nsu)
    return None


def _registrar_nfse_emitida(
    ambiente: str, dados: DadosNFSe, xml: bytes
) -> FiscalDocument | None:
    """Guarda como histórico a NFS-e que a empresa emitiu fora do ERP; não gera financeiro."""
    docs = FiscalDocument.objects.filter(document_type="nfse", environment=ambiente)
    existente = docs.filter(key=dados.chave).first()
    if existente is not None:
        if not existente.itens.exists():  # emitida pelo ERP: o resumo tira o ISS do item
            _criar_item_nfse(existente, dados)
        return None
    # Pendente do ERP com a mesma DPS: quem completa é a consulta
    if docs.filter(
        status="pending",
        config__cnpj=dados.prestador_cnpj,
        payload_enviado__serie_dps=dados.serie_dps,
        payload_enviado__numero_dps=dados.numero_dps,
    ).exists():
        return None
    doc = FiscalDocument.objects.create(
        document_type="nfse",
        environment=ambiente,
        status=FiscalDocument.Status.AUTHORIZED,
        importada=True,
        manual_reason="Emitida fora do ERP; importada da Receita.",
        key=dados.chave,
        number=dados.numero[:20],
        series=dados.serie_dps[:5],
        total_value=dados.valor_total,
        destinatario_nome=dados.tomador_nome[:200],
        authorized_at=dados.autorizada_em or dados.data_emissao,
        caminho_xml=guardar_xml(
            f"fiscal-proprio/{dados.prestador_cnpj}/nfse/{dados.chave}.xml", xml
        ),
    )
    _criar_item_nfse(doc, dados)
    if dados.data_emissao:
        # lista, resumo e painel fiscais usam created_at como data de emissão
        FiscalDocument.objects.filter(pk=doc.pk).update(created_at=dados.data_emissao)
    if dados.chave_substituida:
        docs.filter(key=dados.chave_substituida).update(substituida_por=doc)
    return doc


def _criar_item_nfse(doc: FiscalDocument, dados: DadosNFSe) -> None:
    FiscalDocumentItem.objects.create(
        document=doc,
        numero_item=1,
        descricao=dados.descricao[:500],
        valor_unitario=dados.valor_total,
        valor_total=dados.valor_total,
        valor_iss=dados.valor_iss,
        iss_retido=dados.iss_retido,
    )


def _cancelar_nfse_emitida(ambiente: str, ev: DadosEventoNFSe) -> FiscalDocument | None:
    """Cancela a NFS-e emitida (pelo ERP ou importada) quando o evento chega da Receita."""
    if ev.tipo not in _SITUACAO_EVENTO_NFSE:
        return None
    doc = (
        FiscalDocument.objects.select_for_update()
        .filter(key=ev.chave, environment=ambiente, document_type="nfse")
        .first()
    )
    if doc is not None and doc.status != FiscalDocument.Status.CANCELLED:
        doc.status = FiscalDocument.Status.CANCELLED
        doc.cancelled_at = ev.dh_evento or timezone.now()
        if not doc.importada:  # a importada gera o PDF na hora
            regravar_danfse(doc, _SITUACAO_EVENTO_NFSE[ev.tipo].value)
        doc.save(update_fields=["status", "cancelled_at", "caminho_pdf"])
    return doc


def _registrar_nfse(
    empresa_cnpj: str, ambiente: str, nsu: str, dados: DadosNFSe, xml: bytes
) -> NotaRecebida | None:
    if dados.tomador_cnpj != empresa_cnpj:
        return None  # a consulta é por CNPJ base: pode trazer nota de outra filial
    nota = (
        NotaRecebida.objects.select_for_update()
        .filter(chave=dados.chave, ambiente=ambiente)
        .first()
    )
    campos = {
        "tipo": NotaRecebida.Tipo.NFSE,
        "nsu": nsu,
        "emitente_cnpj": dados.prestador_cnpj[:14],
        "emitente_nome": dados.prestador_nome[:200],
        "numero": dados.numero[:20],
        "data_emissao": dados.data_emissao,
        "valor_total": dados.valor_total,
        "xml_completo": True,
    }
    # reentrega: não apaga e regrava o arquivo que já está lá
    if nota is None or not nota.caminho_xml or not default_storage.exists(nota.caminho_xml):
        campos["caminho_xml"] = guardar_xml(
            f"fiscal-proprio/recebidas/{ambiente}/{dados.chave}-nfse.xml", xml
        )
    if nota is None:
        nota = NotaRecebida.objects.create(
            chave=dados.chave, ambiente=ambiente, empresa_cnpj=empresa_cnpj, **campos
        )
    else:
        for nome, valor in campos.items():
            setattr(nota, nome, valor)  # situação fica: reentrega não "desfaz" cancelamento
        nota.save()
    from apps.accounts_payable.da_nota import criar_conta_da_nfse

    criar_conta_da_nfse(nota, dados)  # não repete: só cria se a nota ainda não tem conta
    return nota


def _registrar_evento_nfse(
    ambiente: str, ev: DadosEventoNFSe, xml: bytes
) -> EventoNotaRecebida | None:
    if ev.tipo not in _SITUACAO_EVENTO_NFSE:
        return None
    nota = (
        NotaRecebida.objects.select_for_update()
        .filter(chave=ev.chave, ambiente=ambiente, tipo=NotaRecebida.Tipo.NFSE)
        .first()
    )
    if nota is None:
        return None  # nota emitida pelo ERP ou ainda desconhecida: fora do manifesto
    tp_evento, situacao = ev.codigo, _SITUACAO_EVENTO_NFSE[ev.tipo]
    evento, criado = EventoNotaRecebida.objects.get_or_create(
        chave=ev.chave,
        ambiente=ambiente,
        tp_evento=tp_evento,
        n_seq=1,
        defaults={"nota": nota, "dh_evento": ev.dh_evento, "origem": "distribuicao"},
    )
    if criado:
        evento.caminho_xml = guardar_xml(
            f"fiscal-proprio/recebidas/{ambiente}/{ev.chave}-{tp_evento}-1.xml", xml
        )
        evento.save(update_fields=["caminho_xml", "updated_at"])
    if nota.situacao != situacao:
        nota.situacao = situacao
        nota.save(update_fields=["situacao", "updated_at"])
        from apps.accounts_payable.da_nota import cancelar_contas_da_nota

        cancelar_contas_da_nota(nota, f"NFS-e {nota.get_situacao_display().lower()}")
    return evento


@transaction.atomic
def _registrar_nota(
    empresa_cnpj: str, ambiente: str, nsu: str, dados: DadosNFe, xml: bytes
) -> NotaRecebida:
    nota = (
        NotaRecebida.objects.select_for_update()
        .filter(chave=dados.chave, ambiente=ambiente)
        .first()
    )
    if nota is not None and nota.xml_completo and not dados.completo:
        return nota  # resumo atrasado não rebaixa a nota completa
    campos = {
        "tipo": NotaRecebida.Tipo.NFE,
        "nsu": nsu,
        "emitente_cnpj": dados.emitente_cnpj[:14],
        "emitente_nome": dados.emitente_nome[:200],
        "emitente_ie": dados.emitente_ie[:20],
        "numero": dados.numero[:20],
        "serie": dados.serie[:5],
        "data_emissao": dados.data_emissao,
        "data_autorizacao": dados.data_autorizacao,
        "valor_total": dados.valor_total,
        "tipo_operacao": dados.tipo_operacao[:1],
    }
    if nota is None or nota.situacao != CANCELADA:
        campos["situacao"] = dados.situacao or NotaRecebida.Situacao.AUTORIZADA
    if dados.completo:
        campos["xml_completo"] = True
        if nota is not None and nota.xml_completo and default_storage.exists(nota.caminho_xml):
            campos["caminho_xml"] = nota.caminho_xml  # reentrega: não regrava o arquivo
        else:
            campos["caminho_xml"] = guardar_xml(
                f"fiscal-proprio/recebidas/{ambiente}/{dados.chave}-nfe.xml", xml
            )
    if nota is None:
        if (
            dados.destinatario_cnpj
            and dados.destinatario_cnpj != empresa_cnpj
            and destinatarios(dados.destinatario_cnpj)
        ):
            empresa_cnpj = dados.destinatario_cnpj  # visto por outro CNPJ do grupo
        nota = NotaRecebida.objects.create(
            chave=dados.chave, ambiente=ambiente, empresa_cnpj=empresa_cnpj, **campos
        )
        _aplicar_eventos_orfaos(nota)
    else:
        for nome, valor in campos.items():
            setattr(nota, nome, valor)
        nota.save()
    if dados.completo:
        importar_entrada(nota, dados)
        nota.refresh_from_db(fields=["nfe_entrada"])
        from apps.accounts_payable.da_nota import criar_contas_da_nfe

        criar_contas_da_nfe(nota, dados)
    return nota


def _aplicar_eventos_orfaos(nota: NotaRecebida) -> None:
    """Liga eventos que chegaram antes da nota (ex.: cancelamento) e os aplica."""
    orfaos = EventoNotaRecebida.objects.filter(
        chave=nota.chave, ambiente=nota.ambiente, nota__isnull=True
    )
    cancelada = orfaos.filter(tp_evento=EVENTO_CANCELAMENTO).exists()
    if orfaos.update(nota=nota) and cancelada:
        nota.situacao = CANCELADA
        nota.save(update_fields=["situacao", "updated_at"])


@transaction.atomic
def _registrar_evento(
    ambiente: str, ev: DadosEvento, xml_proc: bytes | None
) -> EventoNotaRecebida:
    evento, _ = EventoNotaRecebida.objects.get_or_create(
        chave=ev.chave,
        ambiente=ambiente,
        tp_evento=ev.tp_evento,
        n_seq=ev.n_seq,
        defaults={
            "descricao": ev.descricao[:100],
            "dh_evento": ev.dh_evento,
            "protocolo": ev.protocolo[:20],
            "cnpj_autor": ev.cnpj_autor[:14],
            "origem": "distribuicao",
        },
    )
    if xml_proc is not None and not evento.caminho_xml:
        evento.caminho_xml = guardar_xml(
            f"fiscal-proprio/recebidas/{ambiente}/{ev.chave}-{ev.tp_evento}-{ev.n_seq}.xml",
            xml_proc,
        )
    nota = (
        NotaRecebida.objects.select_for_update()
        .filter(chave=ev.chave, ambiente=ambiente)
        .first()
    )
    if nota is not None:
        evento.nota = nota
        if ev.tp_evento == EVENTO_CANCELAMENTO and nota.situacao != CANCELADA:
            nota.situacao = CANCELADA
            nota.save(update_fields=["situacao", "updated_at"])
            _entrada_cancelada(nota)
            from apps.accounts_payable.da_nota import cancelar_contas_da_nota

            cancelar_contas_da_nota(nota, "NF-e cancelada pelo emitente")
    evento.save()
    return evento


def _entrada_existente(nota: NotaRecebida, dados: DadosNFe) -> NFeEntrada | None:
    """Entrada ativa da mesma nota: pela chave, ou por emitente + número + série."""
    ativas = NFeEntrada.objects.filter(is_active=True)
    entrada = ativas.filter(chave_acesso=nota.chave).first()
    if entrada is None and dados.numero:
        entrada = ativas.filter(
            emitente_cnpj=dados.emitente_cnpj, numero=dados.numero, serie=dados.serie
        ).first()
    return entrada


@transaction.atomic
def importar_entrada(nota: NotaRecebida, dados: DadosNFe) -> NFeEntrada | None:
    """Liga a NF-e de compra à entrada do estoque, criando a entrada se ainda não existe.

    Só vale para nota de produção, de saída do emitente (``tpNF=1``) e cujo destinatário
    é a empresa do manifesto; nas demais não há entrada e devolve ``None`` (nota de
    homologação nunca entra em compras/estoque).
    """
    if (
        nota.ambiente != "producao"
        or nota.situacao in (CANCELADA, DENEGADA)
        or dados.tipo_operacao != "1"
        or dados.destinatario_cnpj != nota.empresa_cnpj
    ):
        return None
    entrada = nota.nfe_entrada or _entrada_existente(nota, dados)
    if entrada is None:
        if not dados.data_emissao or (
            timezone.localdate(dados.data_emissao) < settings.FISCAL_ENTRADA_AUTOMATICA_DESDE
        ):
            return None  # compra anterior ao go-live: já foi lançada à mão
        entrada = NFeEntrada.objects.create(
            chave_acesso=nota.chave,
            numero=dados.numero,
            serie=dados.serie,
            emitente_cnpj=dados.emitente_cnpj,
            emitente_nome=dados.emitente_nome[:200],
            destinatario_cnpj=dados.destinatario_cnpj,
            data_emissao=timezone.localdate(dados.data_emissao) if dados.data_emissao else None,
            valor_total=dados.valor_total,
            status=NFeEntrada.Status.IMPORTADA,
            auto_imported=True,
            xml_s3_key=nota.caminho_xml,
        )
        NFeEntradaItem.objects.bulk_create(
            NFeEntradaItem(
                nfe_entrada=entrada,
                numero_item=i.numero_item,
                descricao_original=i.descricao[:300],
                codigo_produto_nf=i.codigo[:60],
                ncm=i.ncm[:8],
                unidade_compra=(i.unidade or "UN")[:20],
                quantidade=i.quantidade,
                valor_unitario_bruto=i.valor_unitario,
                valor_unitario_com_tributos=i.valor_unitario,
                valor_total_com_tributos=i.valor_total,
                cfop=i.cfop[:4],
                orig=i.orig[:1],
                cst_icms=i.cst_icms[:2],
                csosn=i.csosn[:3],
                cest=i.cest[:7],
                v_bc_st=i.v_bc_st,
                v_icms_st=i.v_icms_st,
                v_bc_st_ret=i.v_bc_st_ret,
                v_icms_substituto=i.v_icms_substituto,
                v_icms_st_ret=i.v_icms_st_ret,
                v_bc_fcp_st_ret=i.v_bc_fcp_st_ret,
                v_fcp_st_ret=i.v_fcp_st_ret,
                p_mva_st=i.p_mva_st,
                p_icms_st=i.p_icms_st,
                p_st=i.p_st,
                p_fcp_st_ret=i.p_fcp_st_ret,
            )
            for i in dados.itens
        )
        logger.info(
            "Manifesto: entrada #%s criada (chave …%s, %d itens)",
            entrada.pk, nota.chave[-8:], len(dados.itens),
        )
    elif entrada.destinatario_cnpj != nota.empresa_cnpj:
        entrada.destinatario_cnpj = nota.empresa_cnpj
        entrada.save(update_fields=["destinatario_cnpj", "updated_at"])
    if nota.nfe_entrada_id != entrada.pk:
        if NotaRecebida.objects.filter(nfe_entrada=entrada).exclude(pk=nota.pk).exists():
            return entrada  # já ligada a outra nota (outro ambiente): não rouba o vínculo
        nota.nfe_entrada = entrada
        nota.save(update_fields=["nfe_entrada", "updated_at"])
    return entrada


def destinatarios(cnpj: str | None = None) -> list[FiscalConfigModel]:
    """CNPJs do grupo que recebem notas: emissores ativos e empresas com certificado ativo.

    Receber nota não exige emissor. Cada CNPJ vira um ``FiscalConfigModel`` não salvo, no
    ``FISCAL_AMBIENTE_PADRAO`` (o manifesto só lê ``cnpj`` e ``environment``). O ambiente do
    emissor não conta: um emissor de homologação criado em produção não pode desviar o
    recebimento das notas reais.

    Args:
        cnpj: Só este CNPJ; ``None`` = todos.
    """
    from apps.fiscal.models import CertificadoDigital

    cnpjs = set(
        FiscalConfigModel.objects.filter(is_active=True).values_list("cnpj", flat=True)
    ) | set(
        CertificadoDigital.objects.filter(ativo=True, empresa__is_active=True).values_list(
            "empresa__cnpj", flat=True
        )
    )
    ambiente = settings.FISCAL_AMBIENTE_PADRAO
    return [
        FiscalConfigModel(cnpj=c, environment=ambiente)
        for c in sorted(cnpjs)
        if not cnpj or c == cnpj
    ]


def sincronizar_empresas(cnpj: str | None = None) -> list["ResultadoSincronizacao"]:
    """Sincroniza NF-e (com ciência automática) e NFS-e de cada CNPJ de ``destinatarios``.

    Uma sessão mTLS por empresa, aberta e fechada aqui. Empresa sem certificado válido (ou
    com falha inesperada) vira um resultado ``pulado`` com a mensagem e a seguinte segue.

    Args:
        cnpj: Só esta empresa; ``None`` = todas as ativas.
    """
    # Import tardio: estes módulos importam este (ciclo).
    from apps.fiscal.proprio.certificado import CertificadoInvalido, certificado_do_emissor
    from apps.fiscal.proprio.distribuicao_nfe import ResultadoSincronizacao, sincronizar_nfe
    from apps.fiscal.proprio.distribuicao_nfse import sincronizar_nfse
    from apps.fiscal.proprio.manifestacao import ciencia_automatica
    from apps.fiscal.proprio.mtls import SessaoMtls

    configs = destinatarios(cnpj)
    resultados: list[ResultadoSincronizacao] = []
    for config in configs:
        mtls = None
        try:
            mtls = SessaoMtls(certificado_do_emissor(config))
            resultados.append(sincronizar_nfe(config, mtls.session))
            if getattr(settings, "FISCAL_CIENCIA_AUTOMATICA", True):
                try:
                    ciencia_automatica(config, mtls.session)
                except Exception:  # noqa: BLE001 - ciência falha sem pular a NFS-e
                    logger.exception("Ciência automática falhou")
            resultados.append(sincronizar_nfse(config, mtls.session))
        except CertificadoInvalido as exc:
            resultados.append(
                ResultadoSincronizacao(config.cnpj, "nfe", 0, "", str(exc), None, True)
            )
        except Exception:  # noqa: BLE001 - uma empresa não derruba as outras
            logger.exception("Sincronização de notas recebidas falhou")
            resultados.append(
                ResultadoSincronizacao(
                    config.cnpj, "nfe", 0, "", "Falha ao sincronizar; tente de novo.", None, True
                )
            )
        finally:
            if mtls is not None:
                mtls.close()
    return resultados
