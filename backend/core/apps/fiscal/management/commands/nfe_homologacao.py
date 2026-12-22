"""Emite uma NF-e (55) ou NFC-e (65) de teste em homologação na SEFAZ-AM.

Uso:
    python manage.py nfe_homologacao --cnpj 06637044000103 [--modelo 55|65] [--cce]
        [--cancelar] [--inutilizar] [--schema tenant_dscar] [--dest-cnpj ... --dest-ie ...]

Destinatário contribuinte em AM precisa da IE (SEFAZ-AM rejeita sem: 232); ``--dest-ie`` grava a
IE na pessoa de teste.

Ordem dos passos: emitir → carta de correção (só NF-e) → cancelar → inutilizar. A inutilização
usa um número novo da sequência (nunca o da nota autorizada). Passa pelo mesmo
``FiscalService`` da produção. Nunca imprime certificado, senha ou payload.
"""
import logging
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django_tenants.utils import schema_context

logger = logging.getLogger(__name__)

# Destinatário de teste da SEFAZ na NF-e: PJ DS Car (Manaus), endereço mínimo.
DEST_CNPJ = "10362513000104"
DEST_NOME = "DS CAR CENTRO AUTOMOTIVO LTDA"
DEST_ENDERECO = {
    "street": "Av. Djalma Batista", "number": "1661", "neighborhood": "Chapada",
    "city": "Manaus", "state": "AM", "zip_code": "69050010", "municipio_ibge": "1302603",
}
ITEM = {
    "codigo_produto": "TESTE1", "descricao": "PECA DE TESTE HOMOLOGACAO", "ncm": "87089990",
    "unidade": "UN", "quantidade": 1, "valor_unitario": "1.00",
}
JUSTIFICATIVA = "Teste em homologacao do emissor proprio"
TEXTO_CCE = "Correcao de teste em homologacao do emissor proprio"


