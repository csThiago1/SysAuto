"""Emite uma NFS-e de R$ 1,00 em homologação pelo emissor próprio (e cancela, se pedido).

Uso:
    python manage.py nfse_homologacao --cnpj 12345678000195 [--tomador-cnpj ...] [--cancelar]

Passa pelo mesmo ``FiscalService`` da produção. Nunca imprime certificado, senha ou payload.
"""
import logging
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django_tenants.utils import schema_context

logger = logging.getLogger(__name__)

DESCRICAO = "NFS-E DE TESTE EM HOMOLOGACAO"
JUSTIFICATIVA = "Nota de teste emitida em homologacao"


class Command(BaseCommand):
    """NFS-e de teste em homologação pelo emissor próprio."""

    help = "Emite uma NFS-e de teste (R$ 1,00, tomador = outra empresa do grupo) em homologação."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--cnpj", required=True, help="CNPJ do emissor (14 dígitos).")
        parser.add_argument(
            "--tomador-cnpj", help="CNPJ do tomador (padrão: outro emissor do grupo)."
        )
        parser.add_argument("--cancelar", action="store_true", help="Cancela se autorizada.")
        parser.add_argument("--schema", default="tenant_dscar", help="Schema do tenant.")

    def handle(self, *args: Any, **opts: Any) -> None:
        with schema_context(opts["schema"]):
            self._rodar(opts["cnpj"], opts["cancelar"], opts.get("tomador_cnpj"))

    def _rodar(self, cnpj: str, cancelar: bool, tomador_cnpj: str | None = None) -> None:
        from apps.fiscal.models import FiscalConfigModel
        from apps.fiscal.services.fiscal_service import FiscalService

        try:
            config = FiscalService.get_config(cnpj)
        except FiscalConfigModel.DoesNotExist:
            raise CommandError(f"Nenhum emissor fiscal ativo para o CNPJ {cnpj}.")
        if config.environment != "homologacao":
            raise CommandError("Só roda em homologação.")

        # A Receita recusa prestador igual ao tomador (E0202): usa outra empresa do grupo.
        outros = FiscalConfigModel.objects.filter(is_active=True).exclude(pk=config.pk)
        if tomador_cnpj:
            outros = outros.filter(cnpj=tomador_cnpj)
        config_tomador = outros.order_by("pk").first()
        if config_tomador is None:
            raise CommandError(
                "Informe --tomador-cnpj de outro emissor do grupo: "
                "a Receita não aceita prestador igual ao tomador."
            )
        dados = {
            "destinatario_id": self._tomador(config_tomador).pk,
            "itens": [{"descricao": DESCRICAO, "quantidade": 1, "valor_unitario": "1.00"}],
            "discriminacao": DESCRICAO,
            "manual_reason": "Nota de teste em homologação",
        }
        try:
            doc = FiscalService.emit_manual_nfse(dados, user=None, config=config)
        except Exception as exc:  # o service reverte o documento; só a mensagem é segura
            logger.warning("nfse_homologacao: emissão falhou: %s", exc)
            raise CommandError(f"Emissão falhou ({type(exc).__name__}): {exc}")

        self._imprime(doc)
        if cancelar:
            if doc.status != "authorized":
                self.stdout.write("Não cancelada: a nota não foi autorizada.")
                return
            doc = FiscalService.cancel(doc, JUSTIFICATIVA)
            self.stdout.write(f"Cancelamento: status={doc.status}")

    def _imprime(self, doc: Any) -> None:
        self.stdout.write(f"Status: {doc.status}")
        self.stdout.write(f"Chave: {doc.key}")
        self.stdout.write(f"XML: {doc.caminho_xml}")
        if doc.status in ("rejected", "pending"):
            erro = doc.mensagem_sefaz or doc.natureza_rejeicao or doc.ultima_resposta
            self.stdout.write(f"Erro: {erro}")

    @staticmethod
    def _tomador(config: Any) -> Any:
        """Pessoa do CNPJ de ``config`` (reaproveita a existente)."""
        from apps.persons.models import Person, PersonAddress, PersonDocument
        from apps.persons.utils import sha256_hex

        d = "".join(c for c in config.cnpj if c.isdigit())
        formas = {d, f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"}  # com e sem máscara
        achado = PersonDocument.objects.filter(
            doc_type="CNPJ", value_hash__in={sha256_hex(f) for f in formas}
        ).first()
        pessoa = achado.person if achado else Person.objects.create(
            person_kind="PJ", full_name=config.razao_social
        )
        if not achado:
            PersonDocument.objects.create(
                person=pessoa, doc_type="CNPJ", value=d, is_primary=True
            )
        if not pessoa.addresses.filter(municipio_ibge__gt="").exists():
            e = config.endereco or {}
            PersonAddress.objects.create(
                person=pessoa, street=e.get("logradouro", ""), number=e.get("numero", ""),
                neighborhood=e.get("bairro", ""), city=e.get("cidade", ""),
                state=e.get("uf", ""), zip_code=e.get("cep", ""),
                municipio_ibge=e.get("codigo_ibge_municipio", ""), is_primary=True,
            )
        return pessoa
