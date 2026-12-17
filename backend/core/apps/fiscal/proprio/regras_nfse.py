"""Regras tributárias da NFS-e da DS Car, escolhidas pela competência e pelo regime.

Fonte: guia de emissão da DS Car (skill ``dscar-nfse-emissao``, seções 3, 6, 7, 9 e 10).
Alíquotas, CST e cClassTrib ficam na tabela ``_TABELA``, nunca espalhados pelo código, e a
regra vale pela data de competência da nota, nunca pela data de emissão.
"""
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

REGIME_SIMPLES = 1
REGIME_NORMAL = 3

_CEM = Decimal("100")
_ZERO = Decimal("0.00")


def _arredonda(valor: Decimal) -> Decimal:
    return valor.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _pct(base: Decimal, aliquota: Decimal) -> Decimal:
    """``base * aliquota / 100`` arredondado a 2 casas (ROUND_HALF_UP)."""
    return _arredonda(base * aliquota / _CEM)


@dataclass(frozen=True)
class RegraNormal:
    """Regime normal (Lucro Presumido): ISS, PIS/COFINS cumulativos e IBS/CBS informado."""

    aliquota_iss: Decimal
    cst_pis_cofins: str
    aliquota_pis: Decimal
    aliquota_cofins: Decimal
    cind_op: str
    cst_ibscbs: str
    cclasstrib: str
    aliquota_cbs: Decimal
    aliquota_ibs_uf: Decimal
    aliquota_ibs_mun: Decimal


@dataclass(frozen=True)
class RegraSimples:
    """Simples Nacional: ISS no DAS, sem PIS/COFINS e sem IBS/CBS; só tributos aproximados."""

    aliquota_aprox_mun: Decimal
    aliquota_aprox_fed: Decimal


@dataclass(frozen=True)
class RegraCompetencia:
    """Regras vigentes num intervalo de competências. ``normal=None``: ainda não definida."""

    inicio: date
    fim: date | None
    normal: RegraNormal | None
    simples: RegraSimples


_NORMAL_2026 = RegraNormal(
    aliquota_iss=Decimal("5.00"),
    cst_pis_cofins="01",
    aliquota_pis=Decimal("0.65"),
    aliquota_cofins=Decimal("3.00"),
    cind_op="050101",
    cst_ibscbs="000",
    cclasstrib="000001",
    aliquota_cbs=Decimal("0.90"),
    aliquota_ibs_uf=Decimal("0.10"),
    aliquota_ibs_mun=Decimal("0.00"),
)

# 1ª faixa do Anexo III (6%): ISS = 33,5% do DAS -> município 2,01%, federal 3,99%.
_SIMPLES = RegraSimples(
    aliquota_aprox_mun=Decimal("2.01"), aliquota_aprox_fed=Decimal("3.99")
)

_TABELA: tuple[RegraCompetencia, ...] = (
    RegraCompetencia(date(2026, 1, 1), date(2026, 12, 31), _NORMAL_2026, _SIMPLES),
    # 2027 em diante: o regime normal depende de confirmação da contabilidade (Suframa,
    # CST/cClassTrib de alíquota zero da ZFM). O Simples segue sem destaque de IBS/CBS.
    RegraCompetencia(date(2027, 1, 1), None, None, _SIMPLES),
)


# Complemento municipal de Manaus por cTribNac: forma o código completo que a
# parametrização de retenções do ISS lista (141201 + "100" -> "14.12.01.100").
_COMPLEMENTO_MUNICIPAL: dict[str, str] = {
    "141201": "100",
}


def codigo_servico_municipal(c_trib_nac: str) -> str | None:
    """Código completo do serviço em Manaus (``"14.12.01.100"``); ``None`` se não cadastrado."""
    complemento = _COMPLEMENTO_MUNICIPAL.get(c_trib_nac)
    if complemento is None:
        return None
    return f"{c_trib_nac[:2]}.{c_trib_nac[2:4]}.{c_trib_nac[4:6]}.{complemento}"


