"""Manifestação do destinatário (sessão falsa, sem rede)."""
import base64
import hashlib

import pytest
from django.core.files.storage import default_storage
from lxml import etree

from apps.authentication.models import GlobalUser
from apps.fiscal.models import EventoNotaRecebida, NotaRecebida
from apps.fiscal.proprio.assinatura import NS_NFE, assinar
from apps.fiscal.proprio.certificado import carregar_pfx
from apps.fiscal.proprio.manifestacao import (
    URL_EVENTO,
    ManifestacaoRecusada,
    ciencia_automatica,
    manifestar,
)
from apps.fiscal.proprio.sefaz_soap import XSD_ENV_EVENTO, validar_xsd

WSDL = "http://www.portalfiscal.inf.br/nfe/wsdl/NFeRecepcaoEvento4"
DS = "http://www.w3.org/2000/09/xmldsig#"
CHAVE = "13261211111111000111550010000001231000001230"
CHAVE2 = "13261211111111000111550010000009991000009990"


def _ret(chaves, tp="210210", cstat_ev="135", cstat_lote="128", motivo="Evento registrado") -> bytes:
    evs = "".join(
        f'<retEvento versao="1.00"><infEvento><tpAmb>2</tpAmb><verAplic>AN</verAplic>'
        f"<cOrgao>91</cOrgao><cStat>{cstat_ev}</cStat><xMotivo>{motivo}</xMotivo>"
        f"<chNFe>{c}</chNFe><tpEvento>{tp}</tpEvento><nSeqEvento>1</nSeqEvento>"
        f"<dhRegEvento>2026-12-18T10:00:00-04:00</dhRegEvento><nProt>891000000000001</nProt>"
        f"</infEvento></retEvento>"
        for c in chaves
    )
    ret = (
        f'<retEnvEvento xmlns="{NS_NFE}" versao="1.00"><idLote>1</idLote><tpAmb>2</tpAmb>'
        f"<verAplic>AN</verAplic><cOrgao>91</cOrgao><cStat>{cstat_lote}</cStat>"
        f"<xMotivo>Lote processado</xMotivo>{evs if cstat_lote == '128' else ''}</retEnvEvento>"
    )
    return (
        '<soap:Envelope xmlns:soap="http://www.w3.org/2003/05/soap-envelope"><soap:Body>'
        f'<nfeResultMsg xmlns="{WSDL}">{ret}</nfeResultMsg></soap:Body></soap:Envelope>'
    ).encode()


class _Resp:
    status_code = 200

    def __init__(self, content: bytes) -> None:
        self.content = content


class SessaoFalsa:
    def __init__(self, *respostas: bytes) -> None:
        self.respostas, self.chamadas = list(respostas), []

    def post(self, url, data=None, headers=None, timeout=None):
        self.chamadas.append((url, data))
        return _Resp(self.respostas.pop(0))

    def enviado(self, i: int = 0) -> etree._Element:
        return etree.fromstring(self.chamadas[i][1]).xpath("//*[local-name()='envEvento']")[0]


@pytest.fixture(autouse=True)
def storage(settings):
    settings.STORAGES = {
        **settings.STORAGES,
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    }


@pytest.fixture
def usuario(db):
    return GlobalUser.objects.create_user(
        email="mdfe@example.com", password="x", name="Gerente",
        email_hash=hashlib.sha256(b"mdfe@example.com").hexdigest(),
    )


def _nota(config, chave=CHAVE, **kw) -> NotaRecebida:
    base = dict(
        tipo="nfe", ambiente=config.environment, empresa_cnpj=config.cnpj, chave=chave,
        situacao="autorizada", xml_completo=False,
    )
    return NotaRecebida.objects.create(**{**base, **kw})


def test_ciencia_monta_evento_valido_e_assinado(fiscal_config, certificado_ativo):
    nota = _nota(fiscal_config)
    s = SessaoFalsa(_ret([CHAVE]))
    r = manifestar(fiscal_config, [nota], "ciencia", usuario=None, session=s)
    assert [(x.ok, x.cstat, x.protocolo) for x in r] == [(True, "135", "891000000000001")]
    url, corpo = s.chamadas[0]
    assert url == URL_EVENTO["homologacao"]
    env = s.enviado()
    assert validar_xsd(etree.tostring(env), XSD_ENV_EVENTO) == []
    ns = {"n": NS_NFE, "d": DS}
    inf = env.xpath("//n:infEvento", namespaces=ns)[0]
    assert inf.get("Id") == "ID210210" + CHAVE + "01"
    assert inf.xpath("n:cOrgao", namespaces=ns)[0].text == "91"
    assert inf.xpath("n:tpAmb", namespaces=ns)[0].text == "2"
    assert inf.xpath("n:dhEvento", namespaces=ns)[0].text.endswith("-04:00")
    assert len(env.xpath("n:idLote", namespaces=ns)[0].text) == 15
    sig = inf.getnext()
    assert sig.tag == f"{{{DS}}}Signature"
    algs = {e.get("Algorithm") for e in sig.iter(f"{{{DS}}}CanonicalizationMethod")}
    assert algs == {"http://www.w3.org/TR/2001/REC-xml-c14n-20010315"}
    nota.refresh_from_db()
    assert nota.manifestacao == "ciencia" and nota.manifestacao_protocolo == "891000000000001"
    assert nota.manifestacao_em is not None
    ev = EventoNotaRecebida.objects.get(chave=CHAVE, tp_evento="210210")
    assert ev.origem == "manifestacao" and ev.nota == nota and ev.protocolo == "891000000000001"
    proc = etree.fromstring(default_storage.open(ev.caminho_xml).read())
    assert etree.QName(proc).localname == "procEventoNFe"
    assert [etree.QName(c).localname for c in proc] == ["evento", "retEvento"]


