"""Alta de empresas en Jazzmin: solo el superusuario, con las reglas y la auditoría de la API."""

from typing import Any

import pytest
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from apps.audit.models import AuditEvent
from apps.organization.countries import COUNTRY_CODES, COUNTRY_NAMES
from apps.organization.models import Company

from .conftest import client_for, make_role, make_user
from .test_company_logo import admin_for, make_company, picture

pytestmark = pytest.mark.django_db

ADD = "admin:organization_company_add"
DATA = {
    "code": "CUMBRE",
    "trade_name": "Bebidas Cumbre",
    "legal_name": "Bebidas Cumbre S.A.S.",
    "tax_id": " 900.123.456-3 ",
    "country": "CO",
    "timezone": "America/Bogota",
}


@pytest.fixture
def root() -> Any:
    return make_user("root", superuser=True)


def test_superuser_creates_a_company(root: Any) -> None:
    client = admin_for(root)
    listing = reverse("admin:organization_company_changelist")
    assert reverse(ADD) in client.get(listing).content.decode()
    form = client.get(reverse(ADD)).context["adminform"].form
    assert form["country"].value() == "CO"
    assert form["timezone"].value() == "America/Bogota"

    response = client.post(reverse(ADD), DATA)
    assert response.status_code == 302
    company = Company.objects.get()
    assert (company.code, company.tax_id) == ("CUMBRE", "900.123.456-3")
    assert company.is_active
    assert company.created_by == company.updated_by == root

    event = AuditEvent.objects.get(action="organization.created")
    assert (event.actor, event.company_id) == (root, company.pk)
    # La misma empresa, ya disponible en la aplicación.
    assert client_for(root).get("/api/v1/me/context/").json()["company"]["code"] == "CUMBRE"


def test_logo_can_be_loaded_when_creating(root: Any) -> None:
    logo = SimpleUploadedFile("logo.png", picture())
    assert admin_for(root).post(reverse(ADD), {**DATA, "logo": logo}).status_code == 302
    assert Company.objects.get().logo_version

    bad = SimpleUploadedFile("logo.png", b"no es una imagen")
    response = admin_for(root).post(reverse(ADD), {**DATA, "code": "OTRA", "logo": bad})
    assert "logo" in response.context["adminform"].form.errors
    assert Company.objects.count() == 1


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("code", "acme", "Ya existe una empresa con este código."),
        ("code", "CON ESPACIO", "Usa de 1 a 32 caracteres"),
        ("code", "", "requerido"),
        ("trade_name", "   ", "requerido"),
        ("country", "XX", "no es una de las opciones"),
        ("timezone", "Bogota", "no es una de las opciones"),
    ],
)
def test_rejects_invalid_data(root: Any, field: str, value: str, message: str) -> None:
    make_company("ACME")
    response = admin_for(root).post(reverse(ADD), {**DATA, field: value})
    assert response.status_code == 200
    errors = response.context["adminform"].form.errors
    assert list(errors) == [field]
    assert len(errors[field]) == 1
    assert message in errors[field][0]
    assert Company.objects.count() == 1


def test_only_the_superuser_creates() -> None:
    company = make_company("ACME")
    make_role("org-admin", "organization.manage_company", "organization.view_company")
    client = admin_for(make_user("manager", "org-admin", access=((company, None),)))
    listing = client.get(reverse("admin:organization_company_changelist"))
    assert listing.status_code == 200
    assert reverse(ADD) not in listing.content.decode()
    assert client.get(reverse(ADD)).status_code == 403
    assert client.post(reverse(ADD), DATA).status_code == 403
    assert Company.objects.count() == 1


def test_company_data_stays_read_only_after_creation(root: Any) -> None:
    company = make_company("ACME")
    url = reverse("admin:organization_company_change", args=[company.pk])
    assert admin_for(root).post(url, {**DATA}).status_code == 302
    company.refresh_from_db()
    assert company.code == "ACME"


def test_countries_and_link_to_the_app(root: Any) -> None:
    assert set(COUNTRY_NAMES) == set(COUNTRY_CODES)
    page = admin_for(root).get(reverse("admin:index")).content.decode()
    assert f'href="{settings.FRONTEND_URL}/"' in page
