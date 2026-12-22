"""Testes do transporte SOAP/mTLS da NF-e (sem rede)."""
import os
from pathlib import Path
import stat

import pytest
import requests
from lxml import etree

from apps.fiscal.proprio.certificado import carregar_pfx
from apps.fiscal.proprio.mtls import SessaoMtls
from apps.fiscal.proprio.sefaz_soap import (
    XSD_DIST,
    FalhaTransporte,
    chamar_soap,
    validar_xsd,
)

NS = "http://www.portalfiscal.inf.br/nfe"
WSDL = "http://www.portalfiscal.inf.br/nfe/wsdl/NFeDistribuicaoDFe"
DIST = (
    f'<distDFeInt xmlns="{NS}" versao="1.01"><tpAmb>2</tpAmb><cUFAutor>13</cUFAutor>'
    "<CNPJ>06637044000103</CNPJ><distNSU><ultNSU>000000000000000</ultNSU></distNSU>"
    "</distDFeInt>"
)


class RespostaFalsa:
    def __init__(self, status=200, content=b""):
        self.status_code, self.content = status, content


class SessaoFalsa:
    def __init__(self, resposta=None, erro=None):
        self.resposta, self.erro, self.chamadas = resposta, erro, []

    def post(self, url, data=None, headers=None, timeout=None):
        self.chamadas.append((url, data, headers, timeout))
        if self.erro:
            raise self.erro
        return self.resposta


def _soap(corpo: str) -> bytes:
    return (
        '<soap:Envelope xmlns:soap="http://www.w3.org/2003/05/soap-envelope"><soap:Body>'
        f"{corpo}</soap:Body></soap:Envelope>"
    ).encode()


RET = f'<retDistDFeInt xmlns="{NS}" versao="1.01"><cStat>137</cStat></retDistDFeInt>'


def test_soap_envelope_e_retorno():
    s = SessaoFalsa(RespostaFalsa(200, _soap(
        f'<nfeDistDFeInteresseResponse xmlns="{WSDL}"><nfeDistDFeInteresseResult>'
        f"{RET}</nfeDistDFeInteresseResult></nfeDistDFeInteresseResponse>"
    )))
    el = chamar_soap(s, "https://x/ws", "nfeDistDFeInteresse", WSDL, DIST.encode(),
                     envolver_em="nfeDistDFeInteresse")
    assert etree.QName(el).localname == "retDistDFeInt"
    url, data, headers, timeout = s.chamadas[0]
    assert headers["Content-Type"] == (
        f'application/soap+xml; charset=utf-8; action="{WSDL}/nfeDistDFeInteresse"'
    )
    assert timeout == (10, 60)
    corpo = etree.fromstring(data)
    assert corpo.xpath("//*[local-name()='nfeDistDFeInteresse']"
                       "/*[local-name()='nfeDadosMsg']/*[local-name()='distDFeInt']")


def test_soap_sem_envolver_le_nfe_result_msg():
    s = SessaoFalsa(RespostaFalsa(200, _soap(
        f'<nfeResultMsg xmlns="{WSDL}"><retEnvEvento xmlns="{NS}"/></nfeResultMsg>'
    )))
    el = chamar_soap(s, "https://x/ws", "nfeRecepcaoEvento", WSDL, b"<a/>", envolver_em=None)
    assert etree.QName(el).localname == "retEnvEvento"
    assert not etree.fromstring(s.chamadas[0][1]).xpath("//*[local-name()='nfeDistDFeInteresse']")


def test_soap_fault_vira_falha_transporte():
    s = SessaoFalsa(RespostaFalsa(200, _soap(
        "<soap:Fault><soap:Reason><soap:Text>Detalhe tecnico</soap:Text></soap:Reason></soap:Fault>"
    ).replace(b"<soap:Fault>", b"<soap:Fault xmlns:soap='http://www.w3.org/2003/05/soap-envelope'>")))
    with pytest.raises(FalhaTransporte) as e:
        chamar_soap(s, "u", "a", WSDL, b"<a/>", envolver_em=None)
    assert "Detalhe tecnico" not in str(e.value)


def test_timeout_vira_falha_transporte():
    with pytest.raises(FalhaTransporte):
        chamar_soap(SessaoFalsa(erro=requests.Timeout("segredo")), "u", "a", WSDL, b"<a/>",
                    envolver_em=None)


def test_http_500_vira_falha_transporte():
    with pytest.raises(FalhaTransporte) as e:
        chamar_soap(SessaoFalsa(RespostaFalsa(500, b"boom")), "u", "a", WSDL, b"<a/>",
                    envolver_em=None)
    assert "boom" not in str(e.value)


def test_retorno_ilegivel_vira_falha_transporte():
    with pytest.raises(FalhaTransporte):
        chamar_soap(SessaoFalsa(RespostaFalsa(200, b"<nao-xml")), "u", "a", WSDL, b"<a/>",
                    envolver_em=None)


def test_xsd_dist_valida_e_recusa():
    assert validar_xsd(DIST.encode(), XSD_DIST) == []
    assert validar_xsd(DIST.replace("06637044000103", "123").encode(), XSD_DIST)


def test_sessao_mtls_apaga_pem(pfx_teste):
    cert = carregar_pfx(*pfx_teste)
    with SessaoMtls(cert) as m:
        caminhos = list(m.session.cert)
        assert all(os.path.exists(c) and stat.S_IMODE(os.stat(c).st_mode) == 0o600
                   for c in caminhos)
        from apps.fiscal.proprio.sefaz_am import cadeia_ca

        assert m.session.verify == cadeia_ca()
    assert not any(os.path.exists(c) for c in caminhos)
    m.close()  # idempotente


AMOSTRA_AN = Path(__file__).parent / "amostras" / "soap_an_recepcao_evento_573.xml"


def _ret_de(corpo: bytes):
    s = SessaoFalsa(RespostaFalsa(200, corpo))
    return chamar_soap(s, "https://x/ws", "op", WSDL, DIST.encode(), envolver_em=None)


def test_retorno_real_do_an_com_result_direto_no_body():
    el = _ret_de(AMOSTRA_AN.read_bytes())
    ns = {"n": NS}
    assert etree.QName(el).localname == "retEnvEvento"
    assert el.xpath("n:cStat", namespaces=ns)[0].text == "128"
    assert el.xpath("n:retEvento/n:infEvento/n:cStat", namespaces=ns)[0].text == "573"


def test_retorno_distdfe_continua_lendo():
    el = _ret_de(_soap(
        f'<nfeDistDFeInteresseResponse xmlns="{WSDL}"><nfeDistDFeInteresseResult>'
        f"{RET}</nfeDistDFeInteresseResult></nfeDistDFeInteresseResponse>"
    ))
    assert etree.QName(el).localname == "retDistDFeInt"


def test_retorno_nfe_result_msg_continua_lendo():
    el = _ret_de(_soap(f'<nfeResultMsg xmlns="{WSDL}">{RET}</nfeResultMsg>'))
    assert etree.QName(el).localname == "retDistDFeInt"


def test_body_sem_ret_e_falha():
    with pytest.raises(FalhaTransporte, match="ilegível"):
        _ret_de(_soap(f'<outraCoisa xmlns="{WSDL}"/>'))
