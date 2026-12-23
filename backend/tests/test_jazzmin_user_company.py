"""Empresa y rol de un usuario desde su ficha en Jazzmin, y el acceso que eso le da al sistema.

Flujo real del panel: el superusuario crea el usuario, en la misma ficha le asigna empresa (o
planta) y rol, y el usuario entra a la aplicación con ese alcance.
"""

from typing import Any

import pytest
from django.test import Client
from django.urls import reverse
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.security.models import Role, RoleAssignment

from .conftest import PASSWORD, login, make_user

pytestmark = pytest.mark.django_db


def admin_client(user: User) -> Client:
    client = Client()
    client.force_login(user)
    return client


def change_url(user: User) -> str:
    return reverse("admin:accounts_user_change", args=[user.pk])


def change_payload(client: Client, target: User, rows: list[dict[str, str]]) -> dict[str, str]:
    """Datos del formulario de la ficha tal como los envía el navegador, con filas nuevas."""
    page = client.get(change_url(target))
    assert page.status_code == 200
    form = page.context["adminform"].form
    data: dict[str, str] = {}
    for name, field in form.fields.items():
        value = form.initial.get(name, field.initial)
        if value is None or name == "password":
            continue
        if isinstance(value, bool):
            if value:
                data[name] = "on"
            continue
        if hasattr(value, "pk"):
            value = value.pk
        data[name] = str(value)
    for name in ("last_login", "date_joined"):
        moment = form.initial.get(name)
        data[f"{name}_0"] = moment.date().isoformat() if moment else ""
        data[f"{name}_1"] = moment.time().strftime("%H:%M:%S") if moment else ""
        data.pop(name, None)
    for inline in page.context["inline_admin_formsets"]:
        formset = inline.formset
        prefix = formset.prefix
        is_new = formset.form.__name__ == "RequestForm"
        total = len(rows) if is_new else formset.initial_form_count()
        data[f"{prefix}-TOTAL_FORMS"] = str(total)
        data[f"{prefix}-INITIAL_FORMS"] = str(formset.initial_form_count())
        data[f"{prefix}-MIN_NUM_FORMS"] = "0"
        data[f"{prefix}-MAX_NUM_FORMS"] = "1000"
        if is_new:
            for index, row in enumerate(rows):
                for key, value in row.items():
                    data[f"{prefix}-{index}-{key}"] = value
        else:
            for index, sub in enumerate(formset.initial_forms):
                data[f"{prefix}-{index}-id"] = str(sub.instance.pk)
                data[f"{prefix}-{index}-user"] = str(target.pk)
    return data


def row(role: Role, company: Any = None, plant: Any = None) -> dict[str, str]:
    return {
        "role": str(role.pk),
        "company": str(company.pk) if company else "",
        "plant": str(plant.pk) if plant else "",
        "valid_from_0": "",
        "valid_from_1": "",
        "valid_until_0": "",
        "valid_until_1": "",
    }


def test_ficha_del_usuario_muestra_la_seccion_de_empresa(org: dict[str, Any]) -> None:
    root = make_user("raiz.ficha", superuser=True)
    target = User.objects.create_user("sin.empresa", "sin.empresa@planta.test", PASSWORD)
    page = admin_client(root).get(change_url(target))
    html = page.content.decode()
    assert "Asignar empresa y rol" in html
    assert "Empresas y roles asignados" in html
    listing = admin_client(root).get(reverse("admin:accounts_user_changelist"))
    assert "Sin empresa" in listing.content.decode()


def test_crear_usuario_lleva_a_su_ficha_para_asignar_empresa(org: dict[str, Any]) -> None:
    root = make_user("raiz.alta", superuser=True)
    client = admin_client(root)
    response = client.post(
        reverse("admin:accounts_user_add"),
        {
            "username": "nueva.supervisora",
            "email": "nueva.supervisora@planta.test",
            "full_name": "Nueva Supervisora",
            "password1": PASSWORD,
            "password2": PASSWORD,
            "usable_password": "true",
        },
    )
    assert response.status_code == 302
    created = User.objects.get(username="nueva.supervisora")
    assert response["Location"] == change_url(created)


