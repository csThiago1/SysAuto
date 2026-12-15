"""Proxy de arquivos e e-mail da NFS-e de emissão própria (armazenados em default_storage)."""
import pytest
from django.core import mail
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage

from apps.fiscal.clients.focus_nfe_client import FocusNFeClient
from apps.fiscal.models import FiscalConfigModel, FiscalDocument, FiscalEvent

XML = b"<NFSe>conteudo</NFSe>"
PDF = b"%PDF-1.4 teste"


def _doc_proprio(config, com_pdf=True, ref="ref-prop"):
    base = f"fiscal-proprio/{ref}"
    default_storage.save(f"{base}/nota.xml", ContentFile(XML))
    if com_pdf:
        default_storage.save(f"{base}/nota.pdf", ContentFile(PDF))
    return FiscalDocument.objects.create(
        document_type="nfse", status="authorized", ref=ref, config=config,
        manual_reason="teste", provedor="proprio", number="77", key="K" * 50,
        caminho_xml=f"{base}/nota.xml", caminho_pdf=f"{base}/nota.pdf" if com_pdf else "",
    )


@pytest.fixture
def sem_focus(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("Focus não deve ser chamada")

    monkeypatch.setattr(FocusNFeClient, "send_nfse_email", boom)


@pytest.mark.django_db
def test_proxy_serve_xml_proprio(fiscal_config, manager_client):
    doc = _doc_proprio(fiscal_config)
    r = manager_client.get(f"/api/v1/fiscal/documents/{doc.pk}/file/xml/")
    assert r.status_code == 200
    assert r["Content-Type"] == "application/xml"
    assert r["Content-Disposition"].startswith("inline")
    assert r.content == XML


@pytest.mark.django_db
def test_proxy_serve_pdf_proprio(fiscal_config, manager_client):
    doc = _doc_proprio(fiscal_config)
    r = manager_client.get(f"/api/v1/fiscal/documents/{doc.pk}/file/pdf/")
    assert r.status_code == 200
    assert r["Content-Type"] == "application/pdf"
    assert r.content == PDF


@pytest.mark.django_db
def test_proxy_arquivo_ausente_no_storage_404(fiscal_config, manager_client):
    doc = _doc_proprio(fiscal_config)
    default_storage.delete(doc.caminho_xml)
    r = manager_client.get(f"/api/v1/fiscal/documents/{doc.pk}/file/xml/")
    assert r.status_code == 404
    assert r.json()["detail"] == "Arquivo não encontrado."


@pytest.mark.django_db
def test_proxy_recusa_path_traversal(fiscal_config, manager_client):
    doc = _doc_proprio(fiscal_config)
    doc.caminho_xml = "fiscal-proprio/../segredo.xml"
    doc.save(update_fields=["caminho_xml"])
    r = manager_client.get(f"/api/v1/fiscal/documents/{doc.pk}/file/xml/")
    assert r.status_code == 404


@pytest.mark.django_db
def test_email_proprio_anexa_xml_e_pdf(fiscal_config, manager_client, sem_focus):
    doc = _doc_proprio(fiscal_config)
    r = manager_client.post(
        f"/api/v1/fiscal/documents/{doc.pk}/send-email/",
        {"emails": ["cliente@example.com"]}, format="json",
    )
    assert r.status_code == 200
    assert len(mail.outbox) == 1
    msg = mail.outbox[0]
    assert msg.to == ["cliente@example.com"]
    assert msg.subject.startswith("NFS-e 77")
    assert [a[2] for a in msg.attachments] == ["application/xml", "application/pdf"]
    doc.refresh_from_db()
    assert doc.email_sent_at is not None
    ev = FiscalEvent.objects.get(document=doc, event_type="CONSULT")
    assert ev.payload == {"emails": ["cliente@example.com"]}


@pytest.mark.django_db
def test_email_proprio_sem_pdf_envia_so_xml(fiscal_config, manager_client, sem_focus):
    doc = _doc_proprio(fiscal_config, com_pdf=False)
    r = manager_client.post(
        f"/api/v1/fiscal/documents/{doc.pk}/send-email/",
        {"emails": ["cliente@example.com"]}, format="json",
    )
    assert r.status_code == 200
    assert len(mail.outbox[0].attachments) == 1


@pytest.mark.django_db
def test_email_endereco_invalido_400(fiscal_config, manager_client, sem_focus):
    doc = _doc_proprio(fiscal_config)
    r = manager_client.post(
        f"/api/v1/fiscal/documents/{doc.pk}/send-email/",
        {"emails": ["nao-e-email"]}, format="json",
    )
    assert r.status_code == 400
    assert mail.outbox == []


@pytest.mark.django_db
def test_email_falha_de_envio_502(fiscal_config, manager_client, sem_focus, monkeypatch):
    from django.core.mail import EmailMessage

    def falha(self, *a, **k):
        raise OSError("smtp caiu")

    monkeypatch.setattr(EmailMessage, "send", falha)
    doc = _doc_proprio(fiscal_config)
    r = manager_client.post(
        f"/api/v1/fiscal/documents/{doc.pk}/send-email/",
        {"emails": ["cliente@example.com"]}, format="json",
    )
    assert r.status_code == 502
    assert r.json() == {"detail": "Erro ao enviar email."}


@pytest.mark.django_db
def test_email_usa_emissor_do_documento_com_dois_emissores(
    fiscal_config, manager_client, monkeypatch
):
    outra = FiscalConfigModel.objects.create(
        cnpj="98765432000110", razao_social="Outra", inscricao_estadual="1",
        inscricao_municipal="1", environment="homologacao", is_active=True,
        focus_token="tok-outra",
    )
    visto = {}

    def fake(self, ref, emails):
        from apps.fiscal.clients.focus_nfe_client import FocusResponse

        visto["token"] = self.token
        return FocusResponse(status_code=200, data={}, duration_ms=1)

    monkeypatch.setattr(FocusNFeClient, "send_nfse_email", fake)
    doc = FiscalDocument.objects.create(
        document_type="nfse", status="authorized", ref="ref-focus", config=outra,
        manual_reason="teste", provedor="focus", number="5",
    )
    r = manager_client.post(
        f"/api/v1/fiscal/documents/{doc.pk}/send-email/",
        {"emails": ["cliente@example.com"]}, format="json",
    )
    assert r.status_code == 200
    assert visto["token"] == "tok-outra"
    assert mail.outbox == []
