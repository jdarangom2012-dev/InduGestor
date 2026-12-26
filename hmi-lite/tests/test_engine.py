"""Planificador determinista, calidad del dato, reconexión con espera creciente y cancelación."""

from __future__ import annotations

import asyncio
from decimal import Decimal

from indugestor_hmi.clock import ManualClock
from indugestor_hmi.domain import (
    DataType,
    DeviceConfig,
    DeviceState,
    Quality,
    TagConfig,
)
from indugestor_hmi.engine import Engine, ValueCache
from indugestor_hmi.metrics import Metrics
from indugestor_hmi.store import iso


def device(code="SIM", profile=None, enabled=True) -> DeviceConfig:
    return DeviceConfig(code, code, code, "simulator", profile or {"scenario": "s"}, enabled)


def tag(code, address, interval=1000, dev="SIM", **extra) -> TagConfig:
    return TagConfig(
        id=code,
        device_id=dev,
        code=code,
        name=code,
        address=address,
        data_type=extra.pop("data_type", DataType.FLOAT),
        poll_interval_ms=interval,
        **extra,
    )


def build(clock, devices, tags, faults=None, seed=0):
    cache = ValueCache(clock)
    engine = Engine(clock, cache, Metrics())
    scenario = {"code": "s", "seed": seed, "epoch": iso(clock.now()), "faults": faults or []}
    engine.configure(devices, tags, {"s": scenario})
    return engine, cache


async def run_for(engine, clock, seconds):
    engine.start()
    await clock.settle()
    await clock.advance(seconds)


async def test_grupos_por_dispositivo_e_intervalo_y_secuencia_determinista():
    async def sequence():
        clock = ManualClock()
        engine, cache = build(
            clock,
            [device()],
            [
                tag("RAMP", "ramp(min=0, max=100, period=10)", 1000),
                tag("FAST", "random(min=0, max=1, step=0.1)", 100),
                tag("SLOW", "const(value=7)", 5000),
            ],
            seed=3,
        )
        assert sorted(engine.groups) == [("SIM", 100), ("SIM", 1000), ("SIM", 5000)]
        await run_for(engine, clock, 10)
        samples, _ = cache.drain()
        await engine.stop()
        return [(s[1], s[2], s[5]) for s in samples], engine

    first, engine = await sequence()
    second, _ = await sequence()
    assert first == second
    groups = {key[1]: group.metrics for key, group in engine.groups.items()}
    assert groups[1000].cycles == 11
    assert groups[100].cycles >= 100
    assert groups[5000].cycles == 3
    assert {k: m.overruns for k, m in groups.items()} == {100: 0, 1000: 0, 5000: 0}


async def test_no_se_encima_y_cuenta_retrasos():
    clock = ManualClock()
    engine, _ = build(
        clock, [device(profile={"scenario": "s", "latency_ms": 2500})], [tag("A", "const(value=1)")]
    )
    await run_for(engine, clock, 10)
    group = engine.groups[("SIM", 1000)]
    assert group.metrics.cycles >= 3
    assert group.metrics.overruns >= 5
    # Nunca hubo dos lecturas del mismo grupo a la vez.
    assert group.metrics.cycles + group.metrics.overruns <= 11
    await engine.stop()


async def test_cancelacion_limpia_con_lectura_en_curso():
    clock = ManualClock()
    engine, _ = build(
        clock, [device(profile={"scenario": "s", "latency_ms": 4000})], [tag("A", "const(value=1)")]
    )
    await run_for(engine, clock, 1)
    group = engine.groups[("SIM", 1000)]
    assert group.task is not None and not group.task.done()
    await engine.stop()
    assert group.task.cancelled() or group.task.done()
    assert engine.devices["SIM"].driver.connected is False
    assert engine.devices["SIM"].state == DeviceState.STOPPED
    assert not engine.running


async def test_calidad_buena_incierta_por_rango_y_mala_por_tag():
    clock = ManualClock()
    engine, cache = build(
        clock,
        [device()],
        [
            tag("OK", "const(value=5)", min_value=Decimal(0), max_value=Decimal(10)),
            tag("FUERA", "const(value=50)", min_value=Decimal(0), max_value=Decimal(10)),
            tag("FALLA", "fault(every=100, duration=50, value=1)"),
            tag("ESC", "const(value=2)", scale=Decimal("1.5"), offset=Decimal("0.25")),
            tag("BOOL", "pulse(low=0, high=1, period=10, width=5)", data_type=DataType.BOOL),
        ],
    )
    await run_for(engine, clock, 1)
    values = cache.values
    assert values["OK"].quality == Quality.GOOD and values["OK"].value == 5
    assert values["FUERA"].quality == Quality.UNCERTAIN
    assert values["FUERA"].reason == "out_of_range"
    assert values["FALLA"].quality == Quality.BAD
    assert values["FALLA"].reason == "simulated_fault"
    assert values["ESC"].value == 3.25
    assert values["BOOL"].value is True
    await clock.advance(50)
    assert values["FALLA"].quality == Quality.GOOD
    _, events = cache.drain()
    changes = [e for e in events if e[1] == "tag.quality_changed"]
    assert any('"tag_code": "FALLA"' in e[2] and '"to": "good"' in e[2] for e in changes)
    # Los eventos no llevan valores industriales.
    assert all('"value"' not in e[2] for e in changes)
    await engine.stop()


