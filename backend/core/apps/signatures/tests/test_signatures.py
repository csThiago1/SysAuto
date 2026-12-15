"""Tests do app signatures — model, service, API."""

from __future__ import annotations

import base64

import pytest

from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from apps.persons.models import Person
from apps.service_orders.models import ServiceOrder
from apps.signatures.models import Signature
from apps.signatures.services import SignatureService

User = get_user_model()


# PNG de 1×1 pixel (67 bytes) + header + zeros = 150 bytes decodificados, base64 válido
_FAKE_PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 142  # 150 bytes total (PNG signature + zeros)
VALID_PNG_B64 = base64.b64encode(_FAKE_PNG_BYTES).decode("ascii")


@pytest.fixture
def person(tenant):
    return Person.objects.create(person_kind="PF", full_name="Sig Test")


@pytest.fixture
def os_instance(person):
    return ServiceOrder.objects.create(
        number=9101,
        customer=person,
        customer_name=person.full_name,
        customer_type="private",
        plate="SIG1234",
    )


@pytest.fixture
def orcamento(tenant):
    from datetime import date

    from apps.customers.models import UnifiedCustomer
    from apps.pricing_profile.models import Empresa
    from apps.quotes.models import Orcamento

    empresa = Empresa.objects.create(
        cnpj="55555555000155", nome_fantasia="DS Car", razao_social="DS Car Ltda"
    )
    return Orcamento.objects.create(
        empresa=empresa,
        numero="ORC-SIG",
        customer=UnifiedCustomer.objects.create(name="Cliente Assinatura"),
        veiculo_marca="NISSAN",
        veiculo_modelo="KICKS",
        veiculo_versao="S 1.6",
        veiculo_ano=2019,
        enquadramento_snapshot={},
        validade=date(2026, 12, 31),
    )


@pytest.mark.django_db
class TestSignatureService:

    def test_capture_canvas_creates_signature(self, os_instance):
        sig = SignatureService.capture(
            service_order=os_instance,
            document_type="OS_OPEN",
            method="CANVAS_TABLET",
            signer_name="João Cliente",
            signature_png_base64=VALID_PNG_B64,
        )
        assert sig.pk is not None
        assert sig.service_order == os_instance
        assert sig.document_type == "OS_OPEN"
        assert sig.method == "CANVAS_TABLET"
        assert sig.signer_name == "João Cliente"
        assert len(sig.signature_hash) == 64

    def test_capture_requires_owner(self):
        from rest_framework.exceptions import ValidationError

        with pytest.raises(ValidationError, match="Informe service_order ou orcamento"):
            SignatureService.capture(
                document_type="OS_OPEN",
                method="CANVAS_TABLET",
                signer_name="X",
                signature_png_base64=VALID_PNG_B64,
            )

    def test_capture_rejects_invalid_base64(self, os_instance):
        from rest_framework.exceptions import ValidationError

        with pytest.raises(ValidationError, match="Base64 inválido"):
            SignatureService.capture(
                service_order=os_instance,
                document_type="OS_OPEN",
                method="CANVAS_TABLET",
                signer_name="X",
                signature_png_base64="not valid base64 !!!",
            )

    def test_capture_rejects_tiny_png(self, os_instance):
        from rest_framework.exceptions import ValidationError

        tiny = base64.b64encode(b"x").decode()
        with pytest.raises(ValidationError, match="muito pequeno"):
            SignatureService.capture(
                service_order=os_instance,
                document_type="OS_OPEN",
                method="CANVAS_TABLET",
                signer_name="X",
                signature_png_base64=tiny,
            )

    @pytest.mark.xfail(
        strict=True,
        reason="SignatureService.capture nunca gravou ServiceOrderEvent SIGNATURE_CAPTURED nesta "
        "base (teste veio do port ab986c10); decidir se a timeline da OS deve mostrar a assinatura.",
    )
    def test_capture_emits_event(self, os_instance):
        SignatureService.capture(
            service_order=os_instance,
            document_type="OS_DELIVERY",
            method="CANVAS_TABLET",
            signer_name="Maria",
            signature_png_base64=VALID_PNG_B64,
        )
        events = os_instance.events.filter(event_type="SIGNATURE_CAPTURED")
        assert events.count() == 1
        assert events.first().actor == "Maria"

    def test_verify_integrity_valid(self, os_instance):
        sig = SignatureService.capture(
            service_order=os_instance,
            document_type="OS_OPEN",
            method="CANVAS_TABLET",
            signer_name="João",
            signature_png_base64=VALID_PNG_B64,
        )
        assert SignatureService.verify_integrity(sig) is True

    def test_verify_integrity_fails_when_png_tampered(self, os_instance):
        sig = SignatureService.capture(
            service_order=os_instance,
            document_type="OS_OPEN",
            method="CANVAS_TABLET",
            signer_name="João",
            signature_png_base64=VALID_PNG_B64,
        )
        # Simula tampering direto no DB (bypass service)
        sig.signature_png_base64 = base64.b64encode(b"different" * 20).decode()
        sig.save(update_fields=["signature_png_base64"])
        assert SignatureService.verify_integrity(sig) is False

    def test_capture_for_orcamento(self, orcamento):
        sig = SignatureService.capture(
            orcamento=orcamento,
            document_type="BUDGET_APPROVAL",
            method="REMOTE_LINK",
            signer_name="Cliente WhatsApp",
            signature_png_base64=VALID_PNG_B64,
        )
        assert sig.orcamento == orcamento
        assert sig.service_order is None


