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


DEMO_SCREEN = "PLANTA-01"


def _demo_layout(ids: dict[str, str]) -> dict:
    def widget(wid, type_, x, y, w, h, props=None, bindings=None, **extra):
        return {
            "id": wid,
            "type": type_,
            "x": x,
            "y": y,
            "w": w,
            "h": h,
            "z": 0,
            "props": props or {},
            "bindings": bindings or {},
            **extra,
        }

    temps = [ids["TEMP-001"], ids["TEMP-002"], ids["TEMP-003"]]
    return {
        "schema": 1,
        "columns": 24,
        "rows": 16,
        "widgets": [
            widget("titulo", "text", 0, 0, 16, 1, {"text": "Línea de mezcla 1", "size": "lg"}),
            widget(
                "estado-linea",
                "indicator",
                16,
                0,
                8,
                2,
                {"label": "Mezclador", "on_text": "En marcha", "off_text": "Detenido"},
                {"tag": ids["MOTOR-001"]},
            ),
            widget(
                "tanque",
                "tank",
                0,
                2,
                4,
                6,
                {"label": "Tanque de premezcla", "min": 0, "max": 100},
                {"level": ids["NIVEL-001"]},
            ),
            widget(
                "mezclador", "image", 4, 2, 4, 4, {"pictogram": "mezclador", "label": "Mezclador"}
            ),
            widget(
                "motor",
                "motor",
                8,
                2,
                4,
                3,
                {"label": "Motor del mezclador"},
                {"running": ids["MOTOR-001"]},
            ),
            widget(
                "bomba",
                "pump",
                8,
                5,
                4,
                3,
                {"label": "Bomba de descarga"},
                {"running": ids["MOTOR-002"]},
            ),
            widget(
                "valvula",
                "valve",
                4,
                6,
                4,
                3,
                {"label": "Válvula de descarga"},
                {"open": ids["MOTOR-002"]},
                visibility={"tag": ids["MOTOR-001"], "equals": True},
            ),
            widget(
                "temperatura",
                "value",
                12,
                2,
                4,
                2,
                {"label": "Temperatura", "decimals": 1},
                {"tag": ids["TEMP-001"]},
            ),
            widget(
                "presion",
                "value",
                16,
                2,
                4,
                2,
                {"label": "Presión", "decimals": 2},
                {"tag": ids["PRES-001"]},
            ),
            widget(
                "peso",
                "bar",
                20,
                2,
                4,
                2,
                {"label": "Peso en báscula", "min": 450, "max": 550},
                {"tag": ids["PESO-001"]},
            ),
            widget(
                "tendencia",
                "trend",
                12,
                4,
                12,
                6,
                {"label": "Temperaturas", "window_minutes": 10},
                {"tags": temps},
            ),
            widget("alarmas", "alarm", 0, 10, 24, 5, {"label": "Alarmas de la línea"}),
        ],
    }


def seed_hmi(store: Store, settings: Settings, now: datetime) -> str:
    """Pantalla de demostración publicada y cuatro reglas de alarma sobre los tags demo."""
    from .hmi_services import create_rule, create_screen, publish, save_draft

    if store.one("SELECT 1 FROM hmi_screen WHERE lower(code) = lower(?)", (DEMO_SCREEN,)):
        return "La pantalla de demostración ya existe; no se cambió nada."
    codes = ["NIVEL-001", "MOTOR-001", "MOTOR-002", "TEMP-001", "TEMP-002", "TEMP-003"]
    codes += ["PRES-001", "PESO-001"]
    rows = store.query(
        f"SELECT id, code FROM tag WHERE code IN ({','.join('?' * len(codes))})", codes
    )
    ids = {row["code"]: row["id"] for row in rows}
    if len(ids) != len(codes):
        return "Faltan los tags de demostración: ejecuta primero seed-demo."
    ctx = Ctx(
        store=store,
        runtime=Runtime(settings, store, SystemClock()),
        now=now,
        actor="seed-demo",
        source="local",
        correlation_id=new_id(),
    )
    screen = create_screen(ctx, {"code": DEMO_SCREEN, "name": "Línea de mezcla 1 (demostración)"})
    saved = save_draft(ctx, screen["id"], _demo_layout(ids), screen["row_version"])
    publish(ctx, screen["id"], saved["row_version"])
    rules = [
        (
            "LAH-NIVEL-001",
            "NIVEL-001",
            "high",
            "90",
            "5",
            0,
            "critical",
            "Nivel muy alto en el tanque",
        ),
        ("LAL-NIVEL-001", "NIVEL-001", "low", "10", "5", 0, "medium", "Nivel bajo en el tanque"),
        ("TAH-TEMP-001", "TEMP-001", "high", "76", "1", 5, "high", "Temperatura alta en la mezcla"),
        ("MS-MOTOR-001", "MOTOR-001", "digital", "false", "0", 10, "low", "Mezclador detenido"),
    ]
    for code, tag, kind, threshold, hysteresis, delay, severity, message in rules:
        create_rule(
            ctx,
            {
                "code": code,
                "tag_id": ids[tag],
                "kind": kind,
                "threshold": threshold,
                "hysteresis": hysteresis,
                "delay_s": delay,
                "severity": severity,
                "message": message,
            },
        )
    return f"Pantalla {DEMO_SCREEN} publicada y {len(rules)} reglas de alarma creadas."


