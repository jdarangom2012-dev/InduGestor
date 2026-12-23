"""Concurrencia real de la ejecución (Sprint 07): dos solicitudes simultáneas."""

import threading
from collections.abc import Callable
from typing import Any

import pytest
from django.db import connection

from apps.execution.models import ProductionDeclaration, ProductionRun

from .conftest import client_for
from .execution_support import (
    Clock,
    act,
    build,
    clock,  # noqa: F401
    released_order,
    started,
)

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def together(*calls: Callable[[], Any]) -> list[Any]:
    """Ejecuta las llamadas a la vez (cada una en su hilo y su conexión)."""
    barrier = threading.Barrier(len(calls))
    results: list[Any] = [None] * len(calls)

    def worker(index: int, call: Callable[[], Any]) -> None:
        try:
            barrier.wait(timeout=10)
            results[index] = call()
        except Exception as error:  # noqa: BLE001 - se examina en la prueba
            results[index] = error
        finally:
            connection.close()

    threads = [threading.Thread(target=worker, args=(i, c)) for i, c in enumerate(calls)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    return results


@pytest.fixture
def env(org: dict[str, Any], clock: Clock) -> dict[str, Any]:  # noqa: F811
    return build(org)


def test_two_starts_on_same_line(env: dict[str, Any]) -> None:
    first, second = released_order(env), released_order(env)
    users = env["users"]
    body = {"line": str(env["line_a"].pk)}
    results = together(
        lambda: act(client_for(users["op"]), f"production-orders/{first['id']}/start-run/", body),
        lambda: act(client_for(users["sup"]), f"production-orders/{second['id']}/start-run/", body),
    )
    codes = sorted(r.status_code for r in results)
    assert codes == [201, 409], [r.json() for r in results]
    conflict = next(r for r in results if r.status_code == 409)
    assert conflict.json()["code"] in ("line_busy", "concurrent_change")
    assert ProductionRun.objects.filter(line=env["line_a"], status="running").count() == 1


def test_same_idempotency_key_twice_at_once(env: dict[str, Any]) -> None:
    run = started(env)
    path = f"production-runs/{run['id']}/declare/"
    user = env["users"]["op"]
    results = together(
        lambda: act(client_for(user), path, {"good_qty": "7"}, "same-key"),
        lambda: act(client_for(user), path, {"good_qty": "7"}, "same-key"),
    )
    codes = sorted(r.status_code for r in results)
    assert codes in ([201, 201], [201, 409]), [r.json() for r in results]
    assert ProductionDeclaration.objects.filter(run_id=run["id"]).count() == 1


def test_two_declarations_keep_totals(env: dict[str, Any]) -> None:
    run = started(env)
    path = f"production-runs/{run['id']}/declare/"
    users = env["users"]
    results = together(
        lambda: act(client_for(users["op"]), path, {"good_qty": "3"}),
        lambda: act(client_for(users["sup"]), path, {"good_qty": "4"}),
    )
    assert [r.status_code for r in results] == [201, 201], [r.json() for r in results]
    fresh = ProductionRun.objects.get(pk=run["id"])
    assert str(fresh.good_quantity.normalize()) == "7"
    assert fresh.next_event_seq == 4


def test_batch_numbers_unique_under_concurrency(env: dict[str, Any]) -> None:
    from apps.organization.models import ProductionLine

    other = ProductionLine.objects.create(
        plant=env["plant_a1"], area=env["area_a"], code="L-2", name="Línea 2"
    )
    first = released_order(env)
    second = released_order(env, line=str(other.pk))
    sup = env["users"]["sup"]
    results = together(
        lambda: act(
            client_for(sup),
            f"production-orders/{first['id']}/start-run/",
            {"line": str(env["line_a"].pk)},
        ),
        lambda: act(
            client_for(sup), f"production-orders/{second['id']}/start-run/", {"line": str(other.pk)}
        ),
    )
    assert [r.status_code for r in results] == [201, 201], [r.json() for r in results]
    assert sorted(r.json()["batch"]["code"] for r in results) == ["LOT-00001", "LOT-00002"]
