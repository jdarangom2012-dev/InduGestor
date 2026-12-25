"""Apoyo común para las pruebas de paros y OEE (Sprint 10). Datos ficticios."""

from datetime import UTC, datetime
from typing import Any

from apps.downtime.management.commands.seed_downtime_roles import seed_downtime_roles
from apps.downtime.models import DowntimeReason

from .conftest import client_for, make_user
from .execution_support import NOW, act, build, get, run_act, started

__all__ = ["NOW", "act", "at", "downtime_env", "get", "later", "run_act", "started", "utc"]


def utc(hour: int, minute: int = 0, day: int = 1) -> datetime:
    """Hora UTC del 2027-03-01 (Bogotá = UTC−5: el turno T1 06–14 local es 11–19 UTC)."""
    return datetime(2027, 3, day, hour, minute, tzinfo=UTC)


def at(value: datetime) -> str:
    return value.isoformat()


def reason_tree(env: dict[str, Any]) -> dict[str, DowntimeReason]:
    """Catálogo de 3 niveles: grupo → causa → subcausa."""
    company, corp = env["a"], env["users"]["corp"]

    def make(code: str, parent: DowntimeReason | None, **extra: Any) -> DowntimeReason:
        values = {"planned": False, "category": "breakdown", **extra}
        reason = DowntimeReason.objects.create(
            company=company, parent=parent, code=code, name=code, created_by=corp, **values
        )
        reason.refresh_from_db()  # el nivel lo calcula PostgreSQL
        return reason

    mec = make("MEC", None)
    motor = make("MEC-MOT", mec)
    bearing = make("MEC-MOT-ROD", motor)
    setup_group = make("SET", None, planned=True, category="setup")
    changeover = make("SET-CAM", setup_group, planned=True, category="setup")
    material = make("MAT", None, category="material")
    return {
        "mec": mec,
        "motor": motor,
        "bearing": bearing,
        "setup": setup_group,
        "changeover": changeover,
        "material": material,
    }


def downtime_env(org: dict[str, Any]) -> dict[str, Any]:
    env = build(org)
    seed_downtime_roles()
    a, p1 = org["a"], org["plant_a1"]
    extra = {
        "adm": make_user("d.adm", "Administrador de planta", access=((a, p1),)),
        "ana": make_user("d.ana", "Analista de producción", access=((a, None),)),
    }
    env["users"].update(extra)
    env.update({name: client_for(user) for name, user in extra.items()})
    env["dr"] = reason_tree(env)
    return env


def later(env: dict[str, Any], clock: Any, moment: datetime) -> None:
    """Mueve el reloj varias horas y abre sesiones nuevas (las anteriores caducan por inactividad)."""
    clock.set(moment)
    for name, user in env["users"].items():
        env[name] = client_for(user)


def ids(response: Any) -> list[str]:
    return [item["id"] for item in response.json()["results"]]