def test_superusuario_asigna_empresa_y_el_usuario_entra_con_ese_alcance(
    org: dict[str, Any],
) -> None:
    root = make_user("raiz.asigna", superuser=True)
    target = User.objects.create_user("ana.supervisora", "ana@planta.test", PASSWORD)
    client = admin_client(root)

    # Sin asignaciones: entra, pero no ve ninguna empresa ni opción del sistema.
    api = APIClient(enforce_csrf_checks=True)
    assert login(api, "ana.supervisora").status_code == 200
    assert api.get("/api/v1/me/context/").json()["companies"] == []
    api.post("/api/v1/auth/logout/", HTTP_X_CSRFTOKEN=api.cookies["csrftoken"].value)

    auditor = Role.objects.get(code="auditor")
    plant_admin = Role.objects.get(code="plant-admin")
    data = change_payload(
        client,
        target,
        [row(auditor, company=org["a"]), row(plant_admin, plant=org["plant_a1"])],
    )
    response = client.post(change_url(target), data)
    assert response.status_code == 302, response.context and [
        f.errors for f in response.context["inline_admin_formsets"][-1].formset.forms
    ]

    rows = RoleAssignment.objects.filter(user=target, status="active")
    assert {(r.role.code, r.company_id, r.plant_id) for r in rows} == {
        ("auditor", org["a"].pk, None),
        ("plant-admin", org["a"].pk, org["plant_a1"].pk),
    }
    assert all(r.created_by_id == root.pk for r in rows)
    assert (
        AuditEvent.objects.filter(action=AuditEvent.Action.ASSIGNMENT_CREATED, actor=root).count()
        == 2
    )

    # La ficha muestra las asignaciones y la lista, la empresa.
    page = client.get(change_url(target)).content.decode()
    assert "Planta Uno" in page
    listing = client.get(reverse("admin:accounts_user_changelist")).content.decode()
    assert "Empresa A" in listing

    # El usuario entra y ve su empresa, su planta y las opciones de sus roles.
    api = APIClient(enforce_csrf_checks=True)
    assert login(api, "ana.supervisora").status_code == 200
    me = api.get("/api/v1/auth/me/").json()
    assert set(me["roles"]) >= {"Auditor", "Administrador de planta"}
    assert me["capabilities"]["view_audit"] is True
    assert me["capabilities"]["manage_users"] is True
    assert me["capabilities"]["view_organization"] is True
    assert me["capabilities"]["manage_roles"] is False
    context = api.get("/api/v1/me/context/").json()
    assert [c["id"] for c in context["companies"]] == [str(org["a"].pk)]
    assert "organization.view_company" in context["permissions"]
    companies = api.get("/api/v1/companies/").json()
    items = companies["results"] if isinstance(companies, dict) else companies
    assert [c["id"] for c in items] == [str(org["a"].pk)]
    # La empresa B no está en su alcance.
    assert api.get(f"/api/v1/companies/{org['b'].pk}/").status_code == 404


def test_planta_de_otra_empresa_se_rechaza(org: dict[str, Any]) -> None:
    root = make_user("raiz.valida", superuser=True)
    target = User.objects.create_user("otro", "otro@planta.test", PASSWORD)
    client = admin_client(root)
    operator = Role.objects.get(code="operator")
    data = change_payload(client, target, [row(operator, company=org["b"], plant=org["plant_a1"])])
    response = client.post(change_url(target), data)
    assert response.status_code == 200
    assert "La planta no pertenece a la empresa seleccionada." in response.content.decode()
    assert not RoleAssignment.objects.filter(user=target).exists()


def test_rol_repetido_en_el_mismo_alcance_se_rechaza(org: dict[str, Any], viewer: User) -> None:
    root = make_user("raiz.repite", superuser=True)
    client = admin_client(root)
    existing = RoleAssignment.objects.filter(user=viewer, status="active").first()
    assert existing is not None
    data = change_payload(
        client, viewer, [row(existing.role, company=existing.company, plant=existing.plant)]
    )
    response = client.post(change_url(viewer), data)
    assert response.status_code == 200
    assert "ya tiene ese rol activo" in response.content.decode()


def test_sin_cambios_en_la_seccion_no_crea_asignaciones(org: dict[str, Any]) -> None:
    root = make_user("raiz.nada", superuser=True)
    target = User.objects.create_user("quieto", "quieto@planta.test", PASSWORD)
    client = admin_client(root)
    data = change_payload(client, target, [])
    data["first_name"] = "Quieto"
    response = client.post(change_url(target), data)
    assert response.status_code == 302
    assert not RoleAssignment.objects.filter(user=target).exists()


@pytest.mark.parametrize("page", ["assignment_add", "user_change"])
def test_lista_de_plantas_indica_su_empresa_para_filtrarla(org: dict[str, Any], page: str) -> None:
    """La lista «Planta» lleva la empresa de cada planta y carga el filtro por empresa."""
    root = make_user(f"raiz.filtro.{page}", superuser=True)
    client = admin_client(root)
    if page == "assignment_add":
        url = reverse("admin:security_roleassignment_add")
    else:
        url = change_url(User.objects.create_user("filtro", "filtro@planta.test", PASSWORD))
    html = client.get(url).content.decode()
    assert "admin/plant-by-company.js" in html
    assert "data-plant-by-company" in html
    for plant in (org["plant_a1"], org["plant_b"]):
        assert f'value="{plant.pk}" data-company="{plant.company_id}"' in html