@pytest.mark.parametrize("evento", ["confirmacao", "desconhecimento", "nao_realizada"])
def test_conclusivo_sem_usuario_recusa_sem_rede(fiscal_config, certificado_ativo, evento):
    s = SessaoFalsa()
    with pytest.raises(ManifestacaoRecusada, match="só podem ser feitos por uma pessoa"):
        manifestar(fiscal_config, [_nota(fiscal_config)], evento, usuario=None,
                   justificativa="x" * 20, session=s)
    assert s.chamadas == []


def test_nao_realizada_exige_justificativa(fiscal_config, certificado_ativo, usuario):
    nota = _nota(fiscal_config)
    s = SessaoFalsa(_ret([CHAVE], tp="210240"))
    with pytest.raises(ManifestacaoRecusada):
        manifestar(fiscal_config, [nota], "nao_realizada", usuario=usuario,
                   justificativa="  " + "x" * 14 + "  ", session=s)
    assert s.chamadas == []
    r = manifestar(fiscal_config, [nota], "nao_realizada", usuario=usuario,
                   justificativa="x" * 15, session=s)
    assert r[0].ok
    xjust = s.enviado().xpath("//*[local-name()='xJust']")[0].text
    assert xjust == "x" * 15
    nota.refresh_from_db()
    assert nota.manifestacao == "nao_realizada" and nota.manifestacao_por == usuario
    assert nota.manifestacao_justificativa == "x" * 15


def test_nota_cancelada_nao_aceita_conclusiva(fiscal_config, certificado_ativo, usuario):
    nota = _nota(fiscal_config, situacao="cancelada")
    s = SessaoFalsa()
    with pytest.raises(ManifestacaoRecusada):
        manifestar(fiscal_config, [nota], "confirmacao", usuario=usuario, session=s)
    assert s.chamadas == []


def test_recusas_de_outro_cnpj_nfse_e_ja_conclusiva(fiscal_config, certificado_ativo, usuario):
    s = SessaoFalsa()
    for kw in (dict(empresa_cnpj="99999999000199"), dict(tipo="nfse"),
               dict(manifestacao="confirmada")):
        nota = _nota(fiscal_config, chave=CHAVE2, **kw)
        with pytest.raises(ManifestacaoRecusada):
            manifestar(fiscal_config, [nota], "confirmacao", usuario=usuario, session=s)
        nota.delete()
    nota = _nota(fiscal_config, manifestacao="ciencia")  # ciência repetida não sai
    with pytest.raises(ManifestacaoRecusada):
        manifestar(fiscal_config, [nota], "ciencia", usuario=None, session=s)
    assert s.chamadas == []


def test_573_e_tratado_como_feito(fiscal_config, certificado_ativo):
    nota = _nota(fiscal_config)
    s = SessaoFalsa(_ret([CHAVE], cstat_ev="573", motivo="Rejeicao: Duplicidade de evento"))
    r = manifestar(fiscal_config, [nota], "ciencia", usuario=None, session=s)
    assert r[0].ok and r[0].cstat == "573"
    nota.refresh_from_db()
    assert nota.manifestacao == "ciencia"


def test_ciencia_automatica_nao_repete(fiscal_config, certificado_ativo):
    _nota(fiscal_config)
    _nota(fiscal_config, chave=CHAVE2)
    _nota(fiscal_config, chave="1" * 44, xml_completo=True)  # já tem o XML: fora
    s = SessaoFalsa(_ret([CHAVE, CHAVE2]))
    assert ciencia_automatica(fiscal_config, session=s) == 2
    assert len(s.chamadas) == 1
    assert len(s.enviado().xpath("//*[local-name()='evento']")) == 2
    assert ciencia_automatica(fiscal_config, session=s) == 0
    assert len(s.chamadas) == 1


def test_rejeicao_mascara_cnpj(fiscal_config, certificado_ativo):
    nota = _nota(fiscal_config)
    s = SessaoFalsa(_ret([CHAVE], cstat_ev="650", motivo="CNPJ 12.345.678/0001-95 invalido"))
    r = manifestar(fiscal_config, [nota], "ciencia", usuario=None, session=s)
    assert not r[0].ok and r[0].cstat == "650"
    assert "***" in r[0].mensagem and "12.345.678" not in r[0].mensagem
    nota.refresh_from_db()
    assert nota.manifestacao == "sem"


