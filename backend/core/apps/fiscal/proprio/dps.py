"""Montagem da DPS e do pedido de cancelamento da NFS-e nacional (leiaute 1.02, NT 009).

Converte o dicionário flat do ``ManausNfseBuilder`` nos bindings gerados de
``esquemas/v1_02`` (pacote ``leiaute.v1_02``). A ordem dos elementos é dada pela ordem dos
campos do binding, e a validação contra o XSD oficial fica em ``validate_xml()``. No grupo
IBSCBS da DPS vão só os códigos (cIndOp, CST, cClassTrib); os valores de IBS/CBS são
calculados pela Sefin.
"""
import functools
import re
import zoneinfo
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, ClassVar, Literal

from lxml import etree
from xsdata.formats.dataclass.serializers import XmlSerializer
from xsdata.formats.dataclass.serializers.config import SerializerConfig

from apps.fiscal.proprio.leiaute.v1_02.dps_v1_02 import Dps as _Dps
from apps.fiscal.proprio.leiaute.v1_02.ped_reg_evento_v1_02 import PedRegEvento
from apps.fiscal.proprio.leiaute.v1_02.tipos_complexos_v1_02 import (
    Tccserv,
    TcenderNac,
    TcrtcinfoIbscbs,
    TcrtcinfoTribIbscbs,
    TcrtcinfoValoresIbscbs,
    TctribFederal,
    TctribOutrosPisCofins,
    TctribTotalMonet,
    Tcendereco,
    TcinfDps,
    TcinfoCompl,
    TcinfoPessoa,
    TcinfoPrestador,
    TcinfoTributacao,
    TcinfoValores,
    TclocPrest,
    TcregTrib,
    Tcserv,
    Tcsubstituicao,
    TctribMunicipal,
    TctribTotal,
    TcvservPrest,
)
from apps.fiscal.proprio.leiaute.v1_02.tipos_eventos_v1_02 import (
    Te101101,
    Te101101XDesc,
    TcinfPedReg,
)
from apps.fiscal.proprio.leiaute.v1_02.tipos_simples_v1_02 import (
    TscodJustCanc,
    TscodJustSubst,
    TsemitenteDps,
    TsopSimpNac,
    TsregimeApuracaoSimpNac,
    TsregEspTrib,
    TsrtcindDest,
    TstipoCst,
    TsrtcfinNfse,
    TstipoAmbiente,
    TstipoIndTotTrib,
    TstipoRetIssqn,
    TstribIssqn,
)

NAMESPACE = "http://www.sped.fazenda.gov.br/nfse"
_ESQUEMAS = Path(__file__).resolve().parent / "esquemas" / "v1_02"


@functools.cache
def _esquema(nome: str) -> etree.XMLSchema:
    """XSD oficial carregado uma vez por processo (os includes são relativos ao arquivo)."""
    return etree.XMLSchema(etree.parse(str(_ESQUEMAS / nome)))


class _Documento:
    """``to_xml``/``validate_xml`` dos bindings 1.02 (o que a nfelib fazia na 1.01)."""

    esquema: ClassVar[str]

    def to_xml(self) -> str:
        """XML sem indentação e sem declaração (a declaração entra depois da assinatura)."""
        config = SerializerConfig(indent=None, xml_declaration=False)
        return XmlSerializer(config=config).render(self, ns_map={None: NAMESPACE})

    def validate_xml(self) -> list[str]:
        """Mensagens de erro do XSD 1.02; lista vazia quando o XML é válido."""
        xsd = _esquema(self.esquema)
        if xsd.validate(etree.fromstring(self.to_xml().encode())):
            return []
        return [e.message for e in xsd.error_log]


class Dps(_Documento, _Dps):
    """DPS 1.02 com serialização e validação."""

    esquema = "DPS_v1.02.xsd"

    class Meta:
        name = "DPS"
        namespace = NAMESPACE


class PedRegEventoNfse(_Documento, PedRegEvento):
    """Pedido de registro de evento 1.02 com serialização e validação."""

    esquema = "pedRegEvento_v1.02.xsd"

    class Meta:
        name = "pedRegEvento"
        namespace = NAMESPACE


Ambiente = Literal["producao", "homologacao"]

VERSAO = "1.02"
VERSAO_APLICATIVO = "PaddockERP-1.0"
_TZ_MANAUS = zoneinfo.ZoneInfo("America/Manaus")

# Descrições do XSD (TSCodJustSubst) para o xMotivo da substituição (TSMotivo: 15 a 255).
_MOTIVOS_SUBSTITUICAO: dict[str, str] = {
    "01": "Desenquadramento de NFS-e do Simples Nacional",
    "02": "Enquadramento de NFS-e no Simples Nacional",
    "03": "Inclusão Retroativa de Imunidade/Isenção para NFS-e",
    "04": "Exclusão Retroativa de Imunidade/Isenção para NFS-e",
    "05": "Rejeição de NFS-e pelo tomador ou pelo intermediário",
    "99": "Outros: correção dos dados da NFS-e",
}


