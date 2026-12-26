"""Prueba sostenida: 5.000 tags entre Modbus TCP y OPC UA a 1 s y 2.000 reglas de alarma.

Presupuesto aprobado (decisión 10): p95 del ciclo < 200 ms, memoria < 300 MB y CPU < 50 % de un
núcleo. Los servidores simulados corren en otro proceso para no sumar su consumo al del nodo.
Duración: ``HMI_LOAD_SECONDS`` (60 s por defecto; 600 s en la corrida local larga).
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psutil

from indugestor_hmi.api import value_out
from indugestor_hmi.clock import SystemClock
from indugestor_hmi.metrics import percentile
from indugestor_hmi.runtime import Runtime
from indugestor_hmi.services import Ctx, bulk_create_tags, create_device
from indugestor_hmi.simservers import HR_DYNAMIC, OPCUA_NAMESPACE
from indugestor_hmi.store import Store, iso, new_id

DEVICES_PER_PROTOCOL = 5
TAGS_PER_DEVICE = 500
SECONDS = int(os.environ.get("HMI_LOAD_SECONDS", "60"))
RULES = 2000
WARMUP_S = 8


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_port(port: int, process: subprocess.Popen, log, timeout: float = 60) -> None:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if process.poll() is not None:
            log.seek(0)
            raise RuntimeError(f"El servidor simulado terminó: {log.read()[-2000:]!r}")
        with socket.socket() as sock:
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.2)
    raise TimeoutError(port)


def start_servers(modbus_port: int, opcua_port: int, load: int) -> list[tuple]:
    """Un proceso por servidor, para que la carga de uno no frene al otro."""
    base = [sys.executable, "-m", "indugestor_hmi", "sim-servers"]
    commands = [
        [*base, "--only", "modbus", "--modbus-port", str(modbus_port)],
        [*base, "--only", "opcua", "--opcua-port", str(opcua_port), "--load-tags", str(load)],
    ]
    # La CI instala solo las dependencias y pytest agrega src al path: el subproceso lo necesita.
    src = str(Path(__file__).resolve().parents[1] / "src")
    path = os.pathsep.join(filter(None, [src, os.environ.get("PYTHONPATH")]))
    env = {**os.environ, "PYTHONPATH": path}
    servers = []
    for cmd in commands:
        # stderr a un archivo temporal: una tubería llena bloquearía al servidor.
        log = tempfile.TemporaryFile("w+")  # noqa: SIM115 - se cierra al terminar la prueba
        servers.append((subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=log, env=env), log))
    return servers


async def test_carga_sostenida_modbus_y_opcua(settings):
    modbus_port, opcua_port = free_port(), free_port()
    load = DEVICES_PER_PROTOCOL * TAGS_PER_DEVICE
    servers = start_servers(modbus_port, opcua_port, load)
    try:
        wait_port(modbus_port, *servers[0])
        wait_port(opcua_port, *servers[1])
        await asyncio.sleep(1)
        clock = SystemClock()
        runtime = Runtime(settings, Store(settings.db_path), clock)
        ctx = Ctx(runtime.store, runtime, clock.now(), "carga", "local", new_id())
        for d in range(DEVICES_PER_PROTOCOL):
            plc = create_device(
                ctx,
                {
                    "code": f"PLC-{d}",
                    "name": f"PLC {d}",
                    "driver": "modbus_tcp",
                    "endpoint_profile": {"host": "127.0.0.1", "port": modbus_port},
                },
            )
            bulk_create_tags(
                ctx,
                {
                    "device_id": plc["id"],
                    "code_prefix": f"M{d}-",
                    "count": TAGS_PER_DEVICE,
                    "start": HR_DYNAMIC + d * TAGS_PER_DEVICE,
                    "address_template": "hr:{n}",
                    "data_type": "int",
                    "poll_interval_ms": 1000,
                },
            )
            opc = create_device(
                ctx,
                {
                    "code": f"OPC-{d}",
                    "name": f"OPC {d}",
                    "driver": "opcua",
                    "endpoint_profile": {
                        "endpoint": f"opc.tcp://127.0.0.1:{opcua_port}/indugestor/sim"
                    },
                },
            )
            bulk_create_tags(
                ctx,
                {
                    "device_id": opc["id"],
                    "code_prefix": f"U{d}-",
                    "count": TAGS_PER_DEVICE,
                    "start": d * TAGS_PER_DEVICE,
                    "address_template": f"nsu={OPCUA_NAMESPACE};s=Carga.{{n}}",
                    "data_type": "float",
                    "poll_interval_ms": 1000,
                },
            )
        # Sprint 13: 2.000 reglas de alarma evaluadas con cada lectura (mitad altas sobre Modbus,
        # mitad bajas sobre OPC UA), escritas directo para no recargar el motor 2.000 veces.
        stamp = iso(clock.now())
        with runtime.store.tx() as db:
            tag_rows = db.execute("SELECT id, code FROM tag ORDER BY code").fetchall()
            modbus_tags = [r for r in tag_rows if r["code"].startswith("M")][: RULES // 2]
            opc_tags = [r for r in tag_rows if r["code"].startswith("U")][: RULES // 2]
            rows = [
                (new_id(), f"AH-{r['code']}", r["id"], "high", "500", "10", 0, "high", "Alta")
                for r in modbus_tags
            ] + [
                (new_id(), f"AL-{r['code']}", r["id"], "low", "50", "1", 2, "medium", "Baja")
                for r in opc_tags
            ]
            db.executemany(
                "INSERT INTO alarm_rule (id, code, tag_id, kind, threshold, hysteresis, delay_s, "
                "severity, message, created_at, updated_at) "
                f"VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '{stamp}', '{stamp}')",
                rows,
            )
        process = psutil.Process()
        await runtime.start()
        assert len(runtime.alarms.states) == RULES
        await asyncio.sleep(WARMUP_S)
        for group in runtime.engine.groups.values():
            group.metrics.durations.clear()
            group.metrics.overruns = 0
        cpu_start, wall_start = process.cpu_times(), time.monotonic()
        peak_rss = 0
        screen_tags = list(runtime.cache.tags)[:100]
        live_ms: list[float] = []
        for _ in range(SECONDS):
            await asyncio.sleep(1)
            peak_rss = max(peak_rss, process.memory_info().rss)
            # Lo que el canal en vivo arma cada segundo para una pantalla de 100 widgets.
            started = time.perf_counter()
            ctx.now = clock.now()
            json.dumps(
                {
                    "values": [value_out(ctx, t) for t in screen_tags],
                    "alarms": runtime.alarms.snapshot(),
                },
                default=str,
            )
            live_ms.append((time.perf_counter() - started) * 1000)
        cpu_end, wall = process.cpu_times(), time.monotonic() - wall_start
        cpu = (cpu_end.user + cpu_end.system - cpu_start.user - cpu_start.system) / wall
        durations = [d for g in runtime.engine.groups.values() for d in g.metrics.durations]
        overruns = sum(g.metrics.overruns for g in runtime.engine.groups.values())
        counts = runtime.cache.counts()
        by_driver: dict[str, list[float]] = {}
        for g in runtime.engine.groups.values():
            kind = runtime.engine.devices[g.device_id].config.driver
            by_driver.setdefault(kind, []).extend(g.metrics.durations)
        modbus_requests = sum(
            runtime.engine.devices[d].driver.stats.requests
            for d in runtime.engine.devices
            if runtime.engine.devices[d].config.driver == "modbus_tcp"
        )
        alarm_summary = runtime.alarms.summary()
        alarm_events = runtime.store.scalar("SELECT count(*) FROM alarm_event")
        await runtime.stop()
        report = {
            "seconds": SECONDS,
            "tags": 2 * load,
            "cycles": len(durations),
            "p95_ms": round(percentile(durations, 0.95), 1),
            "p95_by_driver_ms": {k: round(percentile(v, 0.95), 1) for k, v in by_driver.items()},
            "p50_by_driver_ms": {k: round(percentile(v, 0.5), 1) for k, v in by_driver.items()},
            "overruns": overruns,
            "cpu_fraction_of_core": round(cpu, 3),
            "peak_rss_mb": round(peak_rss / 2**20, 1),
            "qualities": counts,
            "modbus_requests": modbus_requests,
            "alarm_rules": RULES,
            "alarms": alarm_summary,
            "alarm_events": alarm_events,
            "live_100_widgets_p95_ms": round(percentile(live_ms, 0.95), 1),
        }
        print("CARGA", json.dumps(report))
        assert counts["good"] == 2 * load, counts
        assert report["p95_ms"] < 200
        assert overruns == 0
        assert report["peak_rss_mb"] < 300
        assert cpu < 0.5
        assert alarm_summary["not_evaluable"] == 0
        assert report["live_100_widgets_p95_ms"] < 100
    finally:
        for server, log in servers:
            server.terminate()
            server.wait(15)
            log.close()
