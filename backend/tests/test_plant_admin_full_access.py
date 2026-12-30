"""Administrador de planta con acceso a todo menos crear empresas, ajustable desde Jazzmin."""

from typing import Any

import pytest
from django.contrib.auth.models import Group, Permission
from django.core.management import call_command, get_commands
from django.test import Client
from django.urls import reverse

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.security import authz as rules
from apps.security.grants import functional_permissions, label
from apps.security.models import Role

from .conftest import client_for, make_user

pytestmark = pytest.mark.django_db

PLANT_ADMIN = "Administrador de planta"
ROLE_SEEDS = sorted(n for n in get_commands() if n.startswith("seed_") and n.endswith("_roles"))


def seed_all() -> None:
    for name in ROLE_SEEDS:
        call_command(name, verbosity=0)


def role_labels() -> set[str]:
    return set(rules.role_perms(Role.objects.get(code="plant-admin")))


@pytest.fixture
def root_admin(db: None) -> Client:
    client = Client()
    client.force_login(
        make_user("raiz.roles", superuser=True),
        backend="apps.accounts.backends.UsernameOrEmailBackend",
    )
    return client


def save_role(client: Client, role: Role, labels: set[str], reason: str = "Ajuste") -> Any:
    ids = [p.pk for p in Permission.objects.select_related("content_type") if label(p) in labels]
    return client.post(
        reverse("admin:security_role_change", args=[role.pk]),
        {
            "description": role.description,
            "is_active": "on",
            "permissions": ids,
            "reason": reason,
        },
    )


def test_seed_grants_everything_except_creating_companies() -> None:
    call_command("seed_plant_admin_roles", verbosity=0)
    granted = role_labels()
    assert {label(p) for p in functional_permissions()} <= granted
    assert "organization.add_company" not in granted
    # Cubre todos los permisos con alcance de empresa y una muestra de cada módulo.
    assert rules.COMPANY_LEVEL_PERMS - rules.SUPERUSER_ONLY_PERMS <= granted | {
        "release.manage",
        "pilot.approve",
    }
    assert {"edge.manage_tokens", "integrations.view", "reports.export", "oee.view"} <= granted
    before = Group.objects.get(name=PLANT_ADMIN).permissions.count()
    call_command("seed_plant_admin_roles", verbosity=0)
    assert Group.objects.get(name=PLANT_ADMIN).permissions.count() == before


def test_scope_is_kept(org: dict[str, Any]) -> None:
    seed_all()
    plant_user = make_user("planta.total", PLANT_ADMIN, access=((org["a"], org["plant_a1"]),))
    company_user = make_user("empresa.total", PLANT_ADMIN, access=((org["a"], None),))
    in_plant = rules.Authorization.for_user(plant_user)
    in_company = rules.Authorization.for_user(company_user)
    plant = (org["plant_a1"].pk, org["a"].pk)
    assert in_plant.has_perm("orders.create", plant=plant)
    assert not in_plant.has_perm("recipes.create", plant=plant)
    assert in_company.has_perm("recipes.create", company_id=org["a"].pk)
    assert in_company.has_perm("integrations.manage", company_id=org["a"].pk)
    assert not in_company.has_perm("recipes.create", company_id=org["b"].pk)
    for authorization in (in_plant, in_company):
        assert not authorization.has_perm("organization.add_company")


def test_only_superuser_creates_companies(org: dict[str, Any]) -> None:
    seed_all()
    user = make_user("empresa.total", PLANT_ADMIN, access=((org["a"], None),))
    data = {"code": "NUEVA", "legal_name": "Nueva S.A.S.", "trade_name": "Nueva"}
    url = "/api/v1/companies/"
    assert client_for(user).post(url, data, format="json").status_code == 403


def test_only_the_superuser_assigns_plant_admin(org: dict[str, Any]) -> None:
    seed_all()
    corporate = make_user("corp.asigna", "Administrador corporativo", access=((org["a"], None),))
    target = User.objects.create_user("nuevo", "nuevo@planta.test", "Temporal-segura-2027")
    authorization = rules.Authorization.for_user(corporate)
    role = Role.objects.get(code="plant-admin")
    root = rules.Authorization.for_user(make_user("raiz.asigna", superuser=True))
    for plant_id in (org["plant_a1"].pk, None):
        with pytest.raises(rules.Denied) as error:
            rules.check_assignment(authorization, target, role, org["a"].pk, plant_id)
        assert error.value.code == "superuser_role"
        rules.check_assignment(root, target, role, org["a"].pk, plant_id)
    # Los demás roles los sigue asignando.
    operator = Role.objects.get(code="operator")
    rules.check_assignment(authorization, target, operator, org["a"].pk, org["plant_a1"].pk)


def test_jazzmin_removal_survives_seeds_and_can_be_undone(root_admin: Client) -> None:
    seed_all()
    role = Role.objects.get(code="plant-admin")
    everything = role_labels()
    page = root_admin.get(reverse("admin:security_role_change", args=[role.pk]))
    assert page.status_code == 200
    assert "Crear empresas" not in page.content.decode()

    # Uno que da su módulo y otro que solo da el comando del administrador de planta.
    removed = {"orders.view", "recipes.approve"}
    assert save_role(root_admin, role, everything - removed).status_code == 302
    assert role_labels() == everything - removed
    event = AuditEvent.objects.get(action=AuditEvent.Action.ROLE_PERMISSIONS_CHANGED)
    assert event.entity_id == str(role.pk)
    seed_all()
    assert role_labels() == everything - removed

    assert save_role(root_admin, role, everything).status_code == 302
    assert not role.withheld_permissions.exists()
    seed_all()
    assert role_labels() == everything


def test_groups_screen_removal_is_also_remembered() -> None:
    seed_all()
    group = Group.objects.get(name=PLANT_ADMIN)
    permission = Permission.objects.get(content_type__app_label="quality", codename="view")
    group.permissions.remove(permission)
    seed_all()
    assert "quality.view" not in role_labels()


def test_jazzmin_requires_reason_and_superuser(root_admin: Client, org: dict[str, Any]) -> None:
    seed_all()
    role = Role.objects.get(code="plant-admin")
    before = role_labels()
    assert save_role(root_admin, role, set(), reason="").status_code == 200
    assert role_labels() == before

    staff = make_user("planta.staff", PLANT_ADMIN, access=((org["a"], None),))
    User.objects.filter(pk=staff.pk).update(is_staff=True)
    client = Client()
    client.force_login(staff, backend="apps.accounts.backends.UsernameOrEmailBackend")
    assert save_role(client, role, set()).status_code == 403
    assert role_labels() == before
