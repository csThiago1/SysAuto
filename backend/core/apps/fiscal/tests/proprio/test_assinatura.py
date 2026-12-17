"""Testes da assinatura XMLDSig enveloped (emissão própria)."""
import base64
import hashlib
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from lxml import etree

from apps.fiscal.proprio.assinatura import DECLARACAO_XML, assinar
from apps.fiscal.proprio.certificado import carregar_pfx

DS = "http://www.w3.org/2000/09/xmldsig#"
ENV = "http://www.w3.org/2000/09/xmldsig#enveloped-signature"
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
    assert digest == hashlib_fn(etree.tostring(alvo, method="c14n", exclusive=True)).digest()
    valor = base64.b64decode(sig.find(f"{{{DS}}}SignatureValue").text)
    cert.certificate.public_key().verify(
        valor,
        etree.tostring(info, method="c14n", exclusive=True),
        padding.PKCS1v15(),
        hash_cls(),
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


def test_c14n_exclusiva_nos_dois_algoritmos(pfx_teste):
    cert = carregar_pfx(*pfx_teste)
    exc = "http://www.w3.org/2001/10/xml-exc-c14n#"
    for algoritmo in ("sha1", "sha256"):
        sig = etree.fromstring(assinar(XML, "DPS1", cert, algoritmo))[-1]
        algs = [e.get("Algorithm") for e in sig.iter(f"{{{DS}}}CanonicalizationMethod",
                                                     f"{{{DS}}}Transform")]
        assert algs == [exc, ENV, exc]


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


def test_xml_assinado_comeca_pela_declaracao_e_a_assinatura_confere(pfx_teste):
    cert = carregar_pfx(*pfx_teste)
    out = assinar(XML, "DPS1", cert)
    assert out.startswith(b'<?xml version="1.0" encoding="UTF-8"?><DPS ')
    assert out.count(b"<?xml") == 1
    _verificar(out, cert, hashes.SHA1, hashlib.sha1)


def test_xml_com_declaracao_na_entrada_nao_duplica(pfx_teste):
    cert = carregar_pfx(*pfx_teste)
    out = assinar(b"<?xml version='1.0' encoding='UTF-8'?>" + XML, "DPS1", cert)
    assert out.startswith(DECLARACAO_XML + b"<DPS ")
    assert out.count(b"<?xml") == 1


@pytest.mark.django_db
def test_dps_assinada_valida_no_xsd_1_02(pfx_teste, payload_particular):
    from apps.fiscal.proprio.dps import Dps, _esquema, montar_dps

    cert = carregar_pfx(*pfx_teste)
    dps = montar_dps(payload_particular, "homologacao")
    out = assinar(dps.to_xml().encode(), dps.infDPS.Id, cert)
    xsd = _esquema(Dps.esquema)
    assert xsd.validate(etree.fromstring(out)), xsd.error_log
    _verificar(out, cert, hashes.SHA1, hashlib.sha1)
