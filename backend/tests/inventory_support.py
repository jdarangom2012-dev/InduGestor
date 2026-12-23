"""Apoyo común para las pruebas de inventario (Sprint 08). Datos ficticios."""

from decimal import Decimal
from typing import Any

from apps.assets.models import Equipment, EquipmentType
from apps.inventory.management.commands.seed_inventory_roles import seed_inventory_roles
from apps.inventory.models import StorageLocation

from .conftest import client_for, make_user
from .execution_support import act, build, get
from .orders_support import unit

__all__ = ["act", "get", "inventory_env", "location", "receive", "vessel"]


def location(env: dict[str, Any], code: str, kind: str = "warehouse", **extra: Any) -> Any:
    plant = extra.pop("plant", None) or env["plant_a1"]
    values: dict[str, Any] = {"name": f"Ubicación {code}", "kind": kind}
    if kind == "line" and "line" not in extra:
        values["line"] = env["line_a"]
    values.update(extra)
    return StorageLocation.objects.create(company=env["a"], plant=plant, code=code, **values)


def vessel(env: dict[str, Any], code: str, capacity: str = "1000") -> Equipment:
    kind, _ = EquipmentType.objects.get_or_create(
        company=env["a"], code="TOLVA", defaults={"name": "Tolva"}
    )
    return Equipment.objects.create(
        plant=env["plant_a1"],
        area=env["area_a"],
        line=env["line_a"],
        equipment_type=kind,
        code=code,
        name=f"Tolva {code}",
        storage_capacity=Decimal(capacity),
        storage_capacity_uom=unit("kg"),
    )


def inventory_env(org: dict[str, Any]) -> dict[str, Any]:
    env = build(org)
    seed_inventory_roles()
    a, p1 = org["a"], org["plant_a1"]
    extra = {
        "bod": make_user("x.bod", "Administrador de planta", access=((a, p1),)),
        "cal": make_user("x.cal", "Calidad", access=((a, p1),)),
    }
    env["users"].update(extra)
    env.update({name: client_for(user) for name, user in extra.items()})
    env["wh"] = location(env, "BOD-1")
    env["ln"] = location(env, "LIN-1", "line")
    return env


def receive(
    env: dict[str, Any],
    material: Any,
    lot_code: str,
    quantity: str = "1000",
    *,
    to: Any = None,
    client: str = "sup",
    **extra: Any,
) -> Any:
    body = {
        "plant": str(env["plant_a1"].pk),
        "material": str(material.pk),
        "lot_code": lot_code,
        "to_location": str((to or env["wh"]).pk),
        "quantity": quantity,
        "uom": str(unit("kg").pk),
        **extra,
    }
    return act(env[client], "inventory-movements/receive/", body)


def issue(env: dict[str, Any], lot_id: str, quantity: str, *, to: Any = None) -> Any:
    body = {
        "plant": str(env["plant_a1"].pk),
        "lot": lot_id,
        "from_location": str(env["wh"].pk),
        "to_location": str((to or env["ln"]).pk),
        "quantity": quantity,
        "uom": str(unit("kg").pk),
    }
    return act(env["sup"], "inventory-movements/issue/", body)


def balance(location_obj: Any, lot_id: str) -> Decimal:
    from apps.inventory.models import InventoryBalance

    found = InventoryBalance.objects.filter(location=location_obj, lot_id=lot_id).first()
    return found.quantity if found else Decimal(0)


def consume(env: dict[str, Any], run_id: str, client: str = "op", **body: Any) -> Any:
    payload = {"uom": str(unit("kg").pk), **body}
    return act(env[client], f"production-runs/{run_id}/consumptions/", payload)


__all__ += ["balance", "consume", "get", "issue"]
