"""Datos de demostración ficticios: un escenario, un dispositivo simulado y 100 tags."""

from __future__ import annotations

from datetime import datetime

from .clock import SystemClock
from .config import Settings
from .runtime import Runtime
from .services import Ctx, bulk_create_tags, create_device, create_scenario
from .store import Store, iso, new_id

DEMO_SCENARIO = "DEMO"
DEMO_DEVICE = "SIM-01"
# Cinco familias de 20 tags. Las direcciones son patrones del simulador, no direcciones de PLC.
FAMILIES = [
    ("TEMP-", "Temperatura ", "sine(offset=70, amplitude=8, period=120, phase={n})", "float", "°C"),
    ("NIVEL-", "Nivel ", "ramp(min=0, max=100, period=300)", "float", "%"),
    ("MOTOR-", "Motor en marcha ", "pulse(low=0, high=1, period=60, width=45)", "bool", None),
    ("PESO-", "Peso ", "random(min=480, max=520, step=5)", "float", "kg"),
    ("PRES-", "Presión ", "sine(offset=4, amplitude=0.5, period=45, phase={n})", "float", "bar"),
]


def seed_demo(store: Store, settings: Settings, now: datetime) -> str:
    if store.one("SELECT 1 FROM device WHERE lower(code) = lower(?)", (DEMO_DEVICE,)):
        return "Los datos de demostración ya existen; no se cambió nada."
    store.ensure_node(settings.version, now)
    ctx = Ctx(
        store=store,
        runtime=Runtime(settings, store, SystemClock()),
        now=now,
        actor="seed-demo",
        source="local",
        correlation_id=new_id(),
    )
    if not store.one(
        "SELECT 1 FROM simulator_scenario WHERE lower(code) = lower(?)", (DEMO_SCENARIO,)
    ):
        create_scenario(
            ctx,
            {
                "code": DEMO_SCENARIO,
                "name": "Demostración: falla del equipo 20 s cada 5 min",
                "seed": 42,
                "epoch": iso(now.replace(minute=0, second=0, microsecond=0)),
                "faults": [{"target": "device", "start": 240, "duration": 20, "every": 300}],
            },
        )
    device = create_device(
        ctx,
        {
            "code": DEMO_DEVICE,
            "name": "Mezcladora simulada",
            "driver": "simulator",
            "endpoint_profile": {"scenario": DEMO_SCENARIO, "latency_ms": 20},
            "enabled": True,
        },
    )
    total = 0
    for prefix, name, address, data_type, unit in FAMILIES:
        created = bulk_create_tags(
            ctx,
            {
                "device_id": device["id"],
                "code_prefix": prefix,
                "name_prefix": name,
                "count": 20,
                "start": 1,
                "address_template": address,
                "data_type": data_type,
                "unit": unit,
                "poll_interval_ms": 1000,
                "deadband": 0,
                **({"min_value": 0, "max_value": 100} if prefix == "NIVEL-" else {}),
            },
        )
        total += len(created)
    return (
        f"Demostración creada: escenario {DEMO_SCENARIO}, dispositivo {DEMO_DEVICE} y {total} tags."
    )
