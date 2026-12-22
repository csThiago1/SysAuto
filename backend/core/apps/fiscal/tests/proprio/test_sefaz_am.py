"""Testes da configuração do emissor e do transporte da SEFAZ-AM (sem rede)."""
import hashlib
import ssl
from pathlib import Path

import pytest
from lxml import etree

from apps.fiscal.proprio import sefaz_am
from apps.fiscal.proprio.sefaz_soap import validar_xsd

NS = "http://www.portalfiscal.inf.br/nfe"
SHA_RAIZ = "6E0BFF069A26994C15DE2C4888CC54AF84882E5495B7FBF66BE9CCFFEC7489F6"
ESQUEMAS = Path(sefaz_am.__file__).parent / "esquemas"


class RespostaFalsa:
    def __init__(self, content: bytes) -> None:
        self.status_code, self.content = 200, content


class SessaoFalsa:
    def __init__(self, content: bytes) -> None:
        self.resposta, self.chamadas = RespostaFalsa(content), []

    def post(self, url, data=None, headers=None, timeout=None, **kw):
        self.chamadas.append((url, data, headers, kw))
        return self.resposta


def test_url_por_modelo_e_ambiente():
    assert sefaz_am.url("55", "homologacao", "autorizacao") == (
        "https://homnfe.sefaz.am.gov.br/services2/services/NfeAutorizacao4"
    )
    assert sefaz_am.url("65", "homologacao", "autorizacao") == (
        "https://homnfce.sefaz.am.gov.br/nfce-services/services/NfeAutorizacao4"
    )
    assert sefaz_am.url("55", "producao", "consulta").endswith("/services2/services/NfeConsulta4")
    assert sefaz_am.url("65", "homologacao", "consulta").endswith("/NfeConsulta4")


def test_cadeia_contem_raiz_icp():
    import certifi

    def shas(caminho: str) -> set[str]:
        blocos = Path(caminho).read_text().split("-----BEGIN CERTIFICATE-----")[1:]
        return {
            hashlib.sha256(
                ssl.PEM_cert_to_DER_cert(
                    "-----BEGIN CERTIFICATE-----" + b.split("-----END CERTIFICATE-----")[0]
                    + "-----END CERTIFICATE-----\n"
                )
            ).hexdigest().upper()
            for b in blocos
        }

    bundle = shas(sefaz_am.cadeia_ca())
    assert SHA_RAIZ in bundle
    # ISRG Root YR assinada pela X1: o AN de produção (www.nfe.fazenda.gov.br) depende dela
    assert "072639D0B140D5BFFAE16AD9C3F6CC6086040621F51EE61A6D46A8915C07CF76" in bundle
    assert shas(certifi.where()) <= bundle


def test_cadeia_ca_refaz_o_arquivo_apagado():
    primeiro = Path(sefaz_am.cadeia_ca())
    primeiro.unlink()
    segundo = Path(sefaz_am.cadeia_ca())
    assert segundo.exists() and segundo.stat().st_size > 0


def test_status_servico_le_cstat():
    ret = (
        f'<retConsStatServ xmlns="{NS}" versao="4.00"><tpAmb>2</tpAmb><verAplic>AM</verAplic>'
        "<cStat>107</cStat><xMotivo>Servico em Operacao</xMotivo><cUF>13</cUF>"
        "<dhRecbto>2026-12-18T10:00:00-04:00</dhRecbto></retConsStatServ>"
    )
    wsdl = "http://www.portalfiscal.inf.br/nfe/wsdl/NFeStatusServico4"
    sessao = SessaoFalsa(
        (
            '<soap:Envelope xmlns:soap="http://www.w3.org/2003/05/soap-envelope"><soap:Body>'
            f'<nfeResultMsg xmlns="{wsdl}">{ret}</nfeResultMsg></soap:Body></soap:Envelope>'
        ).encode()
    )
    config = type("C", (), {"environment": "homologacao"})()
    assert sefaz_am.status_servico(config, "55", sessao) == ("107", "Servico em Operacao")
    url, data, headers, kw = sessao.chamadas[0]
    assert url.endswith("/services2/services/NfeStatusServico4")
    assert kw["verify"] == sefaz_am.cadeia_ca()
    pedido = etree.fromstring(data).xpath("//*[local-name()='consStatServ']")[0]
    xsd = ESQUEMAS / "nfe_v4_00" / "consStatServ_v4.00.xsd"
    assert validar_xsd(etree.tostring(pedido), xsd) == []


def test_todos_os_xsd_compilam():
    arquivos = [
        x
        for pasta in ("nfe_v4_00", "nfe_canc_v1_00", "nfe_cce_v1_00")
        for x in (ESQUEMAS / pasta).glob("*.xsd")
    ]
    assert len(arquivos) == 36
    for x in arquivos:
        etree.XMLSchema(etree.parse(str(x)))
    for caminho in (
        sefaz_am.XSD_ENVI_NFE, sefaz_am.XSD_CONS_SIT, sefaz_am.XSD_INUT,
        sefaz_am.XSD_ENV_CANC, sefaz_am.XSD_ENV_CCE,
    ):
        assert Path(caminho).exists()


@pytest.mark.django_db
def test_csc_criptografado(fiscal_config):
    from django.db import connection

    from apps.fiscal.models import FiscalConfigModel

    fiscal_config.csc, fiscal_config.csc_id = "SEGREDO-CSC-123", "000001"
    fiscal_config.save()
    tabela = FiscalConfigModel._meta.db_table
    with connection.cursor() as cur:
        cur.execute(f"SELECT csc FROM {tabela} WHERE id = %s", [fiscal_config.pk])
        bruto = cur.fetchone()[0]
    assert "SEGREDO-CSC-123" not in bruto
    assert FiscalConfigModel.objects.get(pk=fiscal_config.pk).csc == "SEGREDO-CSC-123"
    assert fiscal_config.serie_nfe == "2" and fiscal_config.serie_nfce == "2"
