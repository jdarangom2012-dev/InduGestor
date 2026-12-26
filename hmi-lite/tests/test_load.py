"""Carga: 5.000 tags simulados a 1 s en 10 dispositivos, con el reloj real.

Presupuesto aprobado: el 95 % de los ciclos por debajo de 200 ms y sin retrasos.
"""

from __future__ import annotations

import asyncio
import time

from indugestor_hmi.clock import SystemClock
from indugestor_hmi.metrics import percentile
from indugestor_hmi.runtime import Runtime
from indugestor_hmi.services import Ctx, bulk_create_tags, create_device
from indugestor_hmi.store import Store, new_id

DEVICES = 10
TAGS_PER_DEVICE = 500
SECONDS = 6


async def test_cinco_mil_tags_dentro_del_presupuesto(settings):
    clock = SystemClock()
    runtime = Runtime(settings, Store(settings.db_path), clock)
    ctx = Ctx(runtime.store, runtime, clock.now(), "carga", "local", new_id())
    patterns = [
        "sine(offset=50, amplitude=10, period=30, phase={n})",
        "ramp(min=0, max=100, period=60)",
        "random(min=0, max=10, step=1)",
        "pulse(low=0, high=1, period=10, width=4)",
    ]
    for d in range(DEVICES):
        device = create_device(
            ctx, {"code": f"SIM-{d:02d}", "name": f"Simulado {d}", "endpoint_profile": {}}
        )
        for chunk in range(TAGS_PER_DEVICE // 250):
            bulk_create_tags(
                ctx,
                {
                    "device_id": device["id"],
                    "code_prefix": f"D{d:02d}-",
                    "count": 250,
                    "start": chunk * 250 + 1,
                    "address_template": patterns[(d + chunk) % 4],
                    "poll_interval_ms": 1000,
                },
            )
    await runtime.start()
    assert len(runtime.engine.intervals) == DEVICES * TAGS_PER_DEVICE
    started = time.perf_counter()
    await asyncio.sleep(SECONDS)
    elapsed = time.perf_counter() - started
    await runtime.stop()
    groups = list(runtime.engine.groups.values())
    durations = [d for g in groups for d in g.metrics.durations]
    p95 = percentile(durations, 0.95)
    print(
        f"\nciclos={len(durations)} p95={p95:.2f} ms en {elapsed:.1f} s, "
        f"muestras={runtime.metrics.samples_written_total}, "
        f"guardado={runtime.metrics.last_flush_ms:.1f} ms"
    )
    assert len(groups) == DEVICES
    assert all(g.metrics.cycles >= SECONDS - 1 for g in groups)
    assert sum(g.metrics.overruns for g in groups) == 0
    assert p95 < 200
    assert runtime.metrics.reads_total >= DEVICES * TAGS_PER_DEVICE * (SECONDS - 1)
    assert runtime.metrics.samples_written_total > 0
    runtime.store.close()