@pytest.fixture
def auth_client(tenant):
    user = User.objects.create_user(email="sig-api@dscar.com", password="s")
    client = APIClient(HTTP_X_TENANT_DOMAIN=tenant.get_primary_domain().domain)
    client.force_authenticate(user=user, token={"role": "CONSULTANT"})
    return client


@pytest.mark.django_db
class TestSignatureAPI:

    def test_capture_endpoint_creates_signature(self, auth_client, os_instance):
        resp = auth_client.post(
            "/api/v1/signatures/signatures/capture/",
            data={
                "document_type": "OS_OPEN",
                "method": "CANVAS_TABLET",
                "signer_name": "João Cliente",
                "signature_png_base64": VALID_PNG_B64,
                "service_order_id": str(os_instance.pk),
            },
            format="json",
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["document_type"] == "OS_OPEN"
        assert data["method"] == "CANVAS_TABLET"
        assert data["signer_name"] == "João Cliente"
        assert data["service_order"] == str(os_instance.pk)
        assert len(data["signature_hash"]) == 64

    def test_capture_validates_required_owner(self, auth_client):
        resp = auth_client.post(
            "/api/v1/signatures/signatures/capture/",
            data={
                "document_type": "OS_OPEN",
                "method": "CANVAS_TABLET",
                "signer_name": "X",
                "signature_png_base64": VALID_PNG_B64,
            },
            format="json",
        )
        assert resp.status_code == 400

    def test_capture_requires_auth(self, tenant, os_instance):
        client = APIClient(HTTP_X_TENANT_DOMAIN=tenant.get_primary_domain().domain)
        resp = client.post(
            "/api/v1/signatures/signatures/capture/",
            data={
                "document_type": "OS_OPEN",
                "method": "CANVAS_TABLET",
                "signer_name": "X",
                "signature_png_base64": VALID_PNG_B64,
                "service_order_id": os_instance.pk,
            },
            format="json",
        )
        assert resp.status_code == 401

    def test_verify_endpoint(self, auth_client, os_instance):
        sig = SignatureService.capture(
            service_order=os_instance,
            document_type="OS_OPEN",
            method="CANVAS_TABLET",
            signer_name="João",
            signature_png_base64=VALID_PNG_B64,
        )
        resp = auth_client.get(f"/api/v1/signatures/signatures/{sig.pk}/verify/")
        assert resp.status_code == 200
        data = resp.json()
        assert data["integrity_valid"] is True

    def test_list_filters_by_service_order(self, auth_client, os_instance, person):
        other_os = ServiceOrder.objects.create(
            number=9102, customer=person, customer_name=person.full_name, plate="OTHER1"
        )
        SignatureService.capture(
            service_order=os_instance,
            document_type="OS_OPEN",
            method="CANVAS_TABLET",
            signer_name="A",
            signature_png_base64=VALID_PNG_B64,
        )
        SignatureService.capture(
            service_order=other_os,
            document_type="OS_DELIVERY",
            method="CANVAS_TABLET",
            signer_name="B",
            signature_png_base64=VALID_PNG_B64,
        )
        resp = auth_client.get(
            f"/api/v1/signatures/signatures/?service_order={os_instance.pk}",
        )
        assert resp.status_code == 200
        assert resp.json()["count"] == 1
