"""Assinatura XMLDSig enveloped (C14N exclusiva + RSA) para a DPS da NFS-e nacional.

Implementação própria com lxml + cryptography (erpbrasil.assinatura e signxml conflitam
com a versão de cryptography do projeto). A chave privada nunca é logada nem gravada.
"""
import base64
import hashlib
from typing import Literal

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.serialization import Encoding
from lxml import etree

from apps.fiscal.proprio.certificado import CertificadoCarregado

DS_NS = "http://www.w3.org/2000/09/xmldsig#"
# Sefin recusa (E0714) a c14n inclusiva; aceita a exclusiva (homologação de 16/12/2026).
C14N = "http://www.w3.org/2001/10/xml-exc-c14n#"
C14N_INCLUSIVA = "http://www.w3.org/TR/2001/REC-xml-c14n-20010315"
NS_NFE = "http://www.portalfiscal.inf.br/nfe"
ENVELOPED = "http://www.w3.org/2000/09/xmldsig#enveloped-signature"
# A Sefin exige a declaração com aspas duplas (sem ela: E1229); fica fora do elemento assinado.
DECLARACAO_XML = b'<?xml version="1.0" encoding="UTF-8"?>'

_ALGORITMOS = {
    "sha1": (
        "http://www.w3.org/2000/09/xmldsig#sha1",
        "http://www.w3.org/2000/09/xmldsig#rsa-sha1",
        hashlib.sha1,
        hashes.SHA1,
    ),
    "sha256": (
        "http://www.w3.org/2001/04/xmlenc#sha256",
        "http://www.w3.org/2001/04/xmldsig-more#rsa-sha256",
        hashlib.sha256,
        hashes.SHA256,
    ),
}


def _c14n(el: etree._Element, exclusiva: bool = True) -> bytes:
    # O C14N inclusivo do lxml num elemento dentro da árvore põe um xmlns="" falso nos netos
    # (SEFAZ-AM 202, AN de produção 297). Isolado, os namespaces herdados vêm declarados nele.
    isolado = etree.fromstring(etree.tostring(el, with_tail=False))
    return etree.tostring(isolado, method="c14n", exclusive=exclusiva, with_comments=False)


def _sub(pai: etree._Element, nome: str, texto: str | None = None, **attrs: str):
    el = etree.SubElement(pai, f"{{{DS_NS}}}{nome}", **attrs)
    if texto is not None:
        el.text = texto
    return el


def assinar(
    xml: bytes,
    ref_id: str,
    cert: CertificadoCarregado,
    algoritmo: Literal["sha1", "sha256"] = "sha1",
    c14n: Literal["exclusiva", "inclusiva"] = "exclusiva",
) -> bytes:
    """Assina o elemento com ``Id == ref_id`` e anexa a Signature como irmã dele.

    Args:
        xml: Documento XML (bytes).
        ref_id: Valor do atributo ``Id`` do elemento a assinar (ex.: ``infDPS``).
        cert: Certificado A1 carregado.
        algoritmo: ``"sha1"`` (padrão da NFS-e nacional) ou ``"sha256"``.
        c14n: ``"exclusiva"`` (NFS-e) ou ``"inclusiva"`` (eventos da NF-e).

    Returns:
        XML assinado em UTF-8, sem reformatação, começando por ``DECLARACAO_XML``.

    Raises:
        ValueError: Se não houver elemento com esse ``Id`` ou o algoritmo for inválido.
    """
    if algoritmo not in _ALGORITMOS:
        raise ValueError(f"Algoritmo de assinatura inválido: {algoritmo}")
    if c14n not in ("exclusiva", "inclusiva"):
        raise ValueError(f"C14N inválida: {c14n}")
    alg_digest, alg_sig, hash_fn, hash_cls = _ALGORITMOS[algoritmo]
    excl = c14n == "exclusiva"
    uri_c14n = C14N if excl else C14N_INCLUSIVA

    root = etree.fromstring(xml)
    alvos = root.xpath("//*[@Id=$i]", i=ref_id)
    if not alvos:
        raise ValueError(f"Elemento com Id={ref_id!r} não encontrado no XML.")
    alvo = alvos[0]
    pai = alvo.getparent()
    if pai is None:
        raise ValueError("O elemento assinado não pode ser a raiz do documento.")

    # Digest do elemento sem Signature (enveloped): a Signature ainda não existe.
    digest = base64.b64encode(hash_fn(_c14n(alvo, excl)).digest()).decode()

    sig = etree.SubElement(pai, f"{{{DS_NS}}}Signature", nsmap={None: DS_NS})
    info = _sub(sig, "SignedInfo")
    _sub(info, "CanonicalizationMethod", Algorithm=uri_c14n)
    _sub(info, "SignatureMethod", Algorithm=alg_sig)
    ref = _sub(info, "Reference", URI=f"#{ref_id}")
    transforms = _sub(ref, "Transforms")
    _sub(transforms, "Transform", Algorithm=ENVELOPED)
    _sub(transforms, "Transform", Algorithm=uri_c14n)
    _sub(ref, "DigestMethod", Algorithm=alg_digest)
    _sub(ref, "DigestValue", digest)

    assinatura = cert.private_key.sign(_c14n(info, excl), padding.PKCS1v15(), hash_cls())
    _sub(sig, "SignatureValue", base64.b64encode(assinatura).decode())
    key_info = _sub(sig, "KeyInfo")
    x509_data = _sub(key_info, "X509Data")
    der = cert.certificate.public_bytes(Encoding.DER)
    _sub(x509_data, "X509Certificate", base64.b64encode(der).decode())

    return DECLARACAO_XML + etree.tostring(root, encoding="UTF-8", xml_declaration=False)
