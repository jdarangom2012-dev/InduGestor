"""Apoyo común para las pruebas de recursos industriales (Sprint 04)."""

from typing import Any

from apps.assets.management.commands.seed_assets_roles import ENGINEER, seed_assets_roles
from apps.assets.models import (
    DeviceDefinition,
    EdgeNodeDefinition,
    Equipment,
    EquipmentDeviceAssociation,
    EquipmentType,
    EquipmentTypeCapability,
    LogicalSignal,
    PlantConfiguration,
)
from apps.catalog.management.commands.seed_catalog_roles import seed_catalog_roles
from apps.catalog.models import Dimension

BASE = "/api/v1/assets"
REASON = "Motivo de prueba suficiente"

__all__ = ["BASE", "ENGINEER", "REASON"]


def seed_roles() -> None:
    seed_catalog_roles()
    seed_assets_roles()


def kind(company: Any, code: str = "MEZ", **extra: Any) -> EquipmentType:
    return EquipmentType.objects.create(company=company, code=code, name=f"Tipo {code}", **extra)


def capability(
    equipment_type: Any, code: str = "VOL", dimension: str | None = None, **extra: Any
) -> EquipmentTypeCapability:
    values: dict[str, Any] = {"name": f"Capacidad {code}", "data_type": "decimal"}
    values.update(extra)
    return EquipmentTypeCapability.objects.create(
        equipment_type=equipment_type,
        code=code,
        unit_dimension=Dimension.objects.get(code=dimension) if dimension else None,
        **values,
    )


def equipment(area: Any, equipment_type: Any, code: str = "EQ-1", **extra: Any) -> Equipment:
    PlantConfiguration.objects.get_or_create(plant=area.plant)
    values: dict[str, Any] = {"name": f"Equipo {code}"}
    values.update(extra)
    return Equipment.objects.create(
        plant=area.plant, area=area, equipment_type=equipment_type, code=code, **values
    )


def node(plant: Any, code: str = "EDGE-1", **extra: Any) -> EdgeNodeDefinition:
    return EdgeNodeDefinition.objects.create(
        plant=plant, code=code, name=f"Nodo {code}", **{"lifecycle_status": "installed", **extra}
    )


def device(plant: Any, code: str = "DEV-1", **extra: Any) -> DeviceDefinition:
    return DeviceDefinition.objects.create(
        plant=plant, code=code, name=f"Dispositivo {code}", **extra
    )


def associate(item: Any, dev: Any, role: str = "primary", **extra: Any) -> Any:
    return EquipmentDeviceAssociation.objects.create(
        plant=item.plant, equipment=item, device=dev, role=role, **extra
    )


def signal(item: Any, code: str = "SIG-1", **extra: Any) -> LogicalSignal:
    values: dict[str, Any] = {
        "name": f"Señal {code}",
        "purpose": "other",
        "data_type": "boolean",
    }
    values.update(extra)
    return LogicalSignal.objects.create(plant=item.plant, equipment=item, code=code, **values)


def post(client: Any, path: str, body: Any = None) -> Any:
    return client.post(f"{BASE}/{path}", body if body is not None else {}, format="json")


def patch(client: Any, path: str, body: Any) -> Any:
    return client.patch(f"{BASE}/{path}", body, format="json")


def put(client: Any, path: str, body: Any) -> Any:
    return client.put(f"{BASE}/{path}", body, format="json")


def get(client: Any, path: str, **params: Any) -> Any:
    return client.get(f"{BASE}/{path}", params)


def code_of(response: Any) -> str:
    return str(response.json()["code"])


def fields_of(response: Any) -> dict[str, Any]:
    return dict(response.json().get("fields") or {})
