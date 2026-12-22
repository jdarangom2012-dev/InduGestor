"""Apoyo común para las pruebas de ejecución (Sprint 07)."""

import uuid
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.assets.models import Equipment, EquipmentType
from apps.execution.management.commands.seed_execution_roles import seed_execution_roles
from apps.execution.models import ExecutionReason, LineExecutionConfig
from apps.organization.models import Shift

from .conftest import client_for, make_user
from .orders_support import (
    END,
    PLANNER,
    START,
    approved_recipe,
    iso,
    order_body,
    post,
    seed_all,
    sequence,
    unit,
)

API = "/api/v1"
# 08:00 en Bogotá (UTC-5), dentro del turno T1 (06:00-14:00) del org de pruebas.
NOW = datetime(2027, 3, 1, 13, 0, tzinfo=UTC)


class Clock:
    def __init__(self, moment: datetime) -> None:
        self.moment = moment

    def __call__(self) -> datetime:
        return self.moment

    def set(self, moment: datetime) -> None:
        self.moment = moment

    def advance(self, **delta: float) -> None:
        self.moment = self.moment + timedelta(**delta)


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    fake = Clock(NOW)
    monkeypatch.setattr(timezone, "now", fake)
    return fake


def key() -> str:
    return str(uuid.uuid4())


def act(
    client: APIClient, path: str, body: dict[str, Any] | None = None, idem: str | None = None
) -> Any:
    return client.post(
        f"{API}/{path}", body or {}, format="json", HTTP_IDEMPOTENCY_KEY=idem or key()
    )


def get(client: APIClient, path: str, **params: Any) -> Any:
    return client.get(f"{API}/{path}", params)


def reasons(company: Any) -> dict[str, ExecutionReason]:
    found = {}
    for category, requires in (
        ("pause", False),
        ("reject", False),
        ("rework", False),
        ("abort", True),
        ("correction", False),
    ):
        found[category] = ExecutionReason.objects.create(
            company=company,
            category=category,
            code=f"{category.upper()}-1",
            name=category,
            requires_comment=requires,
        )
    found["pause_comment"] = ExecutionReason.objects.create(
        company=company,
        category="pause",
        code="PAUSE-C",
        name="Con comentario",
        requires_comment=True,
    )
    return found


def extra_shifts(plant: Any) -> dict[str, Shift]:
    """T2 14:00-22:00 y T3 22:00-06:00 (cruza medianoche), además de T1 del org."""
    start = date(2027, 1, 1)
    return {
        "t2": Shift.objects.create(
            plant=plant,
            code="T2",
            name="Tarde",
            start_time=time(14),
            end_time=time(22),
            effective_from=start,
        ),
        "t3": Shift.objects.create(
            plant=plant,
            code="T3",
            name="Noche",
            start_time=time(22),
            end_time=time(6),
            effective_from=start,
        ),
    }


def cycles_line(env: dict[str, Any], capacity: str = "400", uom: str = "kg") -> Equipment:
    kind = EquipmentType.objects.create(company=env["a"], code="MEZ", name="Mezcladora")
    equipment = Equipment.objects.create(
        plant=env["plant_a1"],
        area=env["area_a"],
        line=env["line_a"],
        equipment_type=kind,
        code="MZ-1",
        name="Mezcladora 1",
        cycle_capacity=Decimal(capacity),
        cycle_capacity_uom=unit(uom),
    )
    LineExecutionConfig.objects.update_or_create(
        line=env["line_a"],
        defaults={
            "company": env["a"],
            "plant": env["plant_a1"],
            "mode": "cycles",
            "cycle_equipment": equipment,
        },
    )
    return equipment


def build(org: dict[str, Any]) -> dict[str, Any]:
    seed_all()
    seed_execution_roles()
    a, p1 = org["a"], org["plant_a1"]
    people = {
        "planner": make_user("x.plan", PLANNER, access=((a, p1),)),
        "op": make_user("x.op", "Operario", access=((a, p1),)),
        "op2": make_user("x.op2", "Operario", access=((a, p1),)),
        "sup": make_user("x.sup", "Supervisor", access=((a, p1),)),
        "aud": make_user("x.aud", "Auditor", access=((a, None),)),
        "corp": make_user("x.corp", "Administrador corporativo", access=((a, None),)),
        "other": make_user("x.other", "Operario", access=((a, org["plant_a2"]),)),
        "b": make_user("x.b", "Administrador corporativo", access=((org["b"], None),)),
    }
    clients = {name: client_for(user) for name, user in people.items()}
    rec = approved_recipe(a)
    sequence(a, p1)
    return {**org, **rec, "users": people, **clients, "reasons": reasons(a)}


def released_order(env: dict[str, Any], quantity: str = "1000", **extra: Any) -> dict[str, Any]:
    body = order_body(
        env,
        env["product"],
        recipe_version=str(env["version"].pk),
        line=str(env["line_a"].pk),
        planned_start=iso(START),
        planned_end=iso(END),
        planned_quantity=quantity,
    )
    body.update(extra)
    created = post(env["planner"], "production-orders/", body)
    assert created.status_code == 201, created.json()
    oid = created.json()["id"]
    planned = post(env["planner"], f"production-orders/{oid}/validate/")
    assert planned.status_code == 200, planned.json()
    released = post(env["planner"], f"production-orders/{oid}/release/")
    assert released.status_code == 200, released.json()
    return released.json()


def start(env: dict[str, Any], order: dict[str, Any], client: str = "op", **body: Any) -> Any:
    payload = {"line": str(env["line_a"].pk), **body}
    return act(env[client], f"production-orders/{order['id']}/start-run/", payload)


def started(
    env: dict[str, Any], order: dict[str, Any] | None = None, client: str = "op", **body: Any
) -> dict[str, Any]:
    order = order or released_order(env)
    response = start(env, order, client, **body)
    assert response.status_code == 201, response.json()
    return response.json()


def run_act(
    env: dict[str, Any],
    run: dict[str, Any],
    name: str,
    client: str = "op",
    body: dict[str, Any] | None = None,
    idem: str | None = None,
) -> Any:
    return act(env[client], f"production-runs/{run['id']}/{name}/", body, idem)


__all__ = ["END", "START"]
