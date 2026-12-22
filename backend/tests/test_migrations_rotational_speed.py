"""Migración catalog.0005 (velocidad de rotación): actualización, repetición, conflicto y reversión."""

import importlib
import uuid
from typing import Any

import pytest
from django.db import connection

from .test_migrations_sprint03 import final_nodes, migrate

BEFORE = [("catalog", "0004_code_charset")]
pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def codes(apps: Any) -> set[str]:
    units = apps.get_model("catalog", "UnitOfMeasure").objects
    return set(units.filter(dimension__code="rotational_speed").values_list("code", flat=True))


def new_unit(apps: Any, code: str, dimension: str, factor: int) -> Any:
    return apps.get_model("catalog", "UnitOfMeasure").objects.create(
        id=uuid.uuid4(),
        code=code,
        name=code,
        symbol=code,
        factor=factor,
        dimension=apps.get_model("catalog", "Dimension").objects.get(code=dimension),
    )


def test_upgrade_repeat_and_reversal() -> None:
    final = final_nodes()
    try:
        old = migrate(BEFORE)
        units = old.get_model("catalog", "UnitOfMeasure").objects
        previous = set(units.values_list("pk", "code", "factor", "offset"))
        assert len(previous) == 15 and codes(old) == set()

        apps = migrate(final)
        units = apps.get_model("catalog", "UnitOfMeasure").objects
        assert codes(apps) == {"rpm", "rps"}
        assert previous < set(units.values_list("pk", "code", "factor", "offset"))
        # Repetirla no duplica ni modifica.
        rows = set(units.values_list("pk", "factor", "updated_at"))
        module = importlib.import_module("apps.catalog.migrations.0005_rotational_speed")
        module.forward(apps, None)
        assert set(units.values_list("pk", "factor", "updated_at")) == rows

        # Se revierte sin tocar lo demás y se vuelve a aplicar.
        old = migrate(BEFORE)
        assert codes(old) == set()
        assert (
            not old.get_model("catalog", "Dimension")
            .objects.filter(code="rotational_speed")
            .exists()
        )
        remaining = old.get_model("catalog", "UnitOfMeasure").objects
        assert set(remaining.values_list("pk", "code", "factor", "offset")) == previous
        assert codes(migrate(final)) == {"rpm", "rps"}
    finally:
        migrate(final)


@pytest.mark.parametrize("use", ["capability", "unit", "material"])
def test_reversal_stops_when_in_use(use: str) -> None:
    final = final_nodes()
    apps = migrate(final)
    company = apps.get_model("organization", "Company").objects.create(
        id=uuid.uuid4(), code="RV", legal_name="RV", trade_name="RV", tax_id="9", country="CO"
    )
    if use == "capability":
        kind = apps.get_model("assets", "EquipmentType").objects.create(
            id=uuid.uuid4(), company=company, code="T", name="T"
        )
        apps.get_model("assets", "EquipmentTypeCapability").objects.create(
            id=uuid.uuid4(),
            equipment_type=kind,
            code="VEL",
            name="Velocidad",
            data_type="decimal",
            unit_dimension=apps.get_model("catalog", "Dimension").objects.get(
                code="rotational_speed"
            ),
        )
    elif use == "unit":
        new_unit(apps, "krpm", "rotational_speed", 1000)
    else:
        apps.get_model("catalog", "Material").objects.create(
            id=uuid.uuid4(),
            company=company,
            code="M",
            name="M",
            material_type="other",
            base_uom=apps.get_model("catalog", "UnitOfMeasure").objects.get(code="rps"),
        )
    try:
        with pytest.raises(RuntimeError, match="velocidad de rotación"):
            migrate(BEFORE)
        assert codes(migrate(final)) >= {"rpm", "rps"}
    finally:
        migrate(final)


def test_existing_unit_with_another_meaning_stops_the_upgrade() -> None:
    final = final_nodes()
    old = migrate(BEFORE)
    unit = new_unit(old, "RPM", "count", 1)
    try:
        with pytest.raises(RuntimeError, match="«RPM» con otra dimensión"):
            migrate(final)
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM catalog_dimension WHERE code = 'rotational_speed'")
            assert cursor.fetchone() is None
    finally:
        unit.delete()
        migrate(final)


def test_capability_limits_migration_is_reversible() -> None:
    """assets.0004 reemplaza dos funciones; revertirla deja las de 0002 y se puede reaplicar."""

    def body() -> str:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT string_agg(prosrc, '' ORDER BY proname) FROM pg_proc "
                "WHERE proname LIKE 'assets_capability%'"
            )
            return str(cursor.fetchone()[0])

    final = final_nodes()
    current = body()
    try:
        migrate([("assets", "0003_initial_states")])
        assert body() != current and "factor" not in body()
        migrate(final)
        assert body() == current
    finally:
        migrate(final)