class Command(BaseCommand):
    """Sequência real de homologação da NF-e/NFC-e própria."""

    help = "Emite NF-e/NFC-e de teste e, se pedido, carta de correção, cancelamento e inutilização."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--cnpj", required=True, help="CNPJ do emissor (14 dígitos).")
        parser.add_argument("--modelo", choices=["55", "65"], default="55")
        parser.add_argument("--cce", action="store_true", help="Carta de correção (só NF-e).")
        parser.add_argument("--cancelar", action="store_true", help="Cancela a nota autorizada.")
        parser.add_argument(
            "--inutilizar", action="store_true", help="Inutiliza um número novo da sequência."
        )
        parser.add_argument("--schema", default="tenant_dscar", help="Schema do tenant.")
        parser.add_argument("--dest-cnpj", default=DEST_CNPJ, help="CNPJ do destinatário (NF-e).")
        parser.add_argument("--dest-ie", default="", help="IE do destinatário, se contribuinte.")

    def handle(self, *args: Any, **opts: Any) -> None:
        if opts["cce"] and opts["modelo"] == "65":
            raise CommandError("Carta de correção só existe para NF-e (modelo 55).")
        with schema_context(opts["schema"]):
            self._rodar(opts)

    def _rodar(self, opts: dict[str, Any]) -> None:
        self._dest_cnpj = "".join(ch for ch in opts["dest_cnpj"] if ch.isdigit())
        self._dest_ie = "".join(ch for ch in opts["dest_ie"] if ch.isdigit())
        from apps.fiscal.models import FiscalConfigModel
        from apps.fiscal.services.fiscal_service import FiscalService

        try:
            config = FiscalService.get_config(opts["cnpj"])
        except FiscalConfigModel.DoesNotExist:
            raise CommandError(f"Nenhum emissor fiscal ativo para o CNPJ {opts['cnpj']}.")
        if config.environment != "homologacao":
            raise CommandError("Só roda em homologação.")
        modelo = opts["modelo"]

        self.stdout.write(f"== Emissão (modelo {modelo})")
        doc = self._passo(self._emitir, config, modelo)
        self._imprime(doc)
        autorizada = doc.status == "authorized"

        if opts["cce"]:
            self.stdout.write("== Carta de correção")
            if autorizada:
                r = self._passo(FiscalService.carta_correcao, doc, TEXTO_CCE)
                self._imprime_evento(r["data"] or {}, f"sequência {r['sequencia']}")
            else:
                self.stdout.write("Pulada: a nota não foi autorizada.")
        if opts["cancelar"]:
            self.stdout.write("== Cancelamento")
            if autorizada:
                doc = self._passo(FiscalService.cancel, doc, JUSTIFICATIVA)
                self.stdout.write(
                    f"status={doc.status} XML: {doc.caminho_xml_cancelamento} PDF: {doc.caminho_pdf}"
                )
            else:
                self.stdout.write("Pulado: a nota não foi autorizada.")
        if opts["inutilizar"]:
            self.stdout.write("== Inutilização")
            data = self._passo(self._inutilizar, config, modelo)
            self._imprime_evento(data, "")

    def _passo(self, func: Any, *args: Any) -> Any:
        """Roda um passo; erro do service/SEFAZ vira ``CommandError`` (mensagens já mascaradas)."""
        try:
            return func(*args)
        except Exception as exc:
            logger.warning("nfe_homologacao: passo falhou: %s", type(exc).__name__)
            raise CommandError(f"Falhou ({type(exc).__name__}): {exc}") from None

    def _emitir(self, config: Any, modelo: str) -> Any:
        from apps.fiscal.services.fiscal_service import FiscalService

        if modelo == "65":
            return FiscalService.emit_nfce([ITEM], config=config, triggered_by="USER_MANUAL")
        dados = {
            "destinatario_id": self._destinatario(self._dest_cnpj, self._dest_ie).pk,
            "itens": [ITEM],
            "manual_reason": "Nota de teste em homologação",
        }
        return FiscalService.emit_manual_nfe(dados, user=None, config=config)

    @staticmethod
    def _inutilizar(config: Any, modelo: str) -> dict[str, Any]:
        from apps.fiscal.services.fiscal_service import FiscalService
        from apps.fiscal.services.ref_generator import next_fiscal_ref

        nfce = modelo == "65"
        _, numero = next_fiscal_ref(config, "NFCE" if nfce else "NFE")
        serie = config.serie_nfce if nfce else config.serie_nfe
        data = FiscalService.inutilizar(config, modelo, serie, numero, numero, JUSTIFICATIVA)
        return {**data, "numero": numero, "serie": serie}

    def _imprime(self, doc: Any) -> None:
        # cStat de rejeição fica em natureza_rejeicao; autorizada = 100.
        cstat = doc.natureza_rejeicao or ("100" if doc.status == "authorized" else "-")
        self.stdout.write(f"status={doc.status} cStat={cstat} xMotivo={doc.mensagem_sefaz}")
        self.stdout.write(f"Número: {doc.number} Série: {doc.series}")
        self.stdout.write(f"Chave: {doc.key}")
        self.stdout.write(f"Protocolo: {doc.protocolo}")
        self.stdout.write(f"XML: {doc.caminho_xml}")
        self.stdout.write(f"PDF: {doc.caminho_pdf}")

    def _imprime_evento(self, data: dict[str, Any], extra: str) -> None:
        partes = [f"{k}={data[k]}" for k in ("numero", "serie", "protocolo", "caminho_xml",
                                             "mensagem_sefaz") if data.get(k)]
        self.stdout.write(" ".join([*partes, extra]).strip())

    @staticmethod
    def _destinatario(d: str = DEST_CNPJ, ie: str = "") -> Any:
        """Pessoa PJ do destinatário de teste (reaproveita a existente)."""
        from apps.persons.models import Person, PersonAddress, PersonDocument
        from apps.persons.utils import sha256_hex

        formas = {d, f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"}
        achado = PersonDocument.objects.filter(
            doc_type="CNPJ", value_hash__in={sha256_hex(f) for f in formas}
        ).first()
        pessoa = achado.person if achado else Person.objects.create(
            person_kind="PJ", full_name=DEST_NOME
        )
        if not achado:
            PersonDocument.objects.create(person=pessoa, doc_type="CNPJ", value=d, is_primary=True)
        if not pessoa.addresses.filter(municipio_ibge__gt="", is_primary=True).exists():
            PersonAddress.objects.create(person=pessoa, is_primary=True, **DEST_ENDERECO)
        if ie and not PersonDocument.objects.filter(person=pessoa, doc_type="IE").exists():
            PersonDocument.objects.create(person=pessoa, doc_type="IE", value=ie)
        return pessoa
