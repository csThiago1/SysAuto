"""Sincroniza as notas recebidas e manda a ciência da operação em homologação.

Uso:
    python manage.py manifesto_homologacao --cnpj 06637044000103 [--schema tenant_dscar]
        [--so-nfse] [--ciencia-chave CHAVE_44_DIGITOS]

Passa pelos mesmos serviços da produção. Nunca imprime XML, certificado ou payload.
"""
import logging
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db.models import Count
from django_tenants.utils import schema_context

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    """Teste real do manifesto de notas em homologação."""

    help = "Sincroniza notas recebidas (NF-e/NFS-e) e, se pedido, manda a ciência de uma chave."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--cnpj", required=True, help="CNPJ do emissor (14 dígitos).")
        parser.add_argument("--schema", default="tenant_dscar", help="Schema do tenant.")
        parser.add_argument("--so-nfse", action="store_true", help="Só a NFS-e (ADN).")
        parser.add_argument("--ciencia-chave", help="Manda a ciência desta chave de NF-e (cria uma NotaRecebida mínima "
            "em homologação se não existir).")

    def handle(self, *args: Any, **opts: Any) -> None:
        chave = opts.get("ciencia_chave")
        if chave and not (len(chave) == 44 and chave.isdigit()):
            raise CommandError("A chave deve ter 44 dígitos.")
        with schema_context(opts["schema"]):
            self._rodar(opts["cnpj"], bool(opts["so_nfse"]), chave)

    def _rodar(self, cnpj: str, so_nfse: bool, chave: str | None) -> None:
        from apps.fiscal.models import FiscalConfigModel, NotaRecebida
        from apps.fiscal.services.fiscal_service import FiscalService

        try:
            config = FiscalService.get_config(cnpj)
        except FiscalConfigModel.DoesNotExist:
            raise CommandError(f"Nenhum emissor fiscal ativo para o CNPJ {cnpj}.")
        if config.environment != "homologacao":
            raise CommandError("Só roda em homologação.")

        if chave:
            self._ciencia(config, chave)
        else:
            for r in self._sincronizar(config, cnpj, so_nfse):
                prox = r.proxima_consulta_em.isoformat() if r.proxima_consulta_em else "-"
                self.stdout.write(
                    f"{r.servico}: novos={r.novos} cStat={r.cstat or '-'} "
                    f"pulado={r.pulado} proxima={prox} | {r.mensagem}"
                )

        totais = (
            NotaRecebida.objects.filter(empresa_cnpj=config.cnpj, ambiente=config.environment)
            .values("tipo", "manifestacao").annotate(n=Count("id")).order_by("tipo", "manifestacao")
        )
        self.stdout.write("Notas recebidas:")
        for t in totais:
            self.stdout.write(f"  {t['tipo']} / {t['manifestacao']}: {t['n']}")

    def _sincronizar(self, config: Any, cnpj: str, so_nfse: bool) -> list[Any]:
        if not so_nfse:
            from apps.fiscal.proprio.manifesto import sincronizar_empresas

            return sincronizar_empresas(cnpj)
        from apps.fiscal.proprio.certificado import certificado_do_emissor
        from apps.fiscal.proprio.distribuicao_nfse import sincronizar_nfse
        from apps.fiscal.proprio.mtls import SessaoMtls

        mtls = SessaoMtls(certificado_do_emissor(config))
        try:
            return [sincronizar_nfse(config, mtls.session)]
        finally:
            mtls.close()

    def _ciencia(self, config: Any, chave: str) -> None:
        from apps.fiscal.models import NotaRecebida
        from apps.fiscal.proprio.certificado import CertificadoInvalido, certificado_do_emissor
        from apps.fiscal.proprio.manifestacao import ManifestacaoRecusada, manifestar
        from apps.fiscal.proprio.mtls import SessaoMtls
        from apps.fiscal.proprio.sefaz_soap import FalhaTransporte

        nota, _ = NotaRecebida.objects.get_or_create(
            chave=chave, empresa_cnpj=config.cnpj, ambiente=config.environment,
            defaults={"tipo": NotaRecebida.Tipo.NFE},
        )
        try:
            mtls = SessaoMtls(certificado_do_emissor(config))
            try:
                resultados = manifestar(
                    config, [nota], "ciencia", usuario=None, session=mtls.session
                )
            finally:
                mtls.close()
        except (ManifestacaoRecusada, CertificadoInvalido, FalhaTransporte) as e:
            raise CommandError(str(e)) from None
        for r in resultados:
            self.stdout.write(
                f"ciencia {r.chave[:6]}...{r.chave[-4:]}: ok={r.ok} cStat={r.cstat} | {r.mensagem}"
            )