@dataclass(frozen=True)
class TributosNfse:
    """Tributos calculados de uma NFS-e (cada valor arredondado a 2 casas)."""

    aliquota_iss: Decimal
    valor_iss: Decimal
    pis: Decimal
    cofins: Decimal
    aliquota_pis: Decimal
    aliquota_cofins: Decimal
    cst_pis_cofins: str | None
    ibscbs: dict[str, Any] | None
    trib_aprox_fed: Decimal
    trib_aprox_est: Decimal
    trib_aprox_mun: Decimal
    valor_liquido: Decimal

    def para_payload(self) -> dict[str, Any]:
        """Chaves do payload do builder (valores monetários e alíquotas como texto).

        Texto, e não ``Decimal``, para o payload seguir serializável em JSON.
        """
        ibscbs = None
        if self.ibscbs is not None:
            ibscbs = {k: str(v) for k, v in self.ibscbs.items()}
        return {
            "aliquota_iss": str(self.aliquota_iss),
            "valor_iss": str(self.valor_iss),
            "valor_pis": str(self.pis),
            "valor_cofins": str(self.cofins),
            "aliquota_pis": str(self.aliquota_pis),
            "aliquota_cofins": str(self.aliquota_cofins),
            "cst_pis_cofins": self.cst_pis_cofins,
            "ibscbs": ibscbs,
            "trib_aprox_fed": str(self.trib_aprox_fed),
            "trib_aprox_est": str(self.trib_aprox_est),
            "trib_aprox_mun": str(self.trib_aprox_mun),
            "valor_liquido": str(self.valor_liquido),
        }


def _regra(competencia: date) -> RegraCompetencia:
    for regra in _TABELA:
        if regra.inicio <= competencia and (regra.fim is None or competencia <= regra.fim):
            return regra
    raise ValueError(f"Competência {competencia:%d/%m/%Y} sem regra tributária cadastrada.")


def tributos_nfse(
    valor: Decimal, competencia: date, regime: int, iss_retido: bool
) -> TributosNfse:
    """Calcula os tributos da NFS-e pela competência e pelo regime do emitente.

    Args:
        valor: Valor do serviço (R$).
        competencia: Data de competência da nota (define a regra, não a data de emissão).
        regime: ``1`` = Simples Nacional, ``3`` = regime normal (Lucro Presumido).
        iss_retido: ISS retido pelo tomador (reduz o valor líquido no regime normal).

    Returns:
        ``TributosNfse`` com cada valor arredondado a 2 casas (ROUND_HALF_UP).

    Raises:
        NotImplementedError: regime normal com competência a partir de 2027.
        ValueError: regime desconhecido ou competência sem regra cadastrada.
    """
    if regime not in (REGIME_SIMPLES, REGIME_NORMAL):
        raise ValueError(f"Regime tributário sem regra de NFS-e: {regime}.")
    valor = _arredonda(valor)
    regra = _regra(competencia)

    if regime == REGIME_SIMPLES:
        s = regra.simples
        return TributosNfse(
            aliquota_iss=_ZERO,
            valor_iss=_ZERO,
            pis=_ZERO,
            cofins=_ZERO,
            aliquota_pis=_ZERO,
            aliquota_cofins=_ZERO,
            cst_pis_cofins=None,
            ibscbs=None,
            trib_aprox_fed=_pct(valor, s.aliquota_aprox_fed),
            trib_aprox_est=_ZERO,
            trib_aprox_mun=_pct(valor, s.aliquota_aprox_mun),
            valor_liquido=valor,
        )

    n = regra.normal
    if n is None:
        raise NotImplementedError("Regras de 2027 ainda não confirmadas com a contabilidade.")
    iss = _pct(valor, n.aliquota_iss)
    pis = _pct(valor, n.aliquota_pis)
    cofins = _pct(valor, n.aliquota_cofins)
    base = valor - iss - pis - cofins
    return TributosNfse(
        aliquota_iss=n.aliquota_iss,
        valor_iss=iss,
        pis=pis,
        cofins=cofins,
        aliquota_pis=n.aliquota_pis,
        aliquota_cofins=n.aliquota_cofins,
        cst_pis_cofins=n.cst_pis_cofins,
        ibscbs={
            "cst": n.cst_ibscbs,
            "cclasstrib": n.cclasstrib,
            "cind_op": n.cind_op,
            "base": base,
            "cbs": _pct(base, n.aliquota_cbs),
            "ibs_uf": _pct(base, n.aliquota_ibs_uf),
            "ibs_mun": _pct(base, n.aliquota_ibs_mun),
        },
        trib_aprox_fed=pis + cofins,
        trib_aprox_est=_ZERO,
        trib_aprox_mun=iss,
        valor_liquido=valor - iss if iss_retido else valor,
    )
