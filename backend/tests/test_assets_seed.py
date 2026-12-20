"""Seeds de recursos: roles explícitos e idempotentes y demostración ficticia sin secretos."""

import json

import pytest
from django.contrib.auth.models import Group
from django.core import serializers
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.assets import configuration
from apps.assets.models import DeviceDefinition, Equipment, LogicalSignal, PlantConfiguration
from apps.organization.models import Plant
from apps.security.models import Role, RoleAssignment

from .assets_support import ENGINEER

pytestmark = pytest.mark.django_db


def perms(group: str, app: str = "assets") -> set[str]:
    return set(
        Group.objects.get(name=group)
        .permissions.filter(content_type__app_label=app)
        .values_list("codename", flat=True)
    )


def test_roles_are_not_granted_by_migration_and_seed_is_idempotent() -> None:
    assert not Group.objects.filter(name=ENGINEER).exists()
    assert perms("Administrador corporativo") == set()
    before = perms("Supervisor", "organization")
    for _ in range(2):
        call_command("seed_assets_roles", verbosity=0)
    assert len(perms("Administrador corporativo")) == 9
    assert perms("Administrador corporativo") - perms(ENGINEER) == {"manage_equipment_types"}
    assert perms("Administrador de planta") == {
        "view_resources",
        "manage_equipment",
        "validate_configuration",
        "view_configuration_history",
    }
    for name in ("Supervisor", "Calidad", "Operario"):
        assert perms(name) == {"view_resources"}
    assert perms("Auditor") == {"view_resources", "view_configuration_history"}
    assert perms("Supervisor", "organization") == before
    role = Role.objects.get(code="automation-engineer")
    assert role.system_role and role.group.name == ENGINEER
    assert not RoleAssignment.objects.exists()


def test_demo_requires_organization_seed_and_is_blocked_in_production(settings) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(CommandError, match="seed_organization_demo"):
        call_command("seed_assets_demo", verbosity=0)
    settings.APP_ENV = "production"
    with pytest.raises(CommandError, match="producción"):
        call_command("seed_assets_demo", verbosity=0)


def test_demo_is_idempotent_valid_and_has_no_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEMO_USER_PASSWORD", "x" * 16 + "Aa1!")
    call_command("seed_organization_demo", verbosity=0)
    for _ in range(2):
        call_command("seed_assets_demo", verbosity=0)
    assert (Equipment.objects.count(), LogicalSignal.objects.count()) == (5, 3)
    plant = Plant.objects.get(code="PN")
    report = configuration.validate(configuration.load_plant(plant))
    assert report.valid, report.errors
    assert PlantConfiguration.objects.get(plant=plant).dirty
    # El rol de ingeniería no se entrega: se asigna con el flujo existente de Seguridad.
    roles = RoleAssignment.objects.filter(user__username="ingenieria.a")
    assert [item.role.group.name for item in roles] == ["Operario"]
    assert RoleAssignment.objects.filter(user__username="operario.a", plant=plant).count() == 1
    dump = serializers.serialize(
        "json", [*Equipment.objects.all(), *DeviceDefinition.objects.all()]
    )
    from apps.assets.validators import sensitive_content

    for row in json.loads(dump):
        for value in row["fields"].values():
            assert not isinstance(value, str) or sensitive_content(value) is None
