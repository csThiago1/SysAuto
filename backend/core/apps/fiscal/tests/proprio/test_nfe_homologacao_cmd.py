"""Comando ``nfe_homologacao``: sequência emitir → CC-e → cancelar → inutilizar, sem rede."""
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.fiscal.tests.proprio.test_fiscal_service_nfe import (  # noqa: F401  (fixtures)
    agendadas,
    config_nfe,
    emissor,
)

CNPJ = "12345678000195"


def _roda(tenant, **opcoes) -> str:
    out = StringIO()
    call_command("nfe_homologacao", cnpj=CNPJ, schema=tenant.schema_name, stdout=out, **opcoes)
    return out.getvalue()


@pytest.mark.django_db
def test_nfe_sequencia_completa_na_ordem(tenant, config_nfe, emissor, agendadas):
    saida = _roda(tenant, modelo="55", cce=True, cancelar=True, inutilizar=True)

    assert [c[0] for c in emissor.chamadas] == [
        "emitir", "carta_correcao", "cancelar", "inutilizar",
    ]
    chave = emissor.chamadas[0][1].chave
    assert emissor.chamadas[1][1][0] == chave and emissor.chamadas[2][1][0] == chave
    # inutiliza o número seguinte ao da nota (7 → 8), nunca o autorizado
    assert emissor.chamadas[3][1][:3] == ("2", 8, 8)
    assert f"Chave: {chave}" in saida and "cStat=100" in saida and "Protocolo: 1132" in saida
    assert "status=cancelled" in saida and "protocolo=113260000000055" in saida
    assert emissor.modelos == ["55"] * 4


@pytest.mark.django_db
def test_nfce_so_emite_e_cancela(tenant, config_nfe, emissor, agendadas):
    _roda(tenant, modelo="65", cancelar=True)
    assert [c[0] for c in emissor.chamadas] == ["emitir", "cancelar"]
    assert emissor.modelos == ["65", "65"]


@pytest.mark.django_db
def test_cce_na_nfce_recusada(tenant, config_nfe, emissor):
    with pytest.raises(CommandError, match="só existe para NF-e"):
        _roda(tenant, modelo="65", cce=True)
    assert emissor.chamadas == []


@pytest.mark.django_db
def test_rejeitada_nao_manda_evento(tenant, config_nfe, emissor, agendadas):
    emissor.emitir_respostas = ["rejeitado"]
    saida = _roda(tenant, modelo="55", cce=True, cancelar=True)
    assert [c[0] for c in emissor.chamadas] == ["emitir"]
    assert "cStat=778" in saida and "Pulada" in saida


@pytest.mark.django_db
def test_recusa_producao(tenant, config_nfe, emissor):
    config_nfe.environment = "producao"
    config_nfe.save(update_fields=["environment"])
    with pytest.raises(CommandError, match="^Só roda em homologação.$"):
        _roda(tenant)
    assert emissor.chamadas == []
