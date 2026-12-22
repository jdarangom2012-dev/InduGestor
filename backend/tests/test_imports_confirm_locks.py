"""Confirmación frente a cambios concurrentes de los maestros (revisión 1 del PR 14).

La confirmación bloquea planta, áreas, líneas, unidades, productos y materiales del lote antes de
escribir. Dos casos por maestro:

- Una desactivación que llega mientras se confirma espera a que la confirmación termine.
- Una desactivación en curso hace esperar a la confirmación, que luego la ve y rechaza la orden.

Además, la confirmación usa los identificadores resueltos en la vista previa: cambiar después una
equivalencia o un código alterno no cambia lo que se confirma.
"""

import threading
from typing import Any

import pytest
from django.db import connection, transaction

from apps.catalog.models import AlternateCode, Material, Product, UnitOfMeasure
from apps.imports import services as import_services
from apps.imports.access import ImportsAccess
from apps.imports.models import CodeMapping
from apps.orders.models import OrderRequirement, ProductionOrder
from apps.organization.models import ProductionLine

from .conftest import make_user
from .imports_support import aord_amat_definition, approved_profile, files, masters, sample
from .orders_support import PLANNER, approved_recipe, seed_all, sequence
from .recipes_support import material, unit
from .test_orders_concurrency import fake_request
from .test_recipes_concurrency import run_pair

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def with_line(definition: dict[str, Any]) -> dict[str, Any]:
    """La columna 9 de la cabecera (``0200``) es la línea, por equivalencia."""
    trim = [{"op": "trim"}]
    definition["fields"]["header"]["line"] = {"source": {"column": 9}, "transforms": trim}
    return definition


def prepare(org: dict[str, Any], code: str) -> dict[str, Any]:
    seed_all()
    company, plant = org["a"], org["plant_a1"]
    data = masters(company)
    approved_recipe(company)
    sequence(company, plant)
    CodeMapping.objects.create(
        company=company,
        system="ERPX",
        kind="line",
        external_code="0200",
        internal_id=org["line_a"].pk,
    )
    # Unidad no base (g): una unidad base no se puede desactivar (cat_unit_base_active).
    CodeMapping.objects.filter(company=company, kind="unit").update(internal_id=unit("g").pk)
    planner = make_user(f"plan-{code.lower()}", PLANNER, access=((company, plant),))
    version = approved_profile(company, with_line(aord_amat_definition()), code)
    access = ImportsAccess.for_user(planner)
    header, detail = sample()
    batch = import_services.upload(
        fake_request(planner), access, plant=plant, version=version, files=files(header, detail)
    )
    assert batch.status == "preview", list(batch.messages.values_list("code", "field", "message"))
    return {**data, "planner": planner, "access": access, "batch": batch}


def target(kind: str, org: dict[str, Any], data: dict[str, Any]) -> tuple[str, Any]:
    """Tabla y clave del maestro que se desactiva."""
    rows = {
        "product": (Product._meta.db_table, data["product"].pk),
        "material": (Material._meta.db_table, data["mats"][0].pk),
        "unit": (UnitOfMeasure._meta.db_table, unit("g").pk),
        "line": (ProductionLine._meta.db_table, org["line_a"].pk),
    }
    return rows[kind]


def deactivate(table: str, pk: Any) -> None:
    with connection.cursor() as cursor:
        cursor.execute(f'UPDATE "{table}" SET is_active = false WHERE id = %s', [pk])


def is_active(table: str, pk: Any) -> bool:
    with connection.cursor() as cursor:
        cursor.execute(f'SELECT is_active FROM "{table}" WHERE id = %s', [pk])
        return bool(cursor.fetchone()[0])


KINDS = ["product", "material", "unit", "line"]


@pytest.mark.parametrize("kind", KINDS)
def test_deactivation_waits_for_running_confirmation(
    org: dict[str, Any], kind: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = prepare(org, f"W{kind[:3].upper()}")
    table, pk = target(kind, org, data)
    paused = threading.Event()
    resume = threading.Event()
    original = import_services._lock_masters

    def lock_and_pause(*args: Any) -> Any:
        found = original(*args)
        paused.set()
        resume.wait(10)
        return found

    monkeypatch.setattr(import_services, "_lock_masters", lock_and_pause)
    result: dict[str, Any] = {}

    def holder(locked: threading.Event, release: threading.Event) -> None:
        def run() -> None:
            try:
                batch = import_services.confirm(
                    fake_request(data["planner"]), data["access"], data["batch"]
                )
                result["status"] = batch.status
            finally:
                connection.close()

        worker = threading.Thread(target=run)
        worker.start()
        assert paused.wait(10)
        locked.set()
        release.wait(10)
        resume.set()
        worker.join(15)

    def contender() -> bool:
        with transaction.atomic():
            deactivate(table, pk)
        return True

    waited, outcome = run_pair(holder, contender)
    assert waited, f"desactivar {kind} debió esperar a la confirmación"
    assert outcome == {"result": True}
    assert result == {"status": "completed"}
    assert ProductionOrder.objects.filter(import_batch_id=data["batch"].pk).count() == 2
    assert not is_active(table, pk)


@pytest.mark.parametrize("kind", KINDS)
def test_confirmation_waits_and_sees_committed_deactivation(org: dict[str, Any], kind: str) -> None:
    data = prepare(org, f"S{kind[:3].upper()}")
    table, pk = target(kind, org, data)

    def holder(locked: threading.Event, release: threading.Event) -> None:
        with transaction.atomic():
            deactivate(table, pk)
            locked.set()
            release.wait(10)

    def contender() -> str:
        return import_services.confirm(
            fake_request(data["planner"]), data["access"], data["batch"]
        ).status

    waited, outcome = run_pair(holder, contender)
    assert waited, f"la confirmación debió esperar la desactivación de {kind}"
    # Atómico: una orden rechazada revierte el lote completo.
    assert outcome == {"result": "failed"}
    assert not ProductionOrder.objects.filter(import_batch_id=data["batch"].pk).exists()


def test_confirmation_uses_codes_resolved_in_preview(org: dict[str, Any]) -> None:
    data = prepare(org, "RES")
    company = org["a"]
    # Después de la vista previa, el código Z0001 pasa a otro material y la línea a otra.
    other = material(company, "MP-OTRO")
    AlternateCode.objects.filter(material=data["mats"][0], code="Z0001").update(is_active=False)
    AlternateCode.objects.create(
        company=company, catalog_type="material", material=other, system="ERPX", code="Z0001"
    )
    CodeMapping.objects.filter(kind="line", external_code="0200").update(is_active=False)

    batch = import_services.confirm(fake_request(data["planner"]), data["access"], data["batch"])
    assert batch.status == "completed"
    orders = ProductionOrder.objects.filter(import_batch_id=batch.pk)
    assert {o.line_id for o in orders} == {org["line_a"].pk}
    used = set(
        OrderRequirement.objects.filter(order__in=orders).values_list("material_id", flat=True)
    )
    assert data["mats"][0].pk in used and other.pk not in used
