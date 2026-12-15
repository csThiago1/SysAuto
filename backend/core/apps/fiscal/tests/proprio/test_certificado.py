"""Testes do certificado digital A1 por empresa (emissão própria)."""
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from apps.fiscal.models import CertificadoDigital
from apps.fiscal.proprio.certificado import (
    CertificadoInvalido,
    carregar_pfx,
    certificado_do_emissor,
    salvar_certificado,
)
from apps.pricing_profile.models import Empresa

URL = "/api/v1/fiscal/certificados/"


def test_carregar_pfx_le_cnpj_e_validade(pfx_teste):
    c = carregar_pfx(*pfx_teste)
    assert c.cnpj == "12345678000195"
    assert c.valido_ate > timezone.now()


def test_senha_errada_vira_mensagem_clara(pfx_teste):
    with pytest.raises(CertificadoInvalido, match="Senha do certificado incorreta."):
        carregar_pfx(pfx_teste[0], "errada")


def test_arquivo_lixo_nao_e_certificado():
    with pytest.raises(CertificadoInvalido, match="Arquivo não é um certificado A1 válido."):
        carregar_pfx(b"lixo", "x")


def test_salvar_recusa_cnpj_de_outra_empresa(tenant, pfx_outro_cnpj):
    empresa = Empresa.objects.create(
        cnpj="12345678000195", nome_fantasia="DS Car", razao_social="DS Car Ltda"
    )
    with pytest.raises(CertificadoInvalido, match="Este certificado é do CNPJ 11111111000111"):
        salvar_certificado(empresa, *pfx_outro_cnpj)
    assert CertificadoDigital.objects.count() == 0


def test_salvar_recusa_vencido(empresa_teste, pfx_vencido):
    with pytest.raises(CertificadoInvalido, match="Certificado vencido em"):
        salvar_certificado(empresa_teste, *pfx_vencido)


def test_novo_certificado_desativa_o_anterior(empresa_teste, pfx_teste):
    salvar_certificado(empresa_teste, *pfx_teste)
    salvar_certificado(empresa_teste, *pfx_teste)
    assert CertificadoDigital.objects.filter(ativo=True).count() == 1
    assert CertificadoDigital.objects.count() == 2


def test_certificado_do_emissor_sem_certificado(fiscal_config):
    with pytest.raises(
        CertificadoInvalido,
        match="Nenhum certificado digital ativo para o CNPJ 12345678000195.",
    ):
        certificado_do_emissor(fiscal_config)


def test_certificado_do_emissor_devolve_o_ativo(fiscal_config, certificado_ativo):
    assert certificado_do_emissor(fiscal_config).cnpj == "12345678000195"


def test_certificado_do_emissor_vencido(fiscal_config, certificado_vencido_salvo):
    with pytest.raises(CertificadoInvalido, match="Certificado do CNPJ 12345678000195 vencido em"):
        certificado_do_emissor(fiscal_config)


def _post(client, empresa, pfx, senha):
    return client.post(
        URL,
        {
            "empresa_id": str(empresa.id),
            "arquivo": SimpleUploadedFile("a1.pfx", pfx),
            "senha": senha,
        },
        format="multipart",
    )


def test_upload_api_nao_devolve_segredo(admin_client, empresa_teste, pfx_teste):
    resp = _post(admin_client, empresa_teste, *pfx_teste)
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert "pfx" not in body and "senha" not in body
    assert body["titular_cnpj"] == "12345678000195"
    assert body["empresa_id"] == str(empresa_teste.id)
    lista = admin_client.get(URL).json()
    itens = lista["results"] if isinstance(lista, dict) else lista
    assert len(itens) == 1 and "pfx" not in itens[0] and "senha" not in itens[0]


def test_upload_api_exige_admin(manager_client, empresa_teste, pfx_teste):
    resp = _post(manager_client, empresa_teste, *pfx_teste)
    assert resp.status_code == 403
    assert CertificadoDigital.objects.count() == 0


def test_upload_senha_errada_400(admin_client, empresa_teste, pfx_teste):
    resp = _post(admin_client, empresa_teste, pfx_teste[0], "errada")
    assert resp.status_code == 400
    assert resp.json()["arquivo"] == ["Senha do certificado incorreta."]
    assert CertificadoDigital.objects.count() == 0
