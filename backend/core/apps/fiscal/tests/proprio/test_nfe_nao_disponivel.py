"""Sem emissor de terceiros: NF-e/NFC-e/recebidas respondem 400 sem chamada externa; faturamento segue."""
from decimal import Decimal
from typing import Any

import pytest

from apps.fiscal.models import FiscalConfigModel, FiscalDocument
from apps.fiscal.proprio.nfse_nacional import NfseNacionalEmissor
from apps.fiscal.tests.proprio.test_provedor import _autorizada, _fixa_2026

MSG_NFE = "Emissão de NF-e própria ainda não disponível."
MSG_NFCE = "Emissão de NFC-e própria ainda não disponível."
MSG_RECEBIDAS = "Download de NF-e recebidas pela Receita ainda não disponível."


@pytest.fixture(autouse=True)
def _sem_rede(monkeypatch):
    """Qualquer chamada HTTP de saída falha o teste."""
    import requests

    def boom(*a: Any, **k: Any) -> None:
        raise AssertionError("chamada HTTP externa")

    monkeypatch.setattr(requests.Session, "request", boom)


@pytest.mark.django_db
def test_nfe_emit_400_sem_chamada_externa(fiscal_config, os_particular, manager_client):
    r = manager_client.post(
        "/api/v1/fiscal/nfe/emit/", {"service_order_id": str(os_particular.pk)}, format="json"
    )
    assert r.status_code == 400
    assert r.json() == {"detail": MSG_NFE}
    assert FiscalDocument.objects.count() == 0


@pytest.mark.django_db
def test_nfe_manual_e_nfce_400(fiscal_config, admin_client):
    item = {"descricao": "Peça", "ncm": "87089990", "quantidade": 1, "valor_unitario": "10.00"}
    r = admin_client.post(
        "/api/v1/fiscal/nfce/emit/", {"itens": [item], "forma_pagamento": "01"}, format="json"
    )
    assert r.status_code == 400
    assert r.json() == {"detail": MSG_NFCE}


@pytest.mark.django_db
def test_nfe_recebidas_e_inutilizacao_400(fiscal_config, admin_client):
    base = "/api/v1/fiscal/"
    for url, metodo in [
        ("nfe-recebidas/", "get"),
        ("nfe-recebidas/sync/", "post"),
        ("nfe-recebidas/" + "1" * 44 + "/manifesto/", "post"),
        ("nfe-recebidas/" + "1" * 44 + "/file/xml/", "get"),
    ]:
        r = getattr(admin_client, metodo)(base + url)
        assert r.status_code == 400, url
        assert r.json() == {"detail": MSG_RECEBIDAS}, url
    r = admin_client.post(
        base + "nfe/inutilizacao/",
        {"serie": 1, "numero_inicial": 1, "numero_final": 2, "justificativa": "x" * 20},
        format="json",
    )
    assert r.status_code == 400
    assert r.json() == {"detail": MSG_NFE}


@pytest.mark.django_db
def test_webhook_de_terceiro_nao_existe(admin_client):
    assert admin_client.post("/api/v1/fiscal/webhooks/terceiro/segredo/", {}).status_code == 404


@pytest.mark.django_db
def test_faturar_com_pecas_registra_nfe_e_mantem_titulos_e_nfse(
    fiscal_config, certificado_ativo, os_particular, empresa_teste, admin_client, monkeypatch
):
    from apps.service_orders.billing import BillingService

    _fixa_2026(monkeypatch)
    monkeypatch.setattr(NfseNacionalEmissor, "emit_nfse", lambda self, ref, p: _autorizada())
    monkeypatch.setattr(NfseNacionalEmissor, "consultar_retencoes", lambda s, m, c: set())
    os_particular.parts_total = Decimal("100.00")
    os_particular.save(update_fields=["parts_total"])

    items = BillingService.preview(os_particular)["items"]
    assert {i["category"] for i in items} == {"services", "parts"}
    user = admin_client.handler._force_user
    result = BillingService.bill(order=os_particular, items=items, user=user)

    assert result["summary"]["receivables_count"] == 2
    assert any(MSG_NFE in e for e in result["summary"]["fiscal_errors"])
    assert [d.document_type for d in FiscalDocument.objects.all()] == ["nfse"]
    assert FiscalDocument.objects.get().status == "authorized"


@pytest.mark.django_db
def test_migracao_0016_tirou_colunas_do_provedor():
    from django.db import connection

    for modelo, coluna in [(FiscalConfigModel, "provedor_nfse"), (FiscalDocument, "provedor")]:
        with connection.cursor() as cur:
            cur.execute(
                "SELECT count(*) FROM information_schema.columns "
                "WHERE table_schema = current_schema() AND table_name = %s "
                "AND column_name IN (%s, 'focus_token')",
                [modelo._meta.db_table, coluna],
            )
            assert cur.fetchone()[0] == 0
