"""Runtime del nodo: carga la configuración en memoria, corre el ciclo y guarda por lotes."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from datetime import timedelta
from decimal import Decimal
from typing import Any

from .clock import Clock
from .config import Settings
from .domain import AccessMode, DataType, DeviceConfig, TagConfig
from .engine import Engine, ValueCache
from .metrics import Metrics
from .store import Store

logger = logging.getLogger("indugestor.hmi")
RETENTION_EVERY_S = 3600


def _decimal(value: str | None) -> Decimal | None:
    return Decimal(value) if value is not None else None


def device_config(row: dict[str, Any]) -> DeviceConfig:
    return DeviceConfig(
        id=row["id"],
        code=row["code"],
        name=row["name"],
        driver=row["driver"],
        endpoint_profile=dict(row["endpoint_profile"]),
        enabled=bool(row["enabled"]),
    )


def tag_config(row: dict[str, Any]) -> TagConfig:
    return TagConfig(
        id=row["id"],
        device_id=row["device_id"],
        code=row["code"],
        name=row["name"],
        address=row["address"],
        data_type=DataType(row["data_type"]),
        access=AccessMode(row["access"]),
        scale=Decimal(row["scale"]),
        offset=Decimal(row["offset"]),
        unit=row["unit"],
        poll_interval_ms=row["poll_interval_ms"],
        deadband=Decimal(row["deadband"]),
        min_value=_decimal(row["min_value"]),
        max_value=_decimal(row["max_value"]),
        enabled=bool(row["enabled"]),
    )


class Runtime:
    def __init__(self, settings: Settings, store: Store, clock: Clock) -> None:
        self.settings = settings
        self.store = store
        self.clock = clock
        self.metrics = Metrics()
        self.cache = ValueCache(clock)
        self.engine = Engine(clock, self.cache, self.metrics)
        self.node: dict[str, Any] = {}
        self.started = False
        self.config_loaded = False
        self.config_version = 0
        self._tasks: list[asyncio.Task] = []
        self._started_wall = time.monotonic()
        self._flush_lock = asyncio.Lock()

    async def start(self) -> None:
        self.node = self.store.ensure_node(self.settings.version, self.clock.now())
        self.cache.sequence = self.store.max_sequence()
        self.reload()
        self.cache.restore(self.store.last_samples())
        self.engine.start()
        self._tasks = [
            asyncio.ensure_future(self._flush_loop()),
            asyncio.ensure_future(self._retention_loop()),
        ]
        self.started = True
        logger.info("HMI Lite en marcha: %s tags", len(self.cache.tags))

    def reload(self) -> None:
        """Lee la configuración una vez y la deja en memoria; el ciclo no consulta la base."""
        devices, tags, scenarios = self.store.load_config()
        self.engine.configure(
            [device_config(row) for row in devices],
            [tag_config(row) for row in tags],
            {row["code"].lower(): row for row in scenarios},
        )
        self.config_loaded = True
        self.config_version += 1

    async def flush(self) -> None:
        async with self._flush_lock:
            samples, events = self.cache.drain()
            if not samples and not events:
                return
            started = time.perf_counter()
            await asyncio.to_thread(self.store.write_batch, samples, events)
            self.metrics.samples_written_total += len(samples)
            self.metrics.events_written_total += len(events)
            self.metrics.flushes_total += 1
            self.metrics.last_flush_ms = (time.perf_counter() - started) * 1000

    async def _flush_loop(self) -> None:
        while True:
            await self.clock.sleep(self.settings.flush_seconds)
            try:
                await self.flush()
            except Exception:  # pragma: no cover - un error de disco no detiene la lectura
                logger.exception("No se pudieron guardar las muestras")

    async def purge(self) -> int:
        before = self.clock.now() - timedelta(days=self.settings.retention_days)
        return await asyncio.to_thread(self.store.purge_samples, before)

    async def _retention_loop(self) -> None:
        while True:
            try:
                await self.purge()
            except Exception:  # pragma: no cover
                logger.exception("No se pudo aplicar la retención")
            await self.clock.sleep(RETENTION_EVERY_S)

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._tasks = []
        await self.engine.stop()
        await self.flush()
        self.started = False

    @property
    def ready(self) -> bool:
        return self.started and self.config_loaded and self.engine.running

    def diagnostics(self) -> dict[str, Any]:
        snapshot = self.engine.snapshot()
        return {
            "running": self.engine.running,
            "ready": self.ready,
            "uptime_s": time.monotonic() - self._started_wall,
            "config_version": self.config_version,
            "tags_total": len(self.cache.tags),
            "tags_active": len(self.engine.intervals),
            "tags_by_quality": self.cache.counts(),
            "outbox_pending": self.store.scalar(
                "SELECT count(*) FROM outbox WHERE state = 'pending'"
            ),
            "totals": {
                "reads_total": self.metrics.reads_total,
                "read_errors_total": self.metrics.read_errors_total,
                "samples_written_total": self.metrics.samples_written_total,
                "events_written_total": self.metrics.events_written_total,
                "flushes_total": self.metrics.flushes_total,
                "last_flush_ms": self.metrics.last_flush_ms,
            },
            **snapshot,
        }