async def test_falla_del_equipo_espera_creciente_reconexion_e_incierto():
    clock = ManualClock()
    engine, cache = build(
        clock,
        [device()],
        [tag("A", "const(value=1)")],
        faults=[{"target": "device", "start": 3, "duration": 20}],
    )
    await run_for(engine, clock, 2.5)
    runtime = engine.devices["SIM"]
    assert runtime.state == DeviceState.CONNECTED
    assert cache.values["A"].quality == Quality.GOOD
    await clock.advance(1)
    assert runtime.state == DeviceState.BACKOFF
    assert cache.values["A"].quality == Quality.BAD
    assert cache.values["A"].reason == "device_unreachable"
    assert cache.values["A"].value == 1  # conserva el último valor con calidad mala
    backoffs = [runtime.backoff]
    qualities = set()
    for _ in range(18):
        await clock.advance(1)
        qualities.add(cache.values["A"].quality)
        if backoffs[-1] != runtime.backoff:
            backoffs.append(runtime.backoff)
    assert backoffs[:4] == [1.0, 2.0, 4.0, 8.0]
    # Entre reintentos no hay lecturas: el tag pasa a viejo hasta el siguiente intento.
    assert Quality.STALE in qualities
    await clock.advance(40)
    assert runtime.state == DeviceState.CONNECTED
    assert runtime.reconnects == 1
    _, events = cache.drain()
    reasons = [e[2] for e in events if e[1] == "device.health_changed"]
    assert len(reasons) == 3  # conectado, en espera, reconectado (sin un evento por reintento)
    assert '"reason": "reconnected"' in reasons[-1]


async def test_primer_valor_tras_reconectar_es_incierto():
    clock = ManualClock()
    engine, cache = build(
        clock,
        [device()],
        [tag("A", "const(value=1)", interval=500)],
        faults=[{"target": "device", "start": 1.2, "duration": 1}],
    )
    await run_for(engine, clock, 1)
    seen = []
    for _ in range(80):
        await clock.advance(0.1)
        seen.append(cache.values["A"].quality)
    assert Quality.BAD in seen
    first_after = seen[seen.index(Quality.BAD) :]
    recovered = [q for q in first_after if q != Quality.BAD and q != Quality.STALE]
    assert recovered[0] == Quality.UNCERTAIN
    assert recovered[-1] == Quality.GOOD
    await engine.stop()


async def test_banda_muerta_reduce_muestras():
    clock = ManualClock()
    engine, cache = build(
        clock,
        [device()],
        [
            tag("SIN_BANDA", "ramp(min=0, max=10, period=100)"),
            tag("CON_BANDA", "ramp(min=0, max=10, period=100)", deadband=Decimal(1)),
        ],
    )
    await run_for(engine, clock, 30)
    samples, _ = cache.drain()
    count = {code: sum(1 for s in samples if s[1] == code) for code in ("SIN_BANDA", "CON_BANDA")}
    assert count["SIN_BANDA"] == 31
    assert 2 <= count["CON_BANDA"] <= 4
    sequences = [s[7] for s in samples]
    assert sequences == sorted(sequences) and len(set(sequences)) == len(sequences)
    await engine.stop()


async def test_reconfigurar_en_marcha_y_deshabilitar():
    clock = ManualClock()
    engine, cache = build(clock, [device()], [tag("A", "const(value=1)")])
    await run_for(engine, clock, 2)
    driver = engine.devices["SIM"].driver
    # Cambiar un tag no reconecta el dispositivo.
    scenario = {"code": "s", "seed": 0, "epoch": iso(clock.now()), "faults": []}
    engine.configure([device()], [tag("A", "const(value=2)"), tag("B", "const(value=3)")], {})
    assert engine.devices["SIM"].driver is not driver  # el escenario cambió: driver nuevo
    engine.configure(
        [device()], [tag("A", "const(value=2)"), tag("B", "const(value=3)")], {"s": scenario}
    )
    same = engine.devices["SIM"].driver
    engine.configure(
        [device()], [tag("A", "const(value=4)"), tag("B", "const(value=3)")], {"s": scenario}
    )
    assert engine.devices["SIM"].driver is same
    await clock.advance(2)
    assert cache.values["A"].value == 4 and cache.values["B"].value == 3
    engine.configure([device(enabled=False)], [tag("A", "const(value=4)")], {"s": scenario})
    assert engine.groups == {}
    assert cache.values["A"].quality == Quality.STALE
    assert "B" not in cache.values
    await engine.stop()


async def test_lectura_que_no_termina_se_cancela_por_tiempo(monkeypatch):
    from indugestor_hmi import engine as engine_module

    monkeypatch.setattr(engine_module, "READ_TIMEOUT_S", 0.05)
    clock = ManualClock()
    engine, cache = build(clock, [device()], [tag("A", "const(value=1)")])

    async def hang(tags):
        await asyncio.sleep(10)

    engine.devices["SIM"].driver.read_batch = hang
    engine.start()
    await clock.settle()
    await asyncio.sleep(0.2)
    assert cache.values["A"].reason == "device_unreachable"
    assert engine.devices["SIM"].last_error == "read_timeout"
    await engine.stop()
