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


def _c14n_ref(el: etree._Element, exclusiva: bool = False) -> bytes:
    """C14N de referência: o elemento isolado (o lxml erra o inclusivo dentro da árvore)."""
    return etree.tostring(
        etree.fromstring(etree.tostring(el, with_tail=False)), method="c14n", exclusive=exclusiva
    )


C14N_INCL = "http://www.w3.org/TR/2001/REC-xml-c14n-20010315"
C14N_EXCL = "http://www.w3.org/2001/10/xml-exc-c14n#"
XML_EVENTO = (
    b'<evento xmlns="http://www.portalfiscal.inf.br/nfe" versao="1.00">'
    b'<infEvento Id="ID1"><x>1</x></infEvento></evento>'
)


def test_c14n_inclusiva_marca_algoritmo(pfx_teste):
    cert = carregar_pfx(*pfx_teste)
    root = etree.fromstring(assinar(XML_EVENTO, "ID1", cert, c14n="inclusiva"))
    info = root[-1].find(f"{{{DS}}}SignedInfo")
    assert info.find(f"{{{DS}}}CanonicalizationMethod").get("Algorithm") == C14N_INCL
    transforms = info.find(f"{{{DS}}}Reference/{{{DS}}}Transforms")
    assert [t.get("Algorithm") for t in transforms] == [ENV, C14N_INCL]
    # digest e assinatura conferem sobre o C14N inclusivo
    alvo = root.find("{*}infEvento")
    digest = base64.b64decode(info.find(f"{{{DS}}}Reference/{{{DS}}}DigestValue").text)
    assert digest == hashlib.sha1(_c14n_ref(alvo)).digest()
    valor = base64.b64decode(root[-1].find(f"{{{DS}}}SignatureValue").text)
    cert.certificate.public_key().verify(
        valor,
        _c14n_ref(info),
        padding.PKCS1v15(),
        hashes.SHA1(),
    )


def test_padrao_continua_exclusivo(pfx_teste):
    cert = carregar_pfx(*pfx_teste)
    root = etree.fromstring(assinar(XML, "DPS1", cert))
    info = root[-1].find(f"{{{DS}}}SignedInfo")
    assert info.find(f"{{{DS}}}CanonicalizationMethod").get("Algorithm") == C14N_EXCL


def test_c14n_inclusiva_sem_xmlns_vazio_nos_netos(pfx_teste):
    """Regressão do 297/202: o digest é o do infEvento canônico de verdade, montado à parte."""
    cert = carregar_pfx(*pfx_teste)
    ns = "http://www.portalfiscal.inf.br/nfe"
    inf = f'<infEvento Id="ID1"><detEvento versao="1.00"><descEvento>C</descEvento></detEvento></infEvento>'
    xml = f'<envEvento xmlns="{ns}"><evento versao="1.00">{inf}</evento></envEvento>'.encode()
    root = etree.fromstring(assinar(xml, "ID1", cert, c14n="inclusiva"))
    esperado = (
        f'<infEvento xmlns="{ns}" Id="ID1"><detEvento versao="1.00">'
        f"<descEvento>C</descEvento></detEvento></infEvento>"
    ).encode()
    digest = base64.b64decode(root.find(f".//{{{DS}}}DigestValue").text)
    assert digest == hashlib.sha1(esperado).digest()
