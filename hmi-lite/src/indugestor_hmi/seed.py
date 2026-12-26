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


DRIVER_CSV_MODBUS = """code;name;address;data_type;unit;poll_interval_ms
PLC-TEMP;Temperatura del horno;hr:4:float32;float;°C;1000
PLC-TEMP-CDAB;Temperatura, palabras invertidas;hr:6:float32:CDAB;float;°C;1000
PLC-PI;Constante de prueba;hr:8:float64;float;;5000
PLC-CONT;Contador de piezas;hr:0:int16;int;;1000
PLC-LOTE;Lote en curso;hr:12:string:4;string;;5000
PLC-MARCHA;Motor en marcha;co:0;bool;;1000
PLC-RAMPA;Rampa del simulador;hr:1000;int;;1000
"""


def seed_drivers(
    store: Store, settings: Settings, now: datetime, modbus_port: int = 5020, opcua_port: int = 4840
) -> str:
    """Equipos de demostración que leen de los servidores simulados de ``sim-servers``."""
    from .services import import_tags

    if store.one("SELECT 1 FROM device WHERE lower(code) = 'plc-sim'"):
        return "Los equipos de demostración Modbus y OPC UA ya existen; no se cambió nada."
    ctx = Ctx(
        store=store,
        runtime=Runtime(settings, store, SystemClock()),
        now=now,
        actor="seed-demo",
        source="local",
        correlation_id=new_id(),
    )
    plc = create_device(
        ctx,
        {
            "code": "PLC-SIM",
            "name": "PLC Modbus simulado",
            "driver": "modbus_tcp",
            "endpoint_profile": {"host": "127.0.0.1", "port": modbus_port, "unit_id": 1},
        },
    )
    _check(
        import_tags(
            ctx,
            {
                "device_id": plc["id"],
                "format": "csv",
                "content": DRIVER_CSV_MODBUS,
                "dry_run": False,
            },
        )
    )
    opc = create_device(
        ctx,
        {
            "code": "OPC-SIM",
            "name": "Servidor OPC UA simulado",
            "driver": "opcua",
            "endpoint_profile": {"endpoint": f"opc.tcp://127.0.0.1:{opcua_port}/indugestor/sim"},
        },
    )
    rows = [
        ("OPC-TEMP", "Temperatura", "Temperatura", "float", "°C"),
        ("OPC-MARCHA", "Encendido", "Encendido", "bool", ""),
        ("OPC-CONT", "Contador", "Contador", "int", ""),
        ("OPC-LOTE", "Lote", "Lote", "string", ""),
        ("OPC-PRES", "Presión", "Presion", "float", "bar"),
    ]
    content = "code;name;address;data_type;unit\n" + "".join(
        f'{code};{name};"nsu=urn:indugestor:sim;s=Linea1.{node}";{kind};{unit}\n'
        for code, name, node, kind, unit in rows
    )
    _check(
        import_tags(
            ctx, {"device_id": opc["id"], "format": "csv", "content": content, "dry_run": False}
        )
    )
    return (
        "Equipos de demostración creados: PLC-SIM (Modbus TCP, 7 tags) y OPC-SIM (OPC UA, 5 tags)."
    )


def _check(result: dict) -> None:
    if not result["imported"]:
        raise ValueError(f"No se pudieron crear los tags de demostración: {result['errors']}")
