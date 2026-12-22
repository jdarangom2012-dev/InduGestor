"""Asignaciones de rol administradas desde Jazzmin con el mismo alcance de la API."""

from typing import Any

import pytest
from django.contrib.admin.sites import AdminSite
from django.test import RequestFactory
from django.utils import timezone

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.security.admin import RoleAssignmentAdmin
from apps.security.models import Role, RoleAssignment

from .conftest import make_user

pytestmark = pytest.mark.django_db


def request_for(user: User) -> Any:
    request = RequestFactory().post("/admin/security/roleassignment/add/")
    request.user = user
    return request


def form_data(target: User, role: Role, company: Any, plant: Any = None) -> dict[str, str]:
    return {
        "user": str(target.pk),
        "role": str(role.pk),
        "company": str(company.pk),
        "plant": str(plant.pk) if plant else "",
        "valid_from_0": timezone.localdate().isoformat(),
        "valid_from_1": "00:00:00",
        "valid_until_0": "",
        "valid_until_1": "",
    }


def test_superusuario_crea_asignacion_desde_jazzmin(org: dict[str, Any]) -> None:
    actor = make_user("raiz.jazzmin", superuser=True)
    target = User.objects.create_user("nuevo", "nuevo@planta.test", "Temporal-segura-2027")
    role = Role.objects.get(code="plant-admin")
    model_admin = RoleAssignmentAdmin(RoleAssignment, AdminSite())
    request = request_for(actor)
    form = model_admin.get_form(request)(data=form_data(target, role, org["a"], org["plant_a1"]))
    assert form.is_valid(), form.errors
    row = form.save(commit=False)
    model_admin.save_model(request, row, form, change=False)
    assert RoleAssignment.objects.filter(
        user=target, role=role, plant=org["plant_a1"], created_by=actor
    ).exists()
    assert AuditEvent.objects.filter(
        action=AuditEvent.Action.ASSIGNMENT_CREATED,
        actor=actor,
        plant_id=org["plant_a1"].pk,
    ).exists()


def test_administrador_de_planta_solo_ve_y_asigna_su_planta(
    org: dict[str, Any], plant_admin: User
) -> None:
    plant_admin.is_staff = True
    plant_admin.save(update_fields=["is_staff"])
    target = User.objects.create_user(
        "invitado.planta",
        "invitado.planta@planta.test",
        "Temporal-segura-2027",
        invited_by=plant_admin,
    )
    role = Role.objects.get(code="operator")
    model_admin = RoleAssignmentAdmin(RoleAssignment, AdminSite())
    request = request_for(plant_admin)
    form_class = model_admin.get_form(request)
    form = form_class(data=form_data(target, role, org["a"], org["plant_a1"]))
    assert form.fields["company"].queryset.filter(pk=org["a"].pk).exists()
    assert not form.fields["company"].queryset.filter(pk=org["b"].pk).exists()
    assert form.fields["plant"].queryset.filter(pk=org["plant_a1"].pk).exists()
    assert not form.fields["plant"].queryset.filter(pk=org["plant_a2"].pk).exists()
    assert form.is_valid(), form.errors
    row = form.save(commit=False)
    model_admin.save_model(request, row, form, change=False)
    assert row.plant_id == org["plant_a1"].pk

    outside = form_class(data=form_data(target, role, org["a"], org["plant_a2"]))
    assert not outside.is_valid()


def test_jazzmin_impide_autoasignacion(org: dict[str, Any], plant_admin: User) -> None:
    plant_admin.is_staff = True
    plant_admin.save(update_fields=["is_staff"])
    role = Role.objects.get(code="operator")
    model_admin = RoleAssignmentAdmin(RoleAssignment, AdminSite())
    request = request_for(plant_admin)
    form = model_admin.get_form(request)(
        data=form_data(plant_admin, role, org["a"], org["plant_a1"])
    )
    assert not form.is_valid()


def test_asignaciones_se_retiran_y_no_se_borran(
    org: dict[str, Any], plant_admin: User, viewer: User
) -> None:
    plant_admin.is_staff = True
    plant_admin.save(update_fields=["is_staff"])
    row = RoleAssignment.objects.get(user=viewer, company=org["a"])
    # El administrador de planta no cubre el alcance corporativo del usuario.
    model_admin = RoleAssignmentAdmin(RoleAssignment, AdminSite())
    request = request_for(plant_admin)
    assert not model_admin.has_change_permission(request, row)
    assert not model_admin.has_delete_permission(request, row)


@pytest.mark.parametrize("scope", ["company", "plant"])
def test_asignacion_repetida_se_rechaza_en_el_formulario(org: dict[str, Any], scope: str) -> None:
    """Repetir rol y alcance activos muestra un error en el formulario, no un error 500."""
    actor = make_user(f"raiz.repetida.{scope}", superuser=True)
    target = User.objects.create_user(
        f"repetido.{scope}", f"rep.{scope}@planta.test", "Temporal-segura-2027"
    )
    plant = org["plant_a1"] if scope == "plant" else None
    role = Role.objects.get(code="plant-admin" if plant else "corporate-admin")
    model_admin = RoleAssignmentAdmin(RoleAssignment, AdminSite())
    request = request_for(actor)
    first = model_admin.get_form(request)(data=form_data(target, role, org["a"], plant))
    assert first.is_valid(), first.errors
    model_admin.save_model(request, first.save(commit=False), first, change=False)
    again = model_admin.get_form(request)(data=form_data(target, role, org["a"], plant))
    assert not again.is_valid()
    assert "ya tiene ese rol activo" in str(again.errors)
    assert RoleAssignment.objects.filter(user=target, role=role).count() == 1
