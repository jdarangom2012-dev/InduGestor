"""Logo de la empresa: carga desde Jazzmin, alcance, validación y entrega a la aplicación."""

import struct
import zlib
from typing import Any

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse

from apps.audit.models import AuditEvent
from apps.organization.models import Company, CompanyLogo

from .conftest import client_for, make_role, make_user

pytestmark = pytest.mark.django_db


def picture(size: tuple[int, int] = (300, 100), color: str = "red") -> bytes:
    """PNG de un solo color."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    width, height = size
    pixel = {"red": b"\xff\0\0", "blue": b"\0\0\xff"}[color]
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress((b"\0" + pixel * width) * height))
        + chunk(b"IEND", b"")
    )


def jpeg(size: tuple[int, int] = (300, 100)) -> bytes:
    """Estructura mínima de un JPEG: basta porque el servidor no decodifica los puntos."""
    width, height = size
    return (
        b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
        + b"\xff\xc0\x00\x0b\x08"
        + struct.pack(">HH", height, width)
        + b"\x01\x01\x11\x00"
        + b"\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00\x00"
        + b"\xff\xd9"
    )


def make_company(code: str) -> Company:
    return Company.objects.create(
        code=code,
        legal_name=f"{code} SAS",
        trade_name=f"Empresa {code}",
        tax_id="900",
        country="CO",
        timezone="America/Bogota",
    )


def admin_for(user: Any) -> Client:
    user.is_staff = True
    user.save()
    client = Client()
    client.force_login(user)
    return client


def change_url(company: Company) -> str:
    return reverse("admin:organization_company_change", args=[company.pk])


def upload(client: Client, company: Company, content: bytes, **extra: str) -> Any:
    file = SimpleUploadedFile("logo.png", content)
    return client.post(change_url(company), {"logo": file, **extra})


@pytest.fixture
def company() -> Company:
    return make_company("ACME")


@pytest.fixture
def root() -> Any:
    return make_user("root", superuser=True)


@pytest.mark.parametrize(("content", "kind"), [(picture(), "image/png"), (jpeg(), "image/jpeg")])
def test_upload_from_admin_reaches_the_app(
    company: Company, root: Any, content: bytes, kind: str
) -> None:
    response = upload(admin_for(root), company, content)
    assert response.status_code == 302
    company.refresh_from_db()
    assert company.logo_version

    api = client_for(root)
    context = api.get("/api/v1/me/context/").json()
    url = context["company"]["logo_url"]
    assert company.logo_version in url
    assert api.get(f"/api/v1/companies/{company.pk}/").json()["logo_url"] == url
    image = api.get(url)
    assert image["Content-Type"] == kind
    assert image["X-Content-Type-Options"] == "nosniff"
    assert image.content == content

    event = AuditEvent.objects.filter(action="organization.updated").latest("created_at")
    assert event.company_id == company.pk
    assert event.actor == root


def test_replace_and_remove(company: Company, root: Any) -> None:
    client = admin_for(root)
    upload(client, company, picture(color="red"))
    company.refresh_from_db()
    first = company.logo_version
    upload(client, company, picture(color="blue"))
    company.refresh_from_db()
    assert company.logo_version != first

    assert client.post(change_url(company), {"remove_logo": "on"}).status_code == 302
    company.refresh_from_db()
    assert company.logo_version == ""
    assert not CompanyLogo.objects.exists()
    api = client_for(root)
    assert api.get("/api/v1/me/context/").json()["company"]["logo_url"] is None
    assert api.get(f"/api/v1/companies/{company.pk}/logo/").status_code == 404


def test_saving_without_a_file_keeps_the_logo(company: Company, root: Any) -> None:
    client = admin_for(root)
    upload(client, company, picture())
    client.post(change_url(company), {})
    company.refresh_from_db()
    assert company.logo_version


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"<svg xmlns='http://www.w3.org/2000/svg'/>", "no es una imagen"),
        (b"RIFF\x00\x00\x00\x00WEBPVP8 ", "no es una imagen"),
        (picture()[:120], "no es una imagen"),
        (picture() + b"<script>", "no es una imagen"),
        (picture().replace(b"IDAT", b"IDAX"), "no es una imagen"),
        (jpeg()[:-2], "no es una imagen"),
        (jpeg()[:20] + b"\xff\xd9", "no es una imagen"),
        (jpeg((5001, 40)), "más de 5000 px"),
        (picture(size=(10, 10)), "al menos 32 px"),
        (picture(size=(5001, 40)), "más de 5000 px"),
        (b"\x89PNG" + b"0" * (2 * 1024 * 1024), "más de 2 MB"),
    ],
)
def test_rejects_bad_files(company: Company, root: Any, content: bytes, message: str) -> None:
    response = upload(admin_for(root), company, content)
    assert response.status_code == 200
    assert message in response.context["adminform"].form.errors["logo"][0]
    company.refresh_from_db()
    assert company.logo_version == ""


def test_scope(company: Company) -> None:
    other = make_company("OTRA")
    make_role("org-admin", "organization.manage_company", "organization.view_company")
    make_role("org-reader", "organization.view_company")
    manager = make_user("manager", "org-admin", access=((company, None),))
    reader = make_user("reader", "org-reader", access=((company, None),))
    client = admin_for(manager)

    assert upload(client, company, picture()).status_code == 302
    # Una empresa fuera del alcance no se ve ni se cambia.
    upload(client, other, picture())
    other.refresh_from_db()
    assert other.logo_version == ""
    company.refresh_from_db()
    url = f"/api/v1/companies/{company.pk}/logo/"
    assert client_for(reader).get(url).status_code == 200

    # Quien solo consulta ve el logo actual, sin poder cambiarlo.
    reading = admin_for(reader)
    page = reading.get(change_url(company))
    assert page.status_code == 200
    assert 'type="file"' not in page.content.decode()
    assert upload(reading, company, picture(color="blue")).status_code == 403

    stranger = make_user("stranger", "org-reader", access=((other, None),))
    assert client_for(stranger).get(url).status_code == 404
    assert Client().get(url).status_code == 401
