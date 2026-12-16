"""Descrição da NFS-e e número do sinistro (skill dscar-nfse-emissao, seção 4)."""
from types import SimpleNamespace

import pytest

from apps.fiscal.exceptions import FiscalValidationError
from apps.fiscal.proprio.retencao_iss import (
    descricao_nfse,
    exige_sinistro,
    sinistro_valido,
)

_OS = SimpleNamespace(
    number=1234, plate="ABC1D23", make="FIAT", model="TORO", casualty_number="99887766"
)
_VEICULO = "O.S. NR. 1234 VEÍCULO: ABC1D23 - FIAT - TORO"


def test_modelo_seguradora() -> None:
    texto = descricao_nfse("seguradora", _OS, "MARIA SILVA", "PORTO SEGURO")
    assert texto == f"{_VEICULO} SINISTRO: 99887766 CLIENTE: MARIA SILVA"


def test_modelo_franquia() -> None:
    texto = descricao_nfse("franquia", _OS, "MARIA SILVA", "PORTO SEGURO")
    assert texto == (
        "FRANQUIA REF. SINISTRO 99887766 PORTO SEGURO - O.S. NR. 1234 "
        "VEÍCULO: ABC1D23 - FIAT - TORO"
    )


def test_modelo_complemento_particular() -> None:
    texto = descricao_nfse("complemento", _OS, "MARIA SILVA", "PORTO SEGURO")
    assert texto == (
        "COMPLEMENTO PARTICULAR - SERVIÇOS NÃO COBERTOS PELO SEGURO - "
        "O.S. NR. 1234 VEÍCULO: ABC1D23 - FIAT - TORO"
    )


def test_modelo_particular() -> None:
    assert descricao_nfse("particular", _OS, "MARIA SILVA", None) == (
        f"{_VEICULO} CLIENTE: MARIA SILVA"
    )


@pytest.mark.parametrize("tipo", ["seguradora", "franquia"])
@pytest.mark.parametrize(
    "ruim",
    [
        "", "  ", "XX", "xxxx", "[Nº]", "[SINISTRO]", None, "Nº XX", "N° XX", "Nº", "X X",
        "X-X", "XXX.XXX", "[Nº", "N/A", "-", "...", "SINISTRO",
    ],
)
def test_sinistro_invalido_bloqueia_seguradora_e_franquia(tipo: str, ruim) -> None:
    assert exige_sinistro(tipo) and not sinistro_valido(ruim)
    os = SimpleNamespace(**{**vars(_OS), "casualty_number": ruim})
    with pytest.raises(FiscalValidationError, match="Informe o número do sinistro"):
        descricao_nfse(tipo, os, "MARIA", "PORTO")


@pytest.mark.parametrize("tipo", ["complemento", "particular"])
def test_sinistro_nao_e_exigido_fora_de_seguradora_e_franquia(tipo: str) -> None:
    os = SimpleNamespace(**{**vars(_OS), "casualty_number": ""})
    assert not exige_sinistro(tipo)
    assert descricao_nfse(tipo, os, "MARIA", "PORTO")


def test_sinistro_valido() -> None:
    for ok in ("99887766", "AB-12/3", "3101234567", "53.21.2026.0001234", "AUTO-2026/123456"):
        assert sinistro_valido(ok)


def test_descricao_em_maiusculas_e_sem_partes_vazias() -> None:
    os = SimpleNamespace(number=9, plate="abc1d23", make="", model="Toro", casualty_number="1")
    assert descricao_nfse("particular", os, "Maria da Silva", None) == (
        "O.S. NR. 9 VEÍCULO: ABC1D23 - TORO CLIENTE: MARIA DA SILVA"
    )
