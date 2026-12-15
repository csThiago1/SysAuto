"""Prova das fixtures de certificado A1 de teste."""
from datetime import datetime, timezone

from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID


def _carregar(pfx: bytes, senha: str):
    return pkcs12.load_key_and_certificates(pfx, senha.encode())


def test_pfx_teste_carrega_com_cnpj_no_cn(pfx_teste):
    pfx, senha = pfx_teste
    chave, cert, _ = _carregar(pfx, senha)
    cn = cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value
    assert cn == "DS CAR TESTE:12345678000195"
    assert chave.key_size == 2048
    assert cert.not_valid_after_utc > datetime.now(timezone.utc)


def test_pfx_outro_cnpj(pfx_outro_cnpj):
    pfx, senha = pfx_outro_cnpj
    _, cert, _ = _carregar(pfx, senha)
    cn = cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value
    assert cn == "OUTRA:11111111000111"


def test_pfx_vencido(pfx_vencido):
    pfx, senha = pfx_vencido
    _, cert, _ = _carregar(pfx, senha)
    assert cert.not_valid_after_utc < datetime.now(timezone.utc)
