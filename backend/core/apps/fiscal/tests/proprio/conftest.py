"""Fixtures de certificado A1 (PKCS#12) autoassinado para os testes da emissão própria."""
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID

SENHA_PADRAO = "teste123"


def fazer_pfx(cn: str, dias_validade: int, senha: str = SENHA_PADRAO) -> bytes:
    """Gera um PFX (DER) com certificado autoassinado RSA-2048.

    Args:
        cn: Common Name do certificado (ex.: "EMPRESA:12345678000195").
        dias_validade: Dias a partir de hoje até o vencimento (negativo = já vencido).
        senha: Senha do PKCS#12.

    Returns:
        Bytes do arquivo PKCS#12. O início da validade é sempre hoje - 2 dias, para que
        ``dias_validade`` negativo (até -1) ainda produza um certificado coerente.
    """
    chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    agora = datetime.now(timezone.utc)
    inicio = agora - timedelta(days=max(1, 1 - dias_validade))
    cert = (
        x509.CertificateBuilder()
        .subject_name(nome)
        .issuer_name(nome)
        .public_key(chave.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(inicio)
        .not_valid_after(agora + timedelta(days=dias_validade))
        .sign(chave, hashes.SHA256())
    )
    return pkcs12.serialize_key_and_certificates(
        name=cn.encode(),
        key=chave,
        cert=cert,
        cas=None,
        encryption_algorithm=serialization.BestAvailableEncryption(senha.encode()),
    )


@pytest.fixture
def pfx_teste() -> tuple[bytes, str]:
    """PFX válido (hoje+365) com o CNPJ do ``fiscal_config``."""
    return fazer_pfx("DS CAR TESTE:12345678000195", 365), SENHA_PADRAO


@pytest.fixture
def pfx_outro_cnpj() -> tuple[bytes, str]:
    """PFX válido de outro CNPJ."""
    return fazer_pfx("OUTRA:11111111000111", 365), SENHA_PADRAO


@pytest.fixture
def pfx_vencido() -> tuple[bytes, str]:
    """PFX vencido ontem."""
    return fazer_pfx("DS CAR TESTE:12345678000195", -1), SENHA_PADRAO
