"""Volumen de recursos (Sprint 04 §15): 100 tipos, 2.000 equipos, 500 dispositivos, 10.000 señales
y 20 versiones. Mide consultas SQL, tiempo y memoria; falla si aparece un N+1.

Solo corre con ``ASSETS_VOLUME=1``:
    ASSETS_VOLUME=1 python -m pytest -q -s tests/test_assets_volume.py
"""

import os
import tracemalloc
from typing import Any

import pytest

from apps.assets import configuration
from apps.assets.models import (
    DeviceDefinition,
    Equipment,
    EquipmentCapabilityValue,
    EquipmentDeviceAssociation,
    EquipmentType,
    LogicalSignal,
    PlantConfiguration,
    PlantConfigurationVersion,
)
from apps.organization.models import Area, ProductionLine

from .assets_support import BASE, ENGINEER, capability, node, patch, seed_roles
from .catalog_support import unit
from .conftest import client_for, make_user
from .test_catalog_volume import RESULTS, measure

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.skipif(not os.environ.get("ASSETS_VOLUME"), reason="Define ASSETS_VOLUME=1."),
]


def populate(org: dict[str, Any]) -> list[Equipment]:
    a, plant = org["a"], org["plant_a1"]
    PlantConfiguration.objects.create(plant=plant)
    areas = Area.objects.bulk_create(
        Area(plant=plant, code=f"A{i:02d}", name=f"Área {i}") for i in range(10)
    )
    lines = ProductionLine.objects.bulk_create(
        ProductionLine(plant=plant, area=areas[i % 10], code=f"LV{i:02d}", name=f"Línea {i}")
        for i in range(40)
    )
    types = EquipmentType.objects.bulk_create(
        EquipmentType(company=a, code=f"T{i:03d}", name=f"Tipo {i}") for i in range(100)
    )
    definitions = {t.pk: capability(t, "VOL", "volume", required=True) for t in types}
    roots: list[Equipment] = []
    items: list[Equipment] = []
    for i in range(2_000):
        line = lines[i % 40]
        items.append(
            Equipment(
                plant=plant,
                company=a,
                area=line.area,
                line=line,
                equipment_type=types[i % 100],
                code=f"E{i:04d}",
                name=f"Equipo {i}",
                lifecycle_status="active",
                parent=roots[(i - 200) % 200] if i >= 200 else None,
            )
        )
        if i < 200:
            roots.append(items[-1])
    Equipment.objects.bulk_create(items[:200])
    Equipment.objects.bulk_create(items[200:])
    litre = unit("L")
    EquipmentCapabilityValue.objects.bulk_create(
        EquipmentCapabilityValue(
            equipment=e,
            definition=definitions[e.equipment_type_id],
            equipment_type_id=e.equipment_type_id,
            value_number=10,
            uom=litre,
        )
        for e in items
    )
    edge = node(plant)
    devices = DeviceDefinition.objects.bulk_create(
        DeviceDefinition(
            plant=plant,
            edge_node=edge,
            code=f"D{i:03d}",
            name=f"Dispositivo {i}",
            planned_driver="simulator",
            lifecycle_status="active",
        )
        for i in range(500)
    )
    EquipmentDeviceAssociation.objects.bulk_create(
        EquipmentDeviceAssociation(
            plant=plant, equipment=e, device=devices[i % 500], role="primary"
        )
        for i, e in enumerate(items)
    )
    LogicalSignal.objects.bulk_create(
        LogicalSignal(
            plant=plant,
            equipment=e,
            device_definition=devices[i % 500],
            code=f"S{k}",
            name=f"Señal {k}",
            purpose="measurement",
            data_type="decimal",
            uom=litre,
        )
        for i, e in enumerate(items)
        for k in range(5)
    )
    return items


def test_volume(org: dict[str, Any]) -> None:
    RESULTS.clear()
    seed_roles()
    items = populate(org)
    plant = org["plant_a1"]
    client = client_for(make_user("vol.eng", ENGINEER, access=((org["a"], plant),)))
    conf = f"{BASE}/plants/{plant.pk}/configuration"
    for label, path, total in (
        ("Equipos", "equipment", 2_000),
        ("Tipos de equipo", "equipment-types", 100),
        ("Dispositivos", "device-definitions", 500),
        ("Señales", "logical-signals", 10_000),
        ("Asociaciones", "equipment-device-associations", 2_000),
    ):
        response = measure(
            f"Lista de {label.lower()} (página de 100 de {total})",
            lambda path=path: client.get(f"{BASE}/{path}/", {"page_size": 100}),
            max_queries=12,
        )
        assert response.json()["count"] == total and len(response.json()["results"]) == 100
    response = measure(
        "Equipos filtrados (buscar + criticidad + orden)",
        lambda: client.get(
            f"{BASE}/equipment/", {"search": "E01", "criticality": "medium", "ordering": "-name"}
        ),
        max_queries=12,
    )
    assert response.json()["count"] == 100
    response = measure(
        "Árbol de 2.000 equipos",
        lambda: client.get(f"{BASE}/equipment/tree/", {"plant": str(plant.pk)}),
        max_queries=12,
    )
    assert response.json()["count"] == 2_000
    response = measure(
        "Validación de la planta",
        lambda: client.post(f"{conf}/validate/", {}, format="json"),
        max_queries=25,
    )
    assert response.json()["valid"], response.json()["errors"][:3]
    first = measure(
        "Publicación (versión 1)",
        lambda: client.post(
            f"{conf}/publish/", {"change_summary": "Volumen inicial"}, format="json"
        ),
        max_queries=40,
    )
    assert first.status_code == 201, first.content[:500]
    print(f"Snapshot: {len(first.content) / 1024 / 1024:.1f} MiB")
    last = first
    for number in range(2, 21):
        patch(client, f"equipment/{items[number].pk}/", {"name": f"Cambio {number}"})
        last = client.post(
            f"{conf}/publish/", {"change_summary": f"Versión número {number}"}, format="json"
        )
        assert last.status_code == 201
    assert PlantConfigurationVersion.objects.filter(plant=plant).count() == 20
    response = measure(
        "Lista de 20 versiones", lambda: client.get(f"{conf}/versions/"), max_queries=12
    )
    assert response.json()["count"] == 20
    tracemalloc.start()
    response = measure(
        "Comparación de la versión 20 con la 1",
        lambda: client.get(
            f"{BASE}/configuration-versions/{last.json()['id']}/compare/",
            {"other": first.json()["id"]},
        ),
        max_queries=12,
    )
    peak = tracemalloc.get_traced_memory()[1] / 1024 / 1024
    tracemalloc.stop()
    print(f"Memoria máxima de la comparación: {peak:.0f} MiB")
    assert response.json()["totals"] == {"added": 0, "removed": 0, "changed": 19}
    assert peak < 300
    measure(
        "Diagnóstico de la planta",
        lambda: client.get(f"{BASE}/plants/{plant.pk}/diagnostics/"),
        max_queries=25,
    )
    data = measure("Carga de la planta", lambda: configuration.load_plant(plant), max_queries=8)
    assert len(data.signals) == 10_000
    print("\n".join(RESULTS))
