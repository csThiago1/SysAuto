"""Descrição, sinistro e retenção do ISS da NFS-e da DS Car.

Fonte: skill ``dscar-nfse-emissao``, seções 4 (descrição), 5 (retenção) e 9 (consulta).
"""
import logging
import re
from collections.abc import Callable
from datetime import date
from typing import TYPE_CHECKING, Any, Literal

from django.core.cache import cache

from apps.fiscal.exceptions import FiscalValidationError

if TYPE_CHECKING:
    from apps.fiscal.models import FiscalConfigModel

logger = logging.getLogger(__name__)

TipoNota = Literal["seguradora", "franquia", "complemento", "particular"]

MUNICIPIO_MANAUS = "1302603"
CACHE_SEGUNDOS = 12 * 3600

_MSG_SINISTRO = "Informe o número do sinistro antes de emitir a nota."
_MSG_RETENCAO = (
    "Não foi possível confirmar a retenção de ISS do tomador; confirme antes de emitir."
)
_MARCADOR = re.compile(r"\[.*\]")


def exige_sinistro(tipo: TipoNota) -> bool:
    """Notas de seguradora e de franquia só saem com o número do sinistro."""
    return tipo in ("seguradora", "franquia")


def sinistro_valido(valor: str | None) -> bool:
    """False se vazio, só X ("XX") ou marcador de modelo entre colchetes ("[Nº]")."""
    texto = (valor or "").strip()
    return bool(texto) and not _MARCADOR.search(texto) and set(texto.upper()) != {"X"}


def descricao_nfse(
    tipo: TipoNota, os: Any, nome_cliente: str, seguradora: str | None
) -> str:
    """Descrição do serviço pelo modelo do tipo de nota.

    Args:
        tipo: seguradora, franquia, complemento (particular de OS com seguro) ou particular.
        os: OS com ``number``, ``plate``, ``make``, ``model`` e ``casualty_number``.
        nome_cliente: Segurado (seguradora) ou cliente (particular).
        seguradora: Nome da seguradora (usado na franquia).

    Raises:
        FiscalValidationError: seguradora/franquia com sinistro inválido.
    """
    sinistro = (getattr(os, "casualty_number", "") or "").strip()
    if exige_sinistro(tipo) and not sinistro_valido(sinistro):
        raise FiscalValidationError(_MSG_SINISTRO)
    veiculo = f"O.S. NR. {os.number} VEÍCULO: {os.plate} - {os.make} - {os.model}"
    if tipo == "seguradora":
        return f"{veiculo} SINISTRO: {sinistro} CLIENTE: {nome_cliente}"
    if tipo == "franquia":
        return f"FRANQUIA REF. SINISTRO {sinistro} {seguradora or ''} - {veiculo}"
    if tipo == "complemento":
        return f"COMPLEMENTO PARTICULAR - SERVIÇOS NÃO COBERTOS PELO SEGURO - {veiculo}"
    return f"{veiculo} CLIENTE: {nome_cliente}"


def iss_retido(
    tomador_doc: str,
    municipio_ibge: str,
    competencia: date,
    consultar: Callable[[str, date], set[str]],
) -> bool:
    """Árvore de retenção do ISS (seção 5): só PJ em Manaus que consta na parametrização.

    Args:
        tomador_doc: CPF ou CNPJ do tomador (com ou sem máscara).
        municipio_ibge: Município do tomador.
        competencia: Competência da nota.
        consultar: ``(município, competência) -> CNPJs (só dígitos) que retêm``.

    Raises:
        FiscalValidationError: a consulta falhou (não emitir sem confirmação humana).
    """
    doc = "".join(c for c in tomador_doc if c.isdigit())
    if len(doc) == 11 or municipio_ibge != MUNICIPIO_MANAUS:
        return False
    try:
        return doc in consultar(MUNICIPIO_MANAUS, competencia)
    except Exception as exc:  # noqa: BLE001 - qualquer falha da consulta bloqueia a emissão
        logger.warning("Consulta de retenção do ISS falhou: %s", type(exc).__name__)
        raise FiscalValidationError(_MSG_RETENCAO) from exc


def consultar_retencoes(config: "FiscalConfigModel") -> Callable[[str, date], set[str]]:
    """``consultar`` real: API nacional com o mTLS do emissor, em cache por município/mês."""

    def consultar(municipio: str, competencia: date) -> set[str]:
        from apps.fiscal.proprio.nfse_nacional import NfseNacionalEmissor

        chave = f"nfse_retencoes:{municipio}:{competencia:%Y-%m}"
        guardado = cache.get(chave)
        if guardado is not None:
            return set(guardado)
        with NfseNacionalEmissor(config) as emissor:
            cnpjs = emissor.consultar_retencoes(municipio, competencia)
        cache.set(chave, sorted(cnpjs), CACHE_SEGUNDOS)
        return cnpjs

    return consultar
