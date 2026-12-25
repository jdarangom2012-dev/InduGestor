"""Reinicio: la configuración y el último valor se recuperan desde la base local."""

from __future__ import annotations

from indugestor_hmi.clock import ManualClock
from indugestor_hmi.domain import Quality
from indugestor_hmi.runtime import Runtime
from indugestor_hmi.services import Ctx, bulk_create_tags, create_device
from indugestor_hmi.store import Store, new_id


def ctx_for(runtime: Runtime, clock: ManualClock) -> Ctx:
    return Ctx(runtime.store, runtime, clock.now(), "prueba", "local", new_id())


async def start(settings, clock) -> Runtime:
    runtime = Runtime(settings, Store(settings.db_path), clock)
    await runtime.start()
    await clock.settle()
    return runtime


async def test_reinicio_recupera_configuracion_valores_y_secuencia(settings):
    clock = ManualClock()
    first = await start(settings, clock)
    ctx = ctx_for(first, clock)
    device = create_device(ctx, {"code": "SIM", "name": "Sim", "endpoint_profile": {}})
    bulk_create_tags(
        ctx,
        {
            "device_id": device["id"],
            "code_prefix": "T-",
            "count": 100,
            "address_template": "ramp(min=0, max=100, period=50)",
            "poll_interval_ms": 1000,
        },
    )
    await clock.advance(5)
    await first.flush()
    before = {v.tag_code: v.value for v in first.cache.values.values()}
    last_sequence = first.cache.sequence
    assert len(before) == 100 and all(
        v.quality == Quality.GOOD for v in first.cache.values.values()
    )
    await first.stop()
    first.store.close()

    # El servicio vuelve: la configuración viene de la base y el último valor queda como viejo.
    clock2 = ManualClock(start=clock.now())
    second = Runtime(settings, Store(settings.db_path), clock2)
    second.engine.running = False
    second.node = second.store.ensure_node(settings.version, clock2.now())
    second.cache.sequence = second.store.max_sequence()
    second.reload()
    second.cache.restore(second.store.last_samples())
    assert second.node["start_count"] == 2
    assert len(second.engine.intervals) == 100
    restored = second.cache.values
    assert {v.tag_code: v.value for v in restored.values()} == before
    assert all(
        v.quality == Quality.STALE and v.reason == "restored_after_restart"
        for v in restored.values()
    )
    assert second.cache.sequence == last_sequence
    second.engine.start()
    second.started = True
    await clock2.settle()
    await clock2.advance(2)
    assert all(v.quality == Quality.GOOD for v in second.cache.values.values())
    assert min(v.sequence for v in second.cache.values.values()) > last_sequence
    await second.stop()
    second.store.close()


async def test_el_ciclo_no_consulta_la_base_en_cada_lectura(settings, monkeypatch):
    clock = ManualClock()
    runtime = await start(settings, clock)
    ctx = ctx_for(runtime, clock)
    device = create_device(ctx, {"code": "SIM", "name": "Sim", "endpoint_profile": {}})
    bulk_create_tags(
        ctx,
        {
            "device_id": device["id"],
            "code_prefix": "T-",
            "count": 10,
            "address_template": "ramp(min=0, max=100, period=50)",
        },
    )
    calls = []
    original = runtime.store.query
    monkeypatch.setattr(
        runtime.store, "query", lambda *a, **k: calls.append(a) or original(*a, **k)
    )
    await clock.advance(10)
    assert calls == []
    assert runtime.metrics.reads_total >= 100
    await runtime.stop()
    runtime.store.close()


async def test_retencion_de_siete_dias(settings):
    clock = ManualClock()
    runtime = await start(settings, clock)
    ctx = ctx_for(runtime, clock)
    device = create_device(ctx, {"code": "SIM", "name": "Sim", "endpoint_profile": {}})
    bulk_create_tags(
        ctx,
        {
            "device_id": device["id"],
            "code_prefix": "T-",
            "count": 2,
            "address_template": "ramp(min=0, max=100, period=50)",
        },
    )
    await clock.advance(3)
    await runtime.flush()
    stored = runtime.store.scalar("SELECT count(*) FROM tag_sample")
    assert stored > 0
    clock._elapsed += 7 * 86400 + 10
    assert await runtime.purge() == stored
    await runtime.stop()
    runtime.store.close()
