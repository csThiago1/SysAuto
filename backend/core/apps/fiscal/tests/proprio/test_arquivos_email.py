"""Proxy de arquivos e e-mail da NFS-e de emissão própria (armazenados em default_storage)."""
import pytest
from django.core import mail
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage

from apps.fiscal.models import FiscalDocument, FiscalEvent

XML = b"<NFSe>conteudo</NFSe>"
PDF = b"%PDF-1.4 teste"


def _doc_proprio(config, com_pdf=True, ref="ref-prop"):
    base = f"fiscal-proprio/{ref}"
    default_storage.save(f"{base}/nota.xml", ContentFile(XML))
    if com_pdf:
        default_storage.save(f"{base}/nota.pdf", ContentFile(PDF))
    return FiscalDocument.objects.create(
        document_type="nfse", status="authorized", ref=ref, config=config,
        manual_reason="teste", number="77", key="K" * 50,
        caminho_xml=f"{base}/nota.xml", caminho_pdf=f"{base}/nota.pdf" if com_pdf else "",
    )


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
def test_email_proprio_anexa_xml_e_pdf(fiscal_config, manager_client):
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
def test_email_proprio_sem_pdf_envia_so_xml(fiscal_config, manager_client):
    doc = _doc_proprio(fiscal_config, com_pdf=False)
    r = manager_client.post(
        f"/api/v1/fiscal/documents/{doc.pk}/send-email/",
        {"emails": ["cliente@example.com"]}, format="json",
    )
    assert r.status_code == 200
    assert len(mail.outbox[0].attachments) == 1


@pytest.mark.django_db
def test_email_endereco_invalido_400(fiscal_config, manager_client):
    doc = _doc_proprio(fiscal_config)
    r = manager_client.post(
        f"/api/v1/fiscal/documents/{doc.pk}/send-email/",
        {"emails": ["nao-e-email"]}, format="json",
    )
    assert r.status_code == 400
    assert mail.outbox == []


@pytest.mark.django_db
def test_email_falha_de_envio_502(fiscal_config, manager_client, monkeypatch):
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
@pytest.mark.parametrize(
    "tipo,mensagem",
    [
        ("nfe", "Emissão de NF-e própria ainda não disponível."),
        ("nfce", "Emissão de NFC-e própria ainda não disponível."),
    ],
)
def test_email_de_nfe_diz_que_nao_ha_emissao_propria(
    fiscal_config, manager_client, tipo, mensagem
):
    doc = FiscalDocument.objects.create(
        document_type=tipo, status="authorized", ref="ref-nfe", config=fiscal_config,
        manual_reason="teste", number="5",
    )
    r = manager_client.post(
        f"/api/v1/fiscal/documents/{doc.pk}/send-email/",
        {"emails": ["cliente@example.com"]}, format="json",
    )
    assert r.status_code == 400
    assert r.json() == {"detail": mensagem}
    assert mail.outbox == []
