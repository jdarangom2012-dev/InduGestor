# ruff: noqa: F811  (el fixture «clock» se importa y se recibe como parámetro)
"""Concurrencia real de paros y OEE (Sprint 10): dos solicitudes simultáneas."""

from typing import Any

import pytest

from apps.downtime.models import DowntimeEvent
from apps.oee.models import OeeSnapshot

from .conftest import client_for
from .downtime_support import act, at, downtime_env, later, utc
from .execution_support import Clock, clock  # noqa: F401
from .test_execution_concurrency import together

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def env(org: dict[str, Any], clock: Clock) -> dict[str, Any]:
    return downtime_env(org)


def test_two_overlapping_manual_stops_at_once(env: dict[str, Any], clock: Clock) -> None:
    later(env, clock, utc(16))
    users = env["users"]
    body = {"line": str(env["line_a"].pk), "started_at": at(utc(14)), "ended_at": at(utc(14, 30))}
    other = {**body, "started_at": at(utc(14, 10))}
    results = together(
        lambda: act(client_for(users["op"]), "downtime-events/", body),
        lambda: act(client_for(users["sup"]), "downtime-events/", other),
    )
    codes = sorted(r.status_code for r in results)
    assert codes == [201, 409], [r.json() for r in results]
    assert DowntimeEvent.objects.filter(line=env["line_a"], source="manual").count() == 1


def test_two_classifications_at_once(env: dict[str, Any], clock: Clock) -> None:
    later(env, clock, utc(16))
    created = act(
        env["op"],
        "downtime-events/",
        {"line": str(env["line_a"].pk), "started_at": at(utc(14)), "ended_at": at(utc(14, 5))},
    )
    eid = created.json()["id"]
    users, dr = env["users"], env["dr"]
    results = together(
        lambda: act(
            client_for(users["op"]),
            f"downtime-events/{eid}/classify/",
            {"reason": str(dr["bearing"].pk)},
        ),
        lambda: act(
            client_for(users["sup"]),
            f"downtime-events/{eid}/classify/",
            {"reason": str(dr["material"].pk)},
        ),
    )
    assert sorted(r.status_code for r in results) == [200, 409]


def test_two_recalculations_at_once_keep_one_current(env: dict[str, Any], clock: Clock) -> None:
    later(env, clock, utc(23))
    users = env["users"]
    body = {
        "scope": f"line:{env['line_a'].pk}",
        "granularity": "day",
        "from": at(utc(5)),
        "to": at(utc(5, day=2)),
        "reason": "Cierre del día de producción",
    }
    results = together(
        lambda: act(client_for(users["ana"]), "oee/recalculate/", body),
        lambda: act(client_for(users["corp"]), "oee/recalculate/", body),
    )
    assert [r.status_code for r in results] == [201, 201], [r.json() for r in results]
    assert OeeSnapshot.objects.count() == 2
    assert OeeSnapshot.objects.filter(superseded_by__isnull=True).count() == 1
