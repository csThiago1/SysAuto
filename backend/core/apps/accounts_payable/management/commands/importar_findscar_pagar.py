"""Importa o Contas a Pagar do findscar (só leitura no banco dele).

Uso:
    FINDSCAR_DATABASE_URL=... python manage.py importar_findscar_pagar --dry-run
    FINDSCAR_DATABASE_URL=... python manage.py importar_findscar_pagar
"""

import os
from typing import Any

import psycopg
from django.core.management.base import BaseCommand, CommandError
from django_tenants.utils import schema_context
from psycopg.rows import dict_row

from apps.accounts_payable.findscar import importar

SQL = (
    "SELECT id, fornecedor, data, ndoc, valor::text AS valor, status, datapgto, categoria, obs, "
    "codigo_barras FROM dados ORDER BY data, id"
)


class Command(BaseCommand):
    help = "Importa as contas a pagar do findscar (reexecutável; --dry-run só confere)."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--url", default="", help="Padrão: env FINDSCAR_DATABASE_URL.")
        parser.add_argument("--schema", default="tenant_dscar")
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args: Any, **opts: Any) -> None:
        url = opts["url"] or os.environ.get("FINDSCAR_DATABASE_URL", "")
        if not url:
            raise CommandError("Defina FINDSCAR_DATABASE_URL ou --url.")
        with psycopg.connect(url, row_factory=dict_row) as conn:
            conn.read_only = True  # nunca escreve no findscar
            linhas = conn.execute(SQL).fetchall()
        with schema_context(opts["schema"]):
            rel = importar(linhas, dry_run=opts["dry_run"])

        modo = "SIMULAÇÃO (nada gravado)" if opts["dry_run"] else "GRAVADO"
        self.stdout.write(f"findscar → ERP — {modo}")
        self.stdout.write(
            f"criadas {rel.criadas} · atualizadas {rel.atualizadas} · pagas agora "
            f"{rel.pagas_agora} · reabertas {rel.reabertas} · canceladas {rel.canceladas}"
        )
        for lado, somas in (("findscar", rel.somas_findscar), ("ERP", rel.somas_erp)):
            partes = [f"{k}: {n} contas R$ {s}" for k, (n, s) in sorted(somas.items())]
            self.stdout.write(f"{lado:9} " + " | ".join(partes))
        if rel.conflitos:
            self.stdout.write(self.style.WARNING(f"{len(rel.conflitos)} conflito(s):"))
            for c in rel.conflitos[:200]:
                self.stdout.write(f"  - {c}")
