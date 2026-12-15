"""Certificado digital A1 (PKCS#12) por empresa: leitura, validação e armazenamento.

O PFX e a senha ficam apenas criptografados no banco; nunca vão para log, resposta da API
ou payload de evento fiscal.
"""
import base64
import logging
import re
from dataclasses import dataclass
from datetime import datetime

from cryptography import x509
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID
from django.db import transaction
from django.utils import timezone

from apps.fiscal.exceptions import FiscalValidationError
from apps.fiscal.models import CertificadoDigital, FiscalConfigModel
from apps.pricing_profile.models import Empresa

logger = logging.getLogger(__name__)

_CNPJ_NO_CN = re.compile(r"^\d{14}$")


class CertificadoInvalido(FiscalValidationError):
    """Certificado recusado; a mensagem já está pronta para o usuário."""


@dataclass(frozen=True)
class CertificadoCarregado:
    """Certificado A1 aberto, pronto para assinar."""

    private_key: RSAPrivateKey
    certificate: x509.Certificate
    cnpj: str
    nome: str
    valido_de: datetime
    valido_ate: datetime


def _data(dt: datetime) -> str:
    return timezone.localtime(dt).strftime("%d/%m/%Y")


def carregar_pfx(pfx: bytes, senha: str) -> CertificadoCarregado:
    """Abre um PKCS#12 e extrai chave, certificado, CNPJ do titular e validade.

    Args:
        pfx: Bytes DER do arquivo .pfx/.p12.
        senha: Senha do arquivo.

    Returns:
        O certificado carregado.

    Raises:
        CertificadoInvalido: senha errada, arquivo inválido ou certificado sem CNPJ.
    """
    try:
        chave, cert, _ = pkcs12.load_key_and_certificates(pfx, senha.encode())
    except ValueError as exc:
        # O cryptography usa ValueError tanto para senha errada quanto para arquivo inválido.
        if "password" in str(exc).lower() or "mac" in str(exc).lower():
            raise CertificadoInvalido("Senha do certificado incorreta.") from None
        raise CertificadoInvalido("Arquivo não é um certificado A1 válido.") from None
    except Exception:
        logger.warning("Falha inesperada ao abrir PKCS#12")
        raise CertificadoInvalido("Arquivo não é um certificado A1 válido.") from None
    if chave is None or cert is None or not isinstance(chave, RSAPrivateKey):
        raise CertificadoInvalido("Arquivo não é um certificado A1 válido.")

    atributos = cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
    cn = str(atributos[0].value) if atributos else ""
    cnpj = cn.rsplit(":", 1)[-1] if ":" in cn else ""
    if not _CNPJ_NO_CN.match(cnpj):
        raise CertificadoInvalido("Certificado sem CNPJ (não é e-CNPJ).")
    return CertificadoCarregado(
        private_key=chave,
        certificate=cert,
        cnpj=cnpj,
        nome=cn.rsplit(":", 1)[0][:200],
        valido_de=cert.not_valid_before_utc,
        valido_ate=cert.not_valid_after_utc,
    )


@transaction.atomic
def salvar_certificado(empresa: Empresa, pfx: bytes, senha: str) -> CertificadoDigital:
    """Valida e grava o A1 da empresa, desativando o anterior.

    Raises:
        CertificadoInvalido: arquivo/senha inválidos, CNPJ diferente da empresa ou vencido.
    """
    c = carregar_pfx(pfx, senha)
    if c.cnpj != empresa.cnpj:
        raise CertificadoInvalido(
            f"Este certificado é do CNPJ {c.cnpj}, não da empresa {empresa.nome_fantasia}."
        )
    if c.valido_ate <= timezone.now():
        raise CertificadoInvalido(f"Certificado vencido em {_data(c.valido_ate)}.")
    CertificadoDigital.objects.filter(empresa=empresa, ativo=True).update(ativo=False)
    novo = CertificadoDigital.objects.create(
        empresa=empresa,
        pfx=base64.b64encode(pfx).decode("ascii"),
        senha=senha,
        titular_cnpj=c.cnpj,
        titular_nome=c.nome,
        valido_de=c.valido_de,
        valido_ate=c.valido_ate,
        ativo=True,
    )
    logger.info("Certificado A1 salvo: empresa=%s cnpj=%s", empresa.pk, c.cnpj)
    return novo


def certificado_do_emissor(config: FiscalConfigModel) -> CertificadoCarregado:
    """Carrega o A1 ativo do CNPJ emissor.

    Raises:
        CertificadoInvalido: sem certificado ativo, vencido ou ilegível.
    """
    registro = (
        CertificadoDigital.objects.filter(empresa__cnpj=config.cnpj, ativo=True)
        .select_related("empresa")
        .first()
    )
    if registro is None:
        raise CertificadoInvalido(f"Nenhum certificado digital ativo para o CNPJ {config.cnpj}.")
    if registro.valido_ate <= timezone.now():
        raise CertificadoInvalido(
            f"Certificado do CNPJ {config.cnpj} vencido em {_data(registro.valido_ate)}."
        )
    return carregar_pfx(base64.b64decode(registro.pfx), registro.senha)
