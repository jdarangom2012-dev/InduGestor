"""Migración de recursos industriales desde el estado del Sprint 03 con datos, y su reversión."""

import uuid
from typing import Any

import pytest
from django.db import connection

from .test_migrations_sprint03 import final_nodes, migrate, role_perms, seed_sprint02

SPRINT03 = [
    ("assets", None),
    ("audit", "0004_alter_auditevent_action"),
    ("organization", "0005_remove_organizationaccess"),
]


def seed_sprint03(apps: Any) -> dict[str, Any]:
    """Estructura, catálogo y roles como quedan en producción al cerrar el Sprint 03."""
    seeded = seed_sprint02(apps)
    company = apps.get_model("organization", "Company").objects.get(pk=seeded["company"])
    kg = apps.get_model("catalog", "UnitOfMeasure").objects.get(code="kg")
    material = apps.get_model("catalog", "Material").objects.create(
        id=uuid.uuid4(), company=company, code="M", name="M", base_uom=kg, material_type="other"
    )
    return {**seeded, "material": material.pk, "perms": role_perms(apps)}


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_upgrade_from_sprint03_and_reversal() -> None:
    final = final_nodes()
    try:
        seeded = seed_sprint03(migrate(SPRINT03))
        assert not [t for t in connection.introspection.table_names() if t.startswith("assets_")]
        apps = migrate(final)
        assert apps.get_model("assets", "EquipmentStateDefinition").objects.count() == 7
        assert apps.get_model("catalog", "Material").objects.filter(pk=seeded["material"]).exists()
        # La migración no cambia roles: los permisos se asignan con seed_assets_roles.
        groups = apps.get_model("auth", "Group").objects
        assert not groups.filter(permissions__content_type__app_label="assets").exists()
        assert role_perms(apps) >= seeded["perms"]
        assert (
            apps.get_model("audit", "AuditEvent")
            .objects.filter(correlation_id="corr-s02-0001")
            .exists()
        )
        # Con recursos registrados la reversión se detiene sin perder nada.
        company = apps.get_model("organization", "Company").objects.get(pk=seeded["company"])
        apps.get_model("assets", "EquipmentType").objects.create(
            id=uuid.uuid4(), company=company, code="T", name="T"
        )
        with pytest.raises(RuntimeError, match="recursos industriales"):
            migrate(SPRINT03)
        apps = migrate(final)
        types = apps.get_model("assets", "EquipmentType").objects
        assert types.count() == 1
        types.all().delete()
        # Sin ellos, revertir quita tablas, disparadores y funciones.
        migrate(SPRINT03)
        tables = connection.introspection.table_names()
        assert not [name for name in tables if name.startswith("assets_")]
        with connection.cursor() as cursor:
            cursor.execute("SELECT proname FROM pg_proc WHERE proname LIKE 'assets\\_%'")
            assert cursor.fetchall() == []
        apps = migrate(final)
        assert apps.get_model("assets", "EquipmentStateDefinition").objects.count() == 7
        assert apps.get_model("catalog", "Material").objects.filter(pk=seeded["material"]).exists()
    finally:
        migrate(final)