def test_lote_rejeitado_marca_todas(fiscal_config, certificado_ativo):
    nota = _nota(fiscal_config)
    s = SessaoFalsa(_ret([], cstat_lote="215"))
    r = manifestar(fiscal_config, [nota], "ciencia", usuario=None, session=s)
    assert not r[0].ok and r[0].cstat == "215"


def test_assinatura_usa_c14n_inclusiva_de_verdade(pfx_teste):
    """Namespace herdado e não usado entra na forma inclusiva (e não na exclusiva)."""
    cert = carregar_pfx(*pfx_teste)
    xml = (
        f'<envEvento xmlns="{NS_NFE}" xmlns:x="urn:y"><evento><infEvento Id="ID1">'
        f"<a>1</a></infEvento></evento></envEvento>"
    ).encode()
    root = etree.fromstring(assinar(xml, "ID1", cert, "sha1", "inclusiva"))
    inf = root.xpath("//*[local-name()='infEvento']")[0]
    digest = base64.b64decode(root.xpath("//d:DigestValue", namespaces={"d": DS})[0].text)
    isolado = etree.fromstring(etree.tostring(inf, with_tail=False))  # lxml erra dentro da árvore
    incl = etree.tostring(isolado, method="c14n", exclusive=False)
    excl = etree.tostring(isolado, method="c14n", exclusive=True)
    assert b'xmlns:x="urn:y"' in incl and incl != excl
    assert digest == hashlib.sha1(incl).digest() != hashlib.sha1(excl).digest()


def test_ciencia_tardia_nao_desfaz_conclusiva(fiscal_config, certificado_ativo):
    nota = _nota(fiscal_config)
    NotaRecebida.objects.filter(pk=nota.pk).update(manifestacao="confirmada")
    s = SessaoFalsa(_ret([CHAVE]))
    nota.manifestacao = "sem"  # cópia velha em memória: a corrida
    manifestar(fiscal_config, [nota], "ciencia", usuario=None, session=s)
    nota.refresh_from_db()
    assert nota.manifestacao == "confirmada" and nota.manifestacao_protocolo == ""
    assert EventoNotaRecebida.objects.filter(chave=CHAVE, tp_evento="210210").exists()


def test_ciencia_recusada_nao_repete_em_24h(fiscal_config, certificado_ativo):
    _nota(fiscal_config)
    s = SessaoFalsa(_ret([CHAVE], cstat_ev="650", motivo="Rejeicao"))
    assert ciencia_automatica(fiscal_config, session=s) == 0
    n = NotaRecebida.objects.get(chave=CHAVE)
    assert n.manifestacao == "sem" and n.manifestacao_em is not None
    assert ciencia_automatica(fiscal_config, session=s) == 0
    assert len(s.chamadas) == 1


def test_dh_evento_vem_do_dh_reg_evento(fiscal_config, certificado_ativo):
    nota = _nota(fiscal_config)
    manifestar(fiscal_config, [nota], "ciencia", usuario=None, session=SessaoFalsa(_ret([CHAVE])))
    ev = EventoNotaRecebida.objects.get(chave=CHAVE)
    assert ev.dh_evento.isoformat() == "2026-12-18T14:00:00+00:00"


def test_xsd_invalido_nao_envia(fiscal_config, certificado_ativo):
    nota = _nota(fiscal_config, chave="123")
    s = SessaoFalsa()
    with pytest.raises(ManifestacaoRecusada, match="Evento inválido"):
        manifestar(fiscal_config, [nota], "ciencia", usuario=None, session=s)
    assert s.chamadas == []


def test_falha_de_transporte_marca_todas(fiscal_config, certificado_ativo):
    from apps.fiscal.proprio.sefaz_soap import FalhaTransporte

    class Quebrada:
        def post(self, *a, **k):
            import requests
            raise requests.Timeout()

    notas = [_nota(fiscal_config), _nota(fiscal_config, chave=CHAVE2)]
    r = manifestar(fiscal_config, notas, "ciencia", usuario=None, session=Quebrada())
    assert [x.ok for x in r] == [False, False] and "tente de novo" in r[0].mensagem


def test_ciencia_com_retorno_real_do_an_573(fiscal_config, certificado_ativo):
    from pathlib import Path

    chave = "13261210362513000104550010000000011123456789"  # chave da amostra real
    nota = _nota(fiscal_config, chave=chave)
    real = (Path(__file__).parent / "amostras" / "soap_an_recepcao_evento_573.xml").read_bytes()
    r = manifestar(fiscal_config, [nota], "ciencia", usuario=None, session=SessaoFalsa(real))
    assert r[0].ok and r[0].cstat == "573"
    nota.refresh_from_db()
    assert nota.manifestacao == "ciencia"
