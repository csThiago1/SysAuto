"""Comando ``sincronizar_notas_recebidas``: roda o manifesto em cada tenant, sem rede."""
from io import StringIO

import pytest
from django.core.management import call_command
from django.db import connection

from apps.fiscal.proprio.distribuicao_nfe import ResultadoSincronizacao


@pytest.mark.django_db
def test_sincroniza_cada_tenant(tenant, monkeypatch):
    chamados: list[str] = []

    def falso() -> list[ResultadoSincronizacao]:
        chamados.append(connection.schema_name)
        return [
            ResultadoSincronizacao("1", "nfe", 2, "138", "ok", None, False),
            ResultadoSincronizacao("2", "nfe", 0, "", "sem certificado", None, True),
        ]

    monkeypatch.setattr("apps.fiscal.proprio.manifesto.sincronizar_empresas", falso)
    out = StringIO()
    call_command("sincronizar_notas_recebidas", stdout=out)

    assert tenant.schema_name in chamados
    assert f"{tenant.schema_name}: 2 novas, 1 pulados" in out.getvalue()
