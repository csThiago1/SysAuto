"""API de cancelamento (DELETE /fiscal/documents/{id}/): recusa do fisco chega como mensagem."""
import pytest

from apps.fiscal.models import FiscalDocument
from apps.fiscal.proprio.nfse_nacional import NfseNacionalEmissor, RespostaEmissor

CHAVE = "13026032" + "2" * 42
JUSTIFICATIVA = "Cancelamento de teste com justificativa"


def _nfse_autorizada(config) -> FiscalDocument:
    return FiscalDocument.objects.create(
        document_type="nfse", status="authorized", ref="ref-api-canc", config=config,
        manual_reason="teste", key=CHAVE,
    )


@pytest.mark.django_db
def test_cancelamento_de_nfse_recusado_pela_receita_responde_400_com_a_mensagem(
    fiscal_config, certificado_ativo, manager_client, monkeypatch
):
    doc = _nfse_autorizada(fiscal_config)
    monkeypatch.setattr(
        NfseNacionalEmissor,
        "cancel_nfse",
        lambda self, ref, j: RespostaEmissor(
            status_code=400,
            data={
                "status": "erro_cancelamento",
                "erros": [{"codigo": "E0841", "mensagem": "Prazo de cancelamento expirado."}],
            },
            duration_ms=1,
        ),
    )
    monkeypatch.setattr(NfseNacionalEmissor, "_cancelamento_registrado", lambda self, c: False)

    resp = manager_client.delete(
        f"/api/v1/fiscal/documents/{doc.pk}/", {"justificativa": JUSTIFICATIVA}, format="json"
    )

    assert resp.status_code == 400
    assert resp.json()["detail"] == "Prazo de cancelamento expirado."
    doc.refresh_from_db()
    assert doc.status == "authorized"


@pytest.mark.django_db
def test_cancelamento_sem_resposta_da_receita_responde_502(
    fiscal_config, certificado_ativo, manager_client, monkeypatch
):
    doc = _nfse_autorizada(fiscal_config)
    monkeypatch.setattr(
        NfseNacionalEmissor,
        "cancel_nfse",
        lambda self, ref, j: RespostaEmissor(
            status_code=503,
            data={"erros": [{"codigo": "TIMEOUT", "mensagem": "x"}]},
            duration_ms=1,
        ),
    )

    resp = manager_client.delete(
        f"/api/v1/fiscal/documents/{doc.pk}/", {"justificativa": JUSTIFICATIVA}, format="json"
    )

    assert resp.status_code == 502
    assert "Tente novamente" in resp.json()["detail"]