# Sprint 14: tags escribibles en el PLC Modbus simulado, sus políticas y una pantalla con
# consigna y botones. Solo apunta al servidor simulado de 127.0.0.1.
COMMAND_SCREEN = "DEMO-COMANDOS"
DRIVER_CSV_COMMANDS = """code;name;address;data_type;unit;access;poll_interval_ms
PLC-CONSIGNA;Consigna de nivel;hr:20:float32;float;%;read_write;500
PLC-ARRANQUE;Arranque de la bomba;co:1;bool;;read_write;500
PLC-VELOC;Velocidad del agitador;hr:30:int16;int;rpm;read_write;500
PLC-BLOQUEO;Consigna con enclavamiento;hr:900:int16;int;;read_write;500
"""


def seed_commands(store: Store, settings: Settings, now: datetime) -> str:
    """Políticas de escritura de demostración (riesgo bajo, medio y alto) y su pantalla."""
    from .commands import create_policy, publish_policy
    from .hmi_services import create_screen, publish, save_draft
    from .services import import_tags

    plc = store.one("SELECT id FROM device WHERE lower(code) = 'plc-sim'")
    if plc is None:
        return "Falta el PLC simulado: ejecuta seed-demo --drivers."
    if store.one("SELECT 1 FROM tag WHERE code = 'PLC-CONSIGNA'"):
        return "Las políticas de demostración ya existen; no se cambió nada."
    ctx = Ctx(
        store=store,
        runtime=Runtime(settings, store, SystemClock()),
        now=now,
        actor="seed-demo",
        source="local",
        correlation_id=new_id(),
        role="engineering",
    )
    _check(
        import_tags(
            ctx,
            {
                "device_id": plc["id"],
                "format": "csv",
                "content": DRIVER_CSV_COMMANDS,
                "dry_run": False,
            },
        )
    )
    rows = store.query("SELECT id, code FROM tag WHERE code LIKE 'PLC-%'")
    ids = {row["code"]: row["id"] for row in rows}
    everyone = ["operator", "supervisor", "engineering"]
    policies = [
        {
            "tag_id": ids["PLC-CONSIGNA"],
            "allowed_roles": everyone,
            "min_value": 0,
            "max_value": 100,
            "risk": "low",
            "cooldown_s": 2,
            "verify_timeout_s": 5,
            "tolerance": 0.01,
            "note": "Demostración: consigna dentro de 0 a 100 %.",
        },
        {
            "tag_id": ids["PLC-ARRANQUE"],
            "allowed_roles": everyone,
            "allowed_values": [True, False],
            "risk": "medium",
            "verify_timeout_s": 5,
        },
        {
            "tag_id": ids["PLC-VELOC"],
            "allowed_roles": ["supervisor", "engineering"],
            "allowed_values": [0, 600, 1200],
            "risk": "high",
            "verify_timeout_s": 5,
        },
        {
            "tag_id": ids["PLC-BLOQUEO"],
            "allowed_roles": everyone,
            "min_value": 0,
            "max_value": 100,
            "risk": "low",
            "verify_timeout_s": 3,
            "note": "Demostración: el PLC simulado rechaza la escritura (enclavamiento).",
        },
    ]
    for data in policies:
        publish_policy(ctx, create_policy(ctx, data)["id"])
    w = _widget
    layout = {
        "schema": 1,
        "columns": 24,
        "rows": 8,
        "widgets": [
            w("titulo", "text", 0, 0, 24, 1, {"text": "Comandos de demostración", "size": "lg"}),
            w(
                "consigna",
                "setpoint",
                0,
                1,
                6,
                2,
                {"label": "Consigna de nivel"},
                {"tag": ids["PLC-CONSIGNA"]},
            ),
            w(
                "arrancar",
                "button",
                6,
                1,
                4,
                2,
                {"label": "Bomba", "text": "Arrancar", "action": "on"},
                {"tag": ids["PLC-ARRANQUE"]},
            ),
            w(
                "parar",
                "button",
                10,
                1,
                4,
                2,
                {"label": "Bomba", "text": "Parar", "action": "off"},
                {"tag": ids["PLC-ARRANQUE"]},
            ),
            w(
                "bomba",
                "indicator",
                14,
                1,
                4,
                2,
                {"label": "Bomba", "on_text": "En marcha", "off_text": "Detenida"},
                {"tag": ids["PLC-ARRANQUE"]},
            ),
            w(
                "veloc",
                "button",
                18,
                1,
                6,
                2,
                {"label": "Agitador", "text": "1.200 rpm", "action": "value", "value": 1200},
                {"tag": ids["PLC-VELOC"]},
            ),
            w(
                "veloc-valor",
                "value",
                18,
                3,
                6,
                2,
                {"label": "Velocidad", "decimals": 0},
                {"tag": ids["PLC-VELOC"]},
            ),
            w(
                "bloqueo",
                "setpoint",
                0,
                3,
                6,
                2,
                {"label": "Consigna con enclavamiento"},
                {"tag": ids["PLC-BLOQUEO"]},
            ),
        ],
    }
    screen = create_screen(ctx, {"code": COMMAND_SCREEN, "name": "Comandos de demostración"})
    saved = save_draft(ctx, screen["id"], layout, screen["row_version"])
    publish(ctx, screen["id"], saved["row_version"])
    return "Comandos de demostración: 4 tags escribibles con política y la pantalla DEMO-COMANDOS."


def _widget(wid, type_, x, y, w, h, props=None, bindings=None):
    return {
        "id": wid,
        "type": type_,
        "x": x,
        "y": y,
        "w": w,
        "h": h,
        "z": 0,
        "props": props or {},
        "bindings": bindings or {},
    }