def _digitos(valor: Any) -> str:
    return re.sub(r"\D", "", str(valor or ""))


def _opcional(valor: Any) -> str | None:
    texto = str(valor).strip() if valor is not None else ""
    return texto or None


def _tp_amb(ambiente: str) -> TstipoAmbiente:
    return TstipoAmbiente.VALUE_1 if ambiente == "producao" else TstipoAmbiente.VALUE_2


def _dh_manaus(valor: Any = None) -> str:
    """ISO 8601 com fuso, sem microssegundos; sem valor, usa o agora de Manaus."""
    if isinstance(valor, str) and valor:
        dt = datetime.fromisoformat(valor)
    elif isinstance(valor, datetime):
        dt = valor
    else:
        dt = datetime.now(tz=_TZ_MANAUS)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_TZ_MANAUS)
    return dt.replace(microsecond=0).isoformat()


def dps_id(cod_municipio: str, cnpj: str, serie: str, numero: str) -> str:
    """Identificador de 45 posições da DPS (inscrição federal tipo 2 = CNPJ).

    Args:
        cod_municipio: Código IBGE do município emissor (7 dígitos).
        cnpj: CNPJ do prestador (14 dígitos).
        serie: Série da DPS (completada com zeros até 5).
        numero: Número da DPS (completado com zeros até 15).

    Returns:
        ``"DPS" + município + "2" + CNPJ + série(5) + número(15)``.
    """
    return f"DPS{cod_municipio}2{cnpj}{str(serie).zfill(5)}{str(numero).zfill(15)}"


def _trib_federal(p: dict[str, Any]) -> TctribFederal | None:
    t = p.get("tributos") or {}
    if not t.get("cst_pis_cofins"):
        return None
    return TctribFederal(
        piscofins=TctribOutrosPisCofins(
            CST=TstipoCst(t["cst_pis_cofins"]),
            vBCPisCofins=f"{Decimal(str(p['valor_servico'])):.2f}",
            pAliqPis=t["aliquota_pis"],
            pAliqCofins=t["aliquota_cofins"],
            vPis=t["valor_pis"],
            vCofins=t["valor_cofins"],
            tpRetPisCofins="0",
        )
    )


def _tot_trib(p: dict[str, Any]) -> TctribTotal:
    t = p.get("tributos")
    if not t:
        return TctribTotal(indTotTrib=TstipoIndTotTrib.VALUE_0)
    return TctribTotal(
        vTotTrib=TctribTotalMonet(
            vTotTribFed=t["trib_aprox_fed"],
            vTotTribEst=t["trib_aprox_est"],
            vTotTribMun=t["trib_aprox_mun"],
        )
    )


def _ibscbs(p: dict[str, Any]) -> TcrtcinfoIbscbs | None:
    g = (p.get("tributos") or {}).get("ibscbs")
    if not g:
        return None
    return TcrtcinfoIbscbs(
        cIndOp=g["cind_op"],
        valores=TcrtcinfoValoresIbscbs(
            trib=TcrtcinfoTribIbscbs(CST=g["cst"], cClassTrib=g["cclasstrib"])
        ),
    )


def _info_compl(p: dict[str, Any]) -> TcinfoCompl | None:
    pedido = _opcional(p.get("numero_pedido"))
    return TcinfoCompl(xPed=pedido) if pedido else None


def _pessoa_tomador(p: dict[str, Any]) -> TcinfoPessoa:
    cpf = _opcional(_digitos(p.get("cpf_tomador")))
    cnpj = _opcional(_digitos(p.get("cnpj_tomador")))
    return TcinfoPessoa(
        CNPJ=None if cpf else cnpj,
        CPF=cpf,
        xNome=p["razao_social_tomador"],
        end=Tcendereco(
            endNac=TcenderNac(
                cMun=p["codigo_municipio_tomador"], CEP=_digitos(p["cep_tomador"])
            ),
            xLgr=p["logradouro_tomador"],
            nro=p["numero_tomador"],
            xCpl=_opcional(p.get("complemento_tomador")),
            xBairro=p["bairro_tomador"],
        ),
        fone=_opcional(_digitos(p.get("telefone_tomador"))),
        email=_opcional(p.get("email_tomador")),
    )


