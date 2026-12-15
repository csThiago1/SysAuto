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


def _cliente_api(papel: str, settings) -> "APIClient":
    """APIClient autenticado com o papel dado, apontando para o domínio do tenant de teste."""
    import hashlib

    from rest_framework.test import APIClient

    from apps.authentication.models import GlobalUser

    settings.ALLOWED_HOSTS = [*settings.ALLOWED_HOSTS, "tenant.test.com"]
    email = f"{papel.lower()}-proprio@example.com"
    user = GlobalUser.objects.create_user(
        email=email,
        password="test123",
        name=f"Teste {papel}",
        email_hash=hashlib.sha256(email.encode()).hexdigest(),
    )
    client = APIClient()
    client.defaults["SERVER_NAME"] = "tenant.test.com"
    client.defaults["HTTP_HOST"] = "tenant.test.com"
    client.force_authenticate(user=user, token={"role": papel})
    return client


@pytest.fixture
def admin_client(tenant, settings):
    """Cliente da API autenticado como ADMIN."""
    return _cliente_api("ADMIN", settings)


@pytest.fixture
def manager_client(tenant, settings):
    """Cliente da API autenticado como MANAGER."""
    return _cliente_api("MANAGER", settings)


@pytest.fixture
def empresa_teste(fiscal_config):
    """Empresa com o mesmo CNPJ do ``fiscal_config``."""
    from apps.pricing_profile.models import Empresa

    return Empresa.objects.create(
        cnpj=fiscal_config.cnpj,
        nome_fantasia="DS Car Teste",
        razao_social="DS Car Homologação Ltda",
    )


@pytest.fixture
def certificado_ativo(empresa_teste, pfx_teste):
    """Certificado A1 válido já salvo e ativo para a ``empresa_teste``."""
    from apps.fiscal.proprio.certificado import salvar_certificado

    return salvar_certificado(empresa_teste, *pfx_teste)


@pytest.fixture
def certificado_vencido_salvo(empresa_teste, pfx_vencido):
    """Certificado vencido gravado direto no ORM (``salvar_certificado`` recusa vencido)."""
    import base64

    from apps.fiscal.models import CertificadoDigital
    from apps.fiscal.proprio.certificado import carregar_pfx

    pfx, senha = pfx_vencido
    c = carregar_pfx(pfx, senha)
    return CertificadoDigital.objects.create(
        empresa=empresa_teste,
        pfx=base64.b64encode(pfx).decode(),
        senha=senha,
        titular_cnpj=c.cnpj,
        titular_nome=c.nome,
        valido_de=c.valido_de,
        valido_ate=c.valido_ate,
        ativo=True,
    )


@pytest.fixture
def os_particular(tenant):
    """OS de cliente particular com destinatário PF (CPF) e endereço em Manaus."""
    from decimal import Decimal

    from apps.persons.models import Person, PersonAddress, PersonDocument, PersonRole
    from apps.service_orders.models import ServiceOrder, ServiceOrderStatus

    pessoa = Person.objects.create(person_kind="PF", full_name="Cliente Fiscal Proprio")
    PersonRole.objects.create(person=pessoa, role="CLIENT")
    PersonDocument.objects.create(
        person=pessoa, doc_type="CPF", value="12345678909", is_primary=True
    )
    PersonAddress.objects.create(
        person=pessoa,
        street="Av. Djalma Batista",
        number="1661",
        neighborhood="Chapada",
        city="Manaus",
        state="AM",
        zip_code="69050010",
        municipio_ibge="1302603",
        is_primary=True,
    )
    ordem = ServiceOrder.objects.create(
        number=9801,
        plate="PRP9801",
        customer=pessoa,
        customer_name=pessoa.full_name,
        customer_type="private",
        status=ServiceOrderStatus.REPAIR,
        services_total=Decimal("250.00"),
        parts_total=Decimal("0.00"),
    )
    ordem.destinatario = pessoa  # atributo de runtime lido pelo builder (como nos testes MVP)
    return ordem


@pytest.fixture
def payload_particular(fiscal_config, os_particular) -> dict:
    """Payload do ``ManausNfseBuilder.build`` para a ``os_particular``."""
    from apps.fiscal.services.manaus_nfse import ManausNfseBuilder

    return ManausNfseBuilder.build(os_particular, fiscal_config, "ref-teste")
