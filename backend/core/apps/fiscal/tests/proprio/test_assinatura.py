"""Testes da assinatura XMLDSig enveloped (emissão própria)."""
import base64
import hashlib
import os

import nfelib
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from lxml import etree

from apps.fiscal.proprio.assinatura import assinar
from apps.fiscal.proprio.certificado import carregar_pfx

DS = "http://www.w3.org/2000/09/xmldsig#"
XML = (
    b'<DPS xmlns="http://www.sped.fazenda.gov.br/nfse">'
    b'<infDPS Id="DPS1"><x>1</x></infDPS></DPS>'
)


def _verificar(xml: bytes, cert, hash_cls, hashlib_fn) -> None:
    root = etree.fromstring(xml)
    sig = root[-1]
    info = sig.find(f"{{{DS}}}SignedInfo")
    ref = info.find(f"{{{DS}}}Reference")
    alvo = root.find("{*}infDPS")
    digest = base64.b64decode(ref.find(f"{{{DS}}}DigestValue").text)
    assert digest == hashlib_fn(etree.tostring(alvo, method="c14n")).digest()
    valor = base64.b64decode(sig.find(f"{{{DS}}}SignatureValue").text)
    cert.certificate.public_key().verify(
        valor, etree.tostring(info, method="c14n"), padding.PKCS1v15(), hash_cls()
    )


def test_assinatura_sha1_confere(pfx_teste):
    cert = carregar_pfx(*pfx_teste)
    _verificar(assinar(XML, "DPS1", cert), cert, hashes.SHA1, hashlib.sha1)


def test_assinatura_sha256_usa_algoritmos_sha256(pfx_teste):
    cert = carregar_pfx(*pfx_teste)
    out = assinar(XML, "DPS1", cert, "sha256")
    sig = etree.fromstring(out)[-1]
    info = sig.find(f"{{{DS}}}SignedInfo")
    assert info.find(f"{{{DS}}}SignatureMethod").get("Algorithm") == (
        "http://www.w3.org/2001/04/xmldsig-more#rsa-sha256"
    )
    dm = info.find(f"{{{DS}}}Reference/{{{DS}}}DigestMethod")
    assert dm.get("Algorithm") == "http://www.w3.org/2001/04/xmlenc#sha256"
    _verificar(out, cert, hashes.SHA256, hashlib.sha256)


def test_signature_e_irma_do_infdps(pfx_teste):
    cert = carregar_pfx(*pfx_teste)
    root = etree.fromstring(assinar(XML, "DPS1", cert))
    assert root[-1].tag.endswith("Signature")
    assert root[0].tag.endswith("infDPS")
    x509 = root[-1].find(f"{{{DS}}}KeyInfo/{{{DS}}}X509Data/{{{DS}}}X509Certificate").text
    assert "\n" not in x509 and " " not in x509


def test_id_inexistente(pfx_teste):
    cert = carregar_pfx(*pfx_teste)
    with pytest.raises(ValueError):
        assinar(XML, "NAOEXISTE", cert)


def test_dps_amostra_nfelib_continua_valida_no_xsd(pfx_teste):
    from nfelib.nfse.bindings.v1_0.dps_v1_01 import Dps

    cert = carregar_pfx(*pfx_teste)
    caminho = os.path.join(
        os.path.dirname(nfelib.__file__), "nfse", "samples", "v1_0", "dps-simples.xml"
    )
    root = etree.parse(caminho).getroot()
    for sig in root.findall(f"{{{DS}}}Signature"):
        root.remove(sig)
    inf = root.find("{*}infDPS")
    sem_assinatura = etree.tostring(root)
    # A amostra da nfelib já diverge do XSD v1.01 (cLocEmi fora de ordem) mesmo sem
    # assinatura; o que importa é que a Signature não acrescente nenhum erro.
    erros_antes = Dps.schema_validation(sem_assinatura.decode("utf-8"))
    out = assinar(sem_assinatura, inf.get("Id"), cert)
    assert Dps.schema_validation(out.decode("utf-8")) == erros_antes