def montar_dps(payload: dict[str, Any], ambiente: Ambiente) -> Dps:
    """Converte o payload do ``ManausNfseBuilder`` na DPS da NFS-e nacional.

    Args:
        payload: Dicionário de ``ManausNfseBuilder.build``/``build_manual``.
        ambiente: ``"producao"`` (tpAmb 1) ou ``"homologacao"`` (tpAmb 2).

    Returns:
        Binding ``Dps`` sem assinatura. Campos opcionais vazios ficam ``None``.
    """
    p = payload
    cod_emissora = p["codigo_municipio_emissora"]
    cnpj = _digitos(p["cnpj_prestador"])
    chave_subst = _opcional(p.get("chave_nfse_substituida"))
    subst = None
    if chave_subst:
        codigo = str(p.get("codigo_justificativa_substituicao") or "99")
        if codigo not in _MOTIVOS_SUBSTITUICAO:
            raise ValueError(f"Código de justificativa de substituição inválido: {codigo}.")
        subst = Tcsubstituicao(
            chSubstda=chave_subst,
            cMotivo=TscodJustSubst(codigo),
            xMotivo=_MOTIVOS_SUBSTITUICAO[codigo],
        )

    inf = TcinfDps(
        tpAmb=_tp_amb(ambiente),
        dhEmi=_dh_manaus(p.get("data_emissao")),
        verAplic=VERSAO_APLICATIVO,
        serie=str(p["serie_dps"]),
        nDPS=str(p["numero_dps"]),
        dCompet=str(p["data_competencia"]),
        tpEmit=TsemitenteDps.VALUE_1,
        finNFSe=TsrtcfinNfse.VALUE_0,
        cLocEmi=cod_emissora,
        subst=subst,
        prest=TcinfoPrestador(
            CNPJ=cnpj,
            IM=_opcional(p.get("inscricao_municipal_prestador")),
            regTrib=TcregTrib(
                opSimpNac=TsopSimpNac(str(p["codigo_opcao_simples_nacional"])),
                # ME/EPP (3) exige o regime de apuração (E0166); 1 = tudo pelo Simples.
                regApTribSN=(
                    TsregimeApuracaoSimpNac.VALUE_1
                    if str(p["codigo_opcao_simples_nacional"]) == "3"
                    else None
                ),
                regEspTrib=TsregEspTrib(str(p["regime_especial_tributacao"])),
            ),
        ),
        toma=_pessoa_tomador(p),
        # 1.02: indDest saiu do grupo IBSCBS e é obrigatório na raiz (0 = o próprio tomador).
        indDest=TsrtcindDest.VALUE_0,
        serv=Tcserv(
            locPrest=TclocPrest(cLocPrestacao=p["codigo_municipio_prestacao"]),
            cServ=Tccserv(
                cTribNac=p["codigo_tributacao_nacional_iss"],
                cNBS=_opcional(p.get("codigo_nbs")),
                xDescServ=p["descricao_servico"],
            ),
            infoCompl=_info_compl(p),
        ),
        valores=TcinfoValores(
            vServPrest=TcvservPrest(vServ=f"{float(p['valor_servico']):.2f}"),
            trib=TcinfoTributacao(
                tribMun=TctribMunicipal(
                    tribISSQN=TstribIssqn(str(p["tributacao_iss"])),
                    tpRetISSQN=TstipoRetIssqn(str(p["tipo_retencao_iss"])),
                ),
                tribFed=_trib_federal(p),
                totTrib=_tot_trib(p),
            ),
        ),
        IBSCBS=_ibscbs(p),
        Id=dps_id(cod_emissora, cnpj, p["serie_dps"], p["numero_dps"]),
    )
    return Dps(infDPS=inf, versao=VERSAO)


def montar_cancelamento(
    chave: str,
    cnpj: str,
    ambiente: str,
    justificativa: str,
    codigo: str = "1",
) -> PedRegEventoNfse:
    """Monta o pedido de registro do evento e101101 (cancelamento de NFS-e).

    Args:
        chave: Chave de acesso da NFS-e (50 posições).
        cnpj: CNPJ do prestador (autor do evento).
        ambiente: ``"producao"`` ou ``"homologacao"``.
        justificativa: Texto do xMotivo.
        codigo: cMotivo (1 = erro na emissão, 2 = serviço não prestado, 9 = outros).

    Returns:
        Binding ``PedRegEvento`` sem assinatura; ``Id`` = ``PRE`` + chave + ``101101``.
    """
    inf = TcinfPedReg(
        tpAmb=_tp_amb(ambiente),
        verAplic=VERSAO_APLICATIVO,
        dhEvento=_dh_manaus(),
        CNPJAutor=_digitos(cnpj),
        chNFSe=chave,
        e101101=Te101101(
            xDesc=Te101101XDesc.CANCELAMENTO_DE_NFS_E,
            cMotivo=TscodJustCanc(codigo),
            xMotivo=justificativa,
        ),
        # TSIdPedRegEvt (1.02): "PRE" + chave (50) + código do evento (6) = 59 posições.
        Id=f"PRE{chave}101101",
    )
    return PedRegEventoNfse(infPedReg=inf, versao=VERSAO)
