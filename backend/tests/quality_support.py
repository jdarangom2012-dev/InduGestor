"""Apoyo común para las pruebas de calidad (Sprint 09). Datos ficticios."""

from typing import Any

from apps.inventory.management.commands.seed_inventory_roles import seed_inventory_roles
from apps.quality.management.commands.seed_quality_roles import seed_quality_roles

from .conftest import client_for, make_user
from .execution_support import act, build, get, released_order, started
from .orders_support import END, START, iso, order_body, post, unit

__all__ = ["act", "approved_plan", "get", "order_for", "quality_env", "released_order", "started"]

NUMERIC = {
    "code": "HUM",
    "name": "Humedad",
    "method": "Estufa 105 °C",
    "data_type": "numeric",
    "min_value": "10",
    "max_value": "12",
    "min_inclusive": True,
    "max_inclusive": False,
    "required": True,
    "critical": True,
}
ASPECT = {
    "code": "ASP",
    "name": "Aspecto",
    "data_type": "option",
    "options": [{"value": "Normal", "conforming": True}, {"value": "Grumoso", "conforming": False}],
    "required": True,
}
NOTE = {"code": "OBS", "name": "Observación", "data_type": "text", "required": False}


def quality_env(org: dict[str, Any]) -> dict[str, Any]:
    env = build(org)
    seed_inventory_roles()
    seed_quality_roles()
    a, p1, p2 = org["a"], org["plant_a1"], org["plant_a2"]
    extra = {
        "cal": make_user("q.cal", "Calidad", access=((a, p1),)),
        # Los planes son de la empresa: se diseñan con alcance corporativo (como las recetas).
        "dis": make_user("q.dis", "Calidad", access=((a, None),)),
        "jefe": make_user("q.jefe", "Jefe de calidad", access=((a, None),)),
        "cal2": make_user("q.cal2", "Calidad", access=((a, p2),)),
    }
    env["users"].update(extra)
    env.update({name: client_for(user) for name, user in extra.items()})
    return env


def approved_plan(
    env: dict[str, Any],
    stage: str = "in_process",
    parameters: list[dict[str, Any]] | None = None,
    *,
    product: Any = None,
    code: str = "PC-1",
    **version: Any,
) -> dict[str, Any]:
    """Plan con su versión 1 aprobada (diseña Calidad corporativa, aprueba el Jefe de calidad)."""
    created = env["dis"].post(
        "/api/v1/quality-plans/",
        {
            "company": str(env["a"].pk),
            "product": str((product or env["product"]).pk),
            "stage": stage,
            "code": code,
            "name": f"Plan {code}",
        },
        format="json",
    )
    assert created.status_code == 201, created.json()
    plan = created.json()
    vid = plan["versions"][0]["id"]
    saved = env["dis"].patch(
        f"/api/v1/quality-plan-versions/{vid}/",
        {"parameters": parameters if parameters is not None else [NUMERIC], **version},
        format="json",
    )
    assert saved.status_code == 200, saved.json()
    assert act(env["dis"], f"quality-plan-versions/{vid}/submit/").status_code == 200
    approved = act(env["jefe"], f"quality-plan-versions/{vid}/approve/")
    assert approved.status_code == 200, approved.json()
    return {"plan": plan, "version": approved.json()}


def order_for(env: dict[str, Any], rec: dict[str, Any], quantity: str = "1000") -> dict[str, Any]:
    """Orden liberada en la línea A para otra receta aprobada."""
    body = order_body(
        env,
        rec["product"],
        recipe_version=str(rec["version"].pk),
        line=str(env["line_a"].pk),
        planned_start=iso(START),
        planned_end=iso(END),
        planned_quantity=quantity,
    )
    created = post(env["planner"], "production-orders/", body)
    assert created.status_code == 201, created.json()
    oid = created.json()["id"]
    assert post(env["planner"], f"production-orders/{oid}/validate/").status_code == 200
    released = post(env["planner"], f"production-orders/{oid}/release/")
    assert released.status_code == 200, released.json()
    return released.json()


def kg() -> str:
    return str(unit("kg").pk)
