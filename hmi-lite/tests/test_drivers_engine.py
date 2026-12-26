"""Motor de lectura con drivers reales contra servidores simulados: aislamiento y reconexión."""

from __future__ import annotations

import asyncio

from indugestor_hmi.clock import SystemClock
from indugestor_hmi.domain import DataType, DeviceConfig, DeviceState, Quality, TagConfig
from indugestor_hmi.engine import Engine, ValueCache
from indugestor_hmi.metrics import Metrics
from indugestor_hmi.simservers import HR_FLOAT32, ModbusSimServer, OpcUaSimServer


def tag(code, device, address, data_type=DataType.FLOAT, interval=200):
    return TagConfig(code, device, code, code, address, data_type, poll_interval_ms=interval)


async def wait_until(predicate, timeout=10.0):
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while loop.time() < end:
        if predicate():
            return True
        await asyncio.sleep(0.05)
    return False


async def test_un_equipo_caido_no_detiene_al_otro_y_luego_reconecta():
    modbus = await ModbusSimServer().start()
    opcua = await OpcUaSimServer(tick_s=0.2).start()
    port = modbus.port
    clock = SystemClock()
    cache = ValueCache(clock)
    engine = Engine(clock, cache, Metrics())
    engine.jitter = 0  # tiempos de reintento exactos en la prueba
    devices = [
        DeviceConfig(
            "PLC",
            "PLC",
            "PLC",
            "modbus_tcp",
            {"host": "127.0.0.1", "port": port, "timeout_ms": 300},
            True,
        ),
        DeviceConfig(
            "OPC", "OPC", "OPC", "opcua", {"endpoint": opcua.endpoint, "timeout_ms": 2000}, True
        ),
    ]
    tags = [
        tag("PLC-TEMP", "PLC", f"hr:{HR_FLOAT32}:float32"),
        tag("PLC-CNT", "PLC", "hr:0:int16", DataType.INT),
        tag("OPC-TEMP", "OPC", f"ns={opcua.ns};s=Linea1.Temperatura"),
        tag("OPC-CNT", "OPC", f"ns={opcua.ns};s=Linea1.Contador", DataType.INT),
    ]
    engine.configure(devices, tags, {})
    engine.start()
    try:

        def good(code):
            value = cache.values.get(code)
            return value is not None and value.quality == Quality.GOOD

        assert await wait_until(lambda: all(good(t.id) for t in tags))
        assert cache.values["PLC-TEMP"].value == 21.5
        assert cache.values["OPC-TEMP"].value == 21.5

        # Se apaga el equipo Modbus: sus tags pasan a malos; el OPC UA sigue leyendo.
        await modbus.stop()
        assert await wait_until(lambda: cache.values["PLC-TEMP"].quality == Quality.BAD)
        assert engine.devices["PLC"].state == DeviceState.BACKOFF
        counter_before = cache.values["OPC-CNT"].value
        assert await wait_until(lambda: cache.values["OPC-CNT"].value != counter_before)
        assert good("OPC-TEMP") and engine.devices["OPC"].state == DeviceState.CONNECTED

        # Vuelve el equipo: reconecta, el primer valor llega incierto y luego bueno.
        modbus = await ModbusSimServer(port=port).start()
        assert await wait_until(lambda: engine.devices["PLC"].state == DeviceState.CONNECTED)
        assert engine.devices["PLC"].reconnects == 1
        assert await wait_until(lambda: good("PLC-TEMP"))
        diag = engine.device_diagnostics("PLC")
        kinds = [event["kind"] for event in diag["events"]]
        assert "failed" in kinds and "reconnected" in kinds
        assert diag["driver"]["requests_total"] > 0
        assert diag["latency_ms"]["p95"] is not None
    finally:
        await engine.stop()
        await modbus.stop()
        await opcua.stop()


async def test_espera_creciente_con_variacion_aleatoria():
    clock = SystemClock()
    engine = Engine(clock, ValueCache(clock), Metrics())
    device = DeviceConfig("PLC", "PLC", "PLC", "modbus_tcp", {"host": "127.0.0.1", "port": 1}, True)
    engine.configure([device], [tag("A", "PLC", "hr:0", DataType.INT)], {})
    runtime = engine.devices["PLC"]
    waits = []
    for _ in range(8):
        before = clock.monotonic()
        await engine._fail(runtime, "connect_failed")
        waits.append((runtime.backoff, runtime.next_retry - before))
    nominal = [w[0] for w in waits]
    assert nominal == [1, 2, 4, 8, 16, 32, 60, 60]
    for base, actual in waits:
        assert 0.8 * base - 0.01 <= actual <= 1.2 * base + 0.01
    # Con variación, dos equipos no reintentan exactamente a la vez.
    assert len({round(actual, 6) for _, actual in waits[-2:]}) == 2
