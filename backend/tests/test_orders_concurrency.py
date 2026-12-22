"""Concurrencia en PostgreSQL: consecutivos, activación de secuencias y confirmaciones.

Deterministas como las del Sprint 05: una transacción toma el bloqueo y espera; la otra arranca,
la prueba la ve esperando en PostgreSQL y recién entonces suelta la primera.
"""

import threading
from typing import Any

import pytest
from django.db import transaction
from django.test import RequestFactory

from apps.imports import services as import_services
from apps.imports.access import ImportsAccess
from apps.imports.models import ImportBatch
from apps.orders import numbering
from apps.orders import services as order_services
from apps.orders.access import OrdersAccess
from apps.orders.models import OrderNumberSequence, ProductionOrder

from .conftest import make_user
from .imports_support import aord_amat_definition, approved_profile, files, masters, sample
from .orders_support import PLANNER, approved_recipe, seed_all, sequence
from .test_recipes_concurrency import run_pair

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def fake_request(user: Any) -> Any:
    request = RequestFactory().post("/")
    request.user = user
    return request


def test_concurrent_numbering_never_repeats(org: dict[str, Any]) -> None:
    plant = org["plant_a1"]
    sequence(org["a"], plant)

    def first(locked: threading.Event, release: threading.Event) -> None:
        with transaction.atomic():
            numbering.issue_number(plant)
            locked.set()
            release.wait(10)

    def second() -> str:
        with transaction.atomic():
            return numbering.issue_number(plant)[0]

    waited, outcome = run_pair(first, second)
    assert waited, "la segunda emisión debió esperar el bloqueo de la secuencia"
    assert outcome == {"result": "OPM-00002"}
    assert OrderNumberSequence.objects.get(plant=plant).issued_count == 2


def test_two_activations_leave_one_effective_sequence(org: dict[str, Any]) -> None:
    seed_all()
    admin = make_user("corp-c", "Administrador corporativo", access=((org["a"], None),))
    plant = org["plant_a1"]
    a = sequence(org["a"], plant, "AAA-", active=False)
    b = sequence(org["a"], plant, "BBB-", active=False)
    access = OrdersAccess.for_user(admin)

    def first(locked: threading.Event, release: threading.Event) -> None:
        with transaction.atomic():
            order_services.activate_sequence(
                fake_request(admin), access, a, "Activación A de prueba"
            )
            locked.set()
            release.wait(10)

    def second() -> str:
        order_services.activate_sequence(fake_request(admin), access, b, "Activación B de prueba")
        return "ok"

    waited, outcome = run_pair(first, second)
    assert waited, "la segunda activación debió esperar a la primera"
    assert outcome == {"result": "ok"}
    active = OrderNumberSequence.objects.filter(plant=plant, status="active")
    assert [s.prefix for s in active] == ["BBB-"]
    assert OrderNumberSequence.objects.get(pk=a.pk).status == "retired"


def test_concurrent_confirmations_do_not_duplicate_orders(org: dict[str, Any]) -> None:
    seed_all()
    company, plant = org["a"], org["plant_a1"]
    masters(company)
    approved_recipe(company)
    sequence(company, plant)
    planner = make_user("plan-c", PLANNER, access=((company, plant),))
    version = approved_profile(
        company, aord_amat_definition(duplicate_file="allow_with_reason"), "CONC"
    )
    access = ImportsAccess.for_user(planner)
    header, detail = sample()
    batches = []
    for suffix in ("1", "2"):
        batch = import_services.upload(
            fake_request(planner),
            access,
            plant=plant,
            version=version,
            files=files(header, detail, suffix),
            duplicate_reason="Carga paralela de prueba",
        )
        assert batch.status == "preview"
        batches.append(batch)

    def first(locked: threading.Event, release: threading.Event) -> None:
        with transaction.atomic():
            import_services.confirm(fake_request(planner), access, batches[0])
            locked.set()
            release.wait(10)

    def second() -> str:
        return import_services.confirm(fake_request(planner), access, batches[1]).status

    waited, outcome = run_pair(first, second)
    assert waited, "la segunda confirmación debió esperar a la primera"
    # La segunda espera los bloqueos de maestros; al seguir ve las órdenes ya creadas
    # con el mismo contenido y las omite, sin duplicarlas.
    assert outcome == {"result": "completed"}
    assert ProductionOrder.objects.count() == 2
    second_batch = ImportBatch.objects.get(pk=batches[1].pk)
    assert set(second_batch.orders.values_list("result", flat=True)) == {"skipped"}
    first_orders = set(ProductionOrder.objects.values_list("pk", flat=True))
    assert set(second_batch.orders.values_list("result_order_id", flat=True)) == first_orders
