"""Alta de sedes y plantas en Jazzmin con las reglas de la API."""

from typing import Any

import pytest
from django.core.management import call_command
from django.urls import reverse

from apps.audit.models import AuditEvent
from apps.organization.models import Plant, Site

from .conftest import client_for, make_role, make_user
from .test_company_logo import admin_for, make_company

pytestmark = pytest.mark.django_db

ADD_SITE = "admin:organization_site_add"
ADD_PLANT = "admin:organization_plant_add"


@pytest.fixture
def root() -> Any:
    return make_user("root", superuser=True)


def site_data(company: Any, **extra: str) -> dict[str, str]:
    return {"company": str(company.pk), "code": "S1", "name": "Sede", "city": "Cali", **extra}


def make_site(company: Any, code: str = "S1") -> Site:
    return Site.objects.create(
        company=company,
        code=code,
        name=f"Sede {code}",
        city="Cali",
        country="CO",
        timezone="America/Bogota",
    )


def test_superuser_creates_site_and_plant(root: Any) -> None:
    company = make_company("ACME")
    client = admin_for(root)
    for model, add in (("site", ADD_SITE), ("plant", ADD_PLANT)):
        listing = client.get(reverse(f"admin:organization_{model}_changelist"))
        assert reverse(add) in listing.content.decode()

    assert client.post(reverse(ADD_SITE), site_data(company)).status_code == 302
    site = Site.objects.get()
    # País y zona horaria vacíos se heredan de la empresa.
    assert (site.company, site.country, site.timezone) == (company, "CO", "America/Bogota")
    assert site.created_by == root

    form = client.get(reverse(ADD_PLANT)).content.decode()
    assert "ACME · Empresa ACME › S1 · Sede" in form
    data = {"site": str(site.pk), "code": "P1", "name": "Planta"}
    assert client.post(reverse(ADD_PLANT), data).status_code == 302
    plant = Plant.objects.get()
    assert (plant.site, plant.company, plant.timezone) == (site, company, "America/Bogota")

    events = AuditEvent.objects.filter(action="organization.created")
    assert {(e.entity_type, e.company_id) for e in events} == {
        ("site", company.pk),
        ("plant", company.pk),
    }
    assert client_for(root).get(f"/api/v1/plants/{plant.pk}/").status_code == 200


def test_rejects_duplicates_and_inactive_parents(root: Any) -> None:
    company, other = make_company("ACME"), make_company("OTRA")
    site = make_site(company)
    client = admin_for(root)

    response = client.post(reverse(ADD_SITE), site_data(company, code="s1"))
    errors = response.context["adminform"].form.errors
    assert errors == {"code": ["Ya existe una sede con este código en la empresa."]}
    # El mismo código sí vale en otra empresa.
    assert client.post(reverse(ADD_SITE), site_data(other)).status_code == 302

    company.is_active = False
    company.save()
    response = client.post(reverse(ADD_SITE), site_data(company, code="S2"))
    assert list(response.context["adminform"].form.errors) == ["company"]
    plant = {"site": str(site.pk), "code": "P1", "name": "Planta"}
    response = client.post(reverse(ADD_PLANT), plant)
    assert list(response.context["adminform"].form.errors) == ["site"]
    assert not Plant.objects.exists()


def test_only_the_superuser_creates_sites() -> None:
    company = make_company("ACME")
    site = make_site(company)
    plant = Plant.objects.create(site=site, code="P1", name="P1", timezone="America/Bogota")
    perms = ("organization.manage_company", "organization.view_company")
    make_role("org-admin", *perms, "organization.view_site", "organization.view_plant")
    manager = make_user("manager", "org-admin", access=((company, None),))
    panel, api = admin_for(manager), client_for(manager)
    plant_data = {"site": str(site.pk), "code": "P2", "name": "Planta"}
    assert panel.get(reverse(ADD_SITE)).status_code == 403
    assert panel.post(reverse(ADD_SITE), site_data(company, code="S2")).status_code == 403
    assert panel.post(reverse(ADD_PLANT), plant_data).status_code == 403
    assert (
        api.post("/api/v1/sites/", site_data(company, code="S2"), format="json").status_code == 403
    )
    assert (Site.objects.count(), Plant.objects.count()) == (1, 1)
    # En la aplicación, quien administra toda la empresa sí crea plantas en sus sedes.
    assert api.post("/api/v1/plants/", plant_data, format="json").status_code == 201
    # Modificar las que ya existen sigue igual.
    url = f"/api/v1/plants/{plant.pk}/"
    assert api.patch(url, {"name": "Planta norte"}, format="json").status_code == 200


def test_plant_administrator_of_the_company_creates_the_plant() -> None:
    call_command("seed_plant_admin_roles", verbosity=0)
    company = make_company("ACME")
    site = make_site(company)
    # Con la planta vacía administra toda la empresa y puede crear su planta, no sedes.
    api = client_for(make_user("acme.planta", "Administrador de planta", access=((company, None),)))
    sede = api.post("/api/v1/sites/", site_data(company, code="S2"), format="json")
    assert sede.status_code == 403
    data = {"site": str(site.pk), "code": "P1", "name": "Planta"}
    assert api.post("/api/v1/plants/", data, format="json").status_code == 201
