"""Apoyo para las pruebas de tableros, reportes y operación (Sprint 16). Datos ficticios."""

from __future__ import annotations

from typing import Any

from apps.dashboards.management.commands.seed_reporting_roles import (
    MANAGER,
    seed_reporting_roles,
)

from .conftest import client_for, make_user
from .downtime_support import act, at, downtime_env, later, run_act, started, utc
from .orders_support import unit

API = "/api/v1"
# 2027-03-01 en Bogotá: el día de los casos conocidos del Sprint 10.
DAY = {"period": "custom", "date_from": "2027-03-01", "date_to": "2027-03-01"}


def reporting_env(org: dict[str, Any]) -> dict[str, Any]:
    env = downtime_env(org)
    seed_reporting_roles()
    a, p1, p2 = org["a"], org["plant_a1"], org["plant_a2"]
    extra = {
        "ger": make_user("r.ger", MANAGER, access=((a, None),)),
        "ger1": make_user("r.ger1", MANAGER, access=((a, p1),)),
        "ger2": make_user("r.ger2", MANAGER, access=((a, p2),)),
        "gerb": make_user("r.gerb", MANAGER, access=((org["b"], None),)),
        "padm": make_user("r.padm", "Administrador de planta", access=((a, p1),)),
        "op_only": make_user("r.op", "Operario", access=((a, p1),)),
    }
    env["users"].update(extra)
    env.update({name: client_for(user) for name, user in extra.items()})
    return env


def declare(env: dict[str, Any], run: dict[str, Any], **body: Any) -> None:
    response = run_act(env, run, "declare", body=body)
    assert response.status_code == 201, response.json()


def known_day(env: dict[str, Any], clock: Any) -> dict[str, Any]:
    """El día conocido del Sprint 10: turno T1 (11–19 UTC) con descanso de 30 min, cambio
    planificado de 30 min, pausa no planificada de 1 h y 500 kg declarados (450 buenos) a
    100 kg/h. OEE esperado: disponibilidad 6/7, rendimiento 500/600 y calidad 0,9."""
    brk = act(
        env["adm"],
        f"production-calendars/{env['plant_a1'].pk}/breaks/",
        {"shift": str(env["shift_a"].pk), "name": "Almuerzo", "start_time": "10:00", "minutes": 30},
    )
    assert brk.status_code == 201, brk.json()
    rate = act(
        env["adm"],
        "ideal-rates/",
        {
            "line": str(env["line_a"].pk),
            "product": str(env["product"].pk),
            "rate_per_hour": "100",
            "uom": str(unit("kg").pk),
            "effective_from": at(utc(10)),
        },
    )
    assert rate.status_code == 201, rate.json()
    clock.set(utc(12))
    run = started(env)
    clock.set(utc(13))
    paused = run_act(env, run, "pause", body={"reason": str(env["reasons"]["pause"].pk)})
    assert paused.status_code == 200
    clock.set(utc(14))
    assert run_act(env, run, "resume").status_code == 200
    later(env, clock, utc(17))
    planned = act(
        env["op"],
        "downtime-events/",
        {
            "line": str(env["line_a"].pk),
            "started_at": at(utc(16)),
            "ended_at": at(utc(16, 30)),
            "reason": str(env["dr"]["changeover"].pk),
        },
    )
    assert planned.status_code == 201, planned.json()
    declare(env, run, good_qty="450", rejected_qty="50")
    later(env, clock, utc(23))
    return run


def kpis_of(body: dict[str, Any], block: str = "kpis") -> dict[str, Any]:
    found = next(b for b in body["blocks"] if b["code"] == block)
    return {k["code"]: k for k in found["kpis"]}
