"""Ciclo de lectura: grupos de sondeo, caché de últimos valores y calidad del dato."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import random
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from . import drivers
from .clock import Clock
from .domain import (
    BACKOFF_JITTER,
    BACKOFF_MAX_S,
    BACKOFF_MIN_S,
    DEVICE_REASONS,
    READ_TIMEOUT_S,
    REASON_DEVICE_UNREACHABLE,
    REASON_NO_UPDATE,
    REASON_OUT_OF_RANGE,
    REASON_READ_TIMEOUT,
    REASON_RECONNECTED,
    REASON_RESTORED,
    STALE_CYCLES,
    DeviceConfig,
    DeviceError,
    DeviceState,
    Quality,
    ReadResult,
    TagConfig,
    TagValue,
    beyond_deadband,
    out_of_range,
    scale_value,
)
from .metrics import GroupMetrics, Metrics
from .store import iso, json_scalar, new_id

logger = logging.getLogger("indugestor.hmi")
REASON_DISABLED = "disabled"


class ValueCache:
    """Último valor de cada tag en memoria; decide qué muestras y eventos se guardan."""

    def __init__(self, clock: Clock, sequence: int = 0) -> None:
        self.clock = clock
        self.sequence = sequence
        self.tags: dict[str, TagConfig] = {}
        self.device_codes: dict[str, str] = {}
        self.active: set[str] = set()
        self.values: dict[str, TagValue] = {}
        self.samples: list[tuple] = []
        self.events: list[tuple] = []
        self._last_sweep = -math.inf
        # Evaluador de alarmas: recibe cada valor nuevo (Sprint 13).
        self.alarms: Any = None

    def configure(
        self, tags: list[TagConfig], device_codes: dict[str, str], active: set[str]
    ) -> None:
        self.tags = {tag.id: tag for tag in tags}
        self.device_codes = device_codes
        self.active = active
        for tag_id in list(self.values):
            if tag_id not in self.tags:
                del self.values[tag_id]
        now = self.clock.now()
        for tag_id, value in self.values.items():
            value.tag_code = self.tags[tag_id].code
            if tag_id not in active and value.quality != Quality.STALE:
                self._set(self.tags[tag_id], value.value, Quality.STALE, REASON_DISABLED, now)

    def restore(self, rows: list[dict[str, Any]]) -> None:
        """Al reiniciar, el último valor guardado vuelve como viejo hasta la próxima lectura."""
        mono = self.clock.monotonic()
        for row in rows:
            tag = self.tags.get(row["tag_id"])
            if tag is None:
                continue
            value = json.loads(row["value"]) if row["value"] is not None else None
            self.values[tag.id] = TagValue(
                tag_id=tag.id,
                tag_code=tag.code,
                device_id=tag.device_id,
                value=value,
                quality=Quality.STALE,
                reason=REASON_RESTORED,
                source_ts=datetime.fromisoformat(row["source_ts"]),
                received_ts=self.clock.now(),
                sequence=row["sequence"],
                persisted_value=value,
                persisted_quality=Quality(row["quality"]),
                last_update=mono,
            )

    def _event(self, type_: str, payload: dict[str, Any], now: datetime) -> None:
        stamp = iso(now)
        self.events.append((new_id(), type_, json.dumps(payload, ensure_ascii=False), stamp, stamp))

    def device_event(self, payload: dict[str, Any]) -> None:
        self._event("device.health_changed", payload, self.clock.now())

    def _set(
        self, tag: TagConfig, value: Any, quality: Quality, reason: str | None, source: datetime
    ) -> None:
        now = self.clock.now()
        current = self.values.get(tag.id)
        if current is None:
            current = self.values[tag.id] = TagValue(
                tag_id=tag.id,
                tag_code=tag.code,
                device_id=tag.device_id,
                value=None,
                quality=quality,
                reason=reason,
                source_ts=source,
                received_ts=now,
                sequence=0,
            )
            previous_quality = None
        else:
            previous_quality = current.quality
        previous_reason = current.reason
        current.value = value
        current.quality = quality
        current.reason = reason
        current.source_ts = source
        current.received_ts = now
        current.last_update = self.clock.monotonic()
        quality_changed = current.persisted_quality != quality
        if quality_changed or beyond_deadband(current.persisted_value, value, tag):
            self.sequence += 1
            current.sequence = self.sequence
            current.persisted_value = value
            current.persisted_quality = quality
            self.samples.append(
                (
                    tag.id,
                    tag.code,
                    json_scalar(value) if value is not None else None,
                    quality.value,
                    reason,
                    iso(source),
                    iso(now),
                    self.sequence,
                )
            )
        if self.alarms is not None:
            self.alarms.evaluate(tag.id, value, quality.value)
        if (
            previous_quality is not None
            and previous_quality != quality
            and reason not in DEVICE_REASONS
            and reason != REASON_DISABLED
            and previous_reason not in DEVICE_REASONS
        ):
            self._event(
                "tag.quality_changed",
                {
                    "tag_code": tag.code,
                    "device_code": self.device_codes.get(tag.device_id),
                    "from": previous_quality.value,
                    "to": quality.value,
                    "reason": reason,
                    "at": iso(now),
                },
                now,
            )

    def apply(self, tags: list[TagConfig], results: list[ReadResult]) -> int:
        """Aplica una lectura. Devuelve cuántas lecturas fallaron."""
        now = self.clock.now()
        by_id = {result.tag_id: result for result in results}
        errors = 0
        for tag in tags:
            if tag.id not in self.tags:
                continue
            result = by_id.get(tag.id)
            current = self.values.get(tag.id)
            if result is None or result.error is not None:
                errors += 1
                last = current.value if current else None
                reason = result.error if result else "missing_result"
                self._set(tag, last, Quality.BAD, reason, now)
                continue
            try:
                value = scale_value(result.value, tag)
            except (ArithmeticError, ValueError, TypeError):
                errors += 1
                self._set(
                    tag, current.value if current else None, Quality.BAD, "invalid_value", now
                )
                continue
            if current is not None and current.pending_reconnect:
                current.pending_reconnect = False
                self._set(tag, value, Quality.UNCERTAIN, REASON_RECONNECTED, now)
            elif out_of_range(value, tag):
                self._set(tag, value, Quality.UNCERTAIN, REASON_OUT_OF_RANGE, now)
            else:
                self._set(tag, value, Quality.GOOD, None, now)
        return errors

    def fail(self, tags: list[TagConfig], reason: str) -> None:
        now = self.clock.now()
        for tag in tags:
            if tag.id in self.tags:
                current = self.values.get(tag.id)
                self._set(tag, current.value if current else None, Quality.BAD, reason, now)

    def mark_reconnected(self, tags: list[TagConfig]) -> None:
        for tag in tags:
            current = self.values.get(tag.id)
            if current is not None:
                current.pending_reconnect = True

    def sweep_stale(self, intervals: dict[str, float]) -> None:
        """Marca como viejos los tags sin lectura en más de 3 ciclos. Máximo dos veces por s."""
        mono = self.clock.monotonic()
        if mono - self._last_sweep < 0.5:
            return
        self._last_sweep = mono
        now = self.clock.now()
        for tag_id, value in self.values.items():
            interval = intervals.get(tag_id)
            if interval is None or value.quality == Quality.STALE:
                continue
            if mono - value.last_update > STALE_CYCLES * interval:
                self._set(self.tags[tag_id], value.value, Quality.STALE, REASON_NO_UPDATE, now)
                value.last_update = mono

    def drain(self) -> tuple[list[tuple], list[tuple]]:
        samples, events = self.samples, self.events
        self.samples, self.events = [], []
        return samples, events

    def counts(self) -> dict[str, int]:
        result = {quality.value: 0 for quality in Quality}
        result["no_data"] = 0
        for tag_id in self.tags:
            value = self.values.get(tag_id)
            result[value.quality.value if value else "no_data"] += 1
        return result


@dataclass
class DeviceRuntime:
    config: DeviceConfig
    driver: Any
    scenario_key: str
    state: DeviceState = DeviceState.STOPPED
    backoff: float = 0.0
    next_retry: float = 0.0
    failures: int = 0
    reconnects: int = 0
    last_error: str | None = None
    last_ok: datetime | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    # Eventos de diagnóstico recientes del dispositivo (DriverDiagnosticEvent), solo en memoria.
    events: deque = field(default_factory=lambda: deque(maxlen=50))
    read_ms: deque = field(default_factory=lambda: deque(maxlen=200))


@dataclass
class PollGroup:
    device_id: str
    interval_ms: int
    tags: list[TagConfig]
    next_due: float
    metrics: GroupMetrics = field(default_factory=GroupMetrics)
    task: asyncio.Task | None = None
    started: bool = False

    @property
    def key(self) -> tuple[str, int]:
        return (self.device_id, self.interval_ms)


class Engine:
    """Planificador de lecturas. Un grupo nunca se encima consigo mismo: si sigue leyendo cuando
    toca el siguiente ciclo, ese ciclo se salta y se cuenta como retraso."""

    def __init__(self, clock: Clock, cache: ValueCache, metrics: Metrics) -> None:
        self.clock = clock
        self.cache = cache
        self.metrics = metrics
        self.devices: dict[str, DeviceRuntime] = {}
        self.groups: dict[tuple[str, int], PollGroup] = {}
        self.intervals: dict[str, float] = {}
        self.running = False
        self._task: asyncio.Task | None = None
        self._orphans: set[asyncio.Task] = set()
        self.driver_factory: Callable[..., Any] = drivers.build
        self.rng = random.Random()
        self.jitter = BACKOFF_JITTER

    # Configuración ---------------------------------------------------------------------------

    def configure(
        self,
        devices: list[DeviceConfig],
        tags: list[TagConfig],
        scenarios: dict[str, dict[str, Any]],
    ) -> None:
        now = self.clock.monotonic()
        wanted: dict[str, DeviceRuntime] = {}
        for device in devices:
            scenario = scenarios.get(str(device.endpoint_profile.get("scenario", "")).lower())
            scenario_key = json.dumps(scenario, sort_keys=True, default=str)
            current = self.devices.get(device.id)
            if current and current.config == device and current.scenario_key == scenario_key:
                wanted[device.id] = current
                continue
            if current:
                self._spawn(current.driver.disconnect())
            runtime = DeviceRuntime(
                config=device,
                driver=self.driver_factory(
                    device.driver, device.endpoint_profile, scenario, self.clock
                ),
                scenario_key=scenario_key,
                state=DeviceState.STOPPED if device.enabled else DeviceState.DISABLED,
            )
            wanted[device.id] = runtime
        for device_id, runtime in self.devices.items():
            if device_id not in wanted:
                self._spawn(runtime.driver.disconnect())
        self.devices = wanted

        grouped: dict[tuple[str, int], list[TagConfig]] = {}
        for tag in tags:
            device = wanted.get(tag.device_id)
            if device is None or not device.config.enabled or not tag.enabled:
                continue
            grouped.setdefault((tag.device_id, tag.poll_interval_ms), []).append(tag)
        groups: dict[tuple[str, int], PollGroup] = {}
        for key, members in grouped.items():
            old = self.groups.get(key)
            if old:
                old.tags = members
                groups[key] = old
            else:
                groups[key] = PollGroup(key[0], key[1], members, next_due=now)
        for key, group in self.groups.items():
            if key not in groups and group.task and not group.task.done():
                group.task.cancel()
        self.groups = groups
        self.intervals = {
            tag.id: group.interval_ms / 1000 for group in groups.values() for tag in group.tags
        }
        active = set(self.intervals)
        codes = {device.id: device.code for device in devices}
        self.cache.configure(tags, codes, active)

    def _spawn(self, coro) -> None:
        task = asyncio.ensure_future(coro)
        self._orphans.add(task)
        task.add_done_callback(self._orphans.discard)

    # Ciclo -----------------------------------------------------------------------------------

    def tick(self) -> None:
        now = self.clock.monotonic()
        for group in self.groups.values():
            if now + 1e-9 < group.next_due:
                continue
            if group.task is not None and not group.task.done():
                group.metrics.overruns += 1
            else:
                group.task = asyncio.ensure_future(self._poll(group))
            interval = group.interval_ms / 1000
            if not group.started:
                # El primer ciclo marca el ritmo; un arranque tardío no cuenta como retraso.
                group.started = True
                group.next_due = now
            group.next_due += interval
            if group.next_due <= now + 1e-9:
                missed = math.floor((now - group.next_due) / interval) + 1
                group.metrics.overruns += missed
                group.next_due += missed * interval
        self.cache.sweep_stale(self.intervals)

    async def run(self) -> None:
        self.running = True
        try:
            while self.running:
                self.tick()
                now = self.clock.monotonic()
                due = min((g.next_due for g in self.groups.values()), default=now + 0.25)
                await self.clock.sleep(min(0.25, max(0.005, due - now)))
        except asyncio.CancelledError:
            pass

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.ensure_future(self.run())

    async def stop(self) -> None:
        """Cancela el ciclo y las lecturas en curso y desconecta los drivers."""
        self.running = False
        tasks = [g.task for g in self.groups.values() if g.task and not g.task.done()]
        if self._task:
            tasks.append(self._task)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._task = None
        for device in self.devices.values():
            try:
                await device.driver.disconnect()
            except Exception:  # pragma: no cover - el apagado no debe fallar
                logger.exception("No se pudo desconectar %s", device.config.code)
            if device.state != DeviceState.DISABLED:
                device.state = DeviceState.STOPPED
        if self._orphans:
            await asyncio.gather(*self._orphans, return_exceptions=True)

    async def _poll(self, group: PollGroup) -> None:
        device = self.devices.get(group.device_id)
        if device is None or not device.config.enabled:
            return
        if device.state != DeviceState.CONNECTED and not await self._connect(device):
            return
        tags = list(group.tags)
        started = self.clock.monotonic()
        try:
            results = await asyncio.wait_for(device.driver.read_batch(tags), READ_TIMEOUT_S)
        except DeviceError as exc:
            group.metrics.errors += 1
            await self._fail(device, str(exc))
            return
        except TimeoutError:
            group.metrics.errors += 1
            self.cache.fail(tags, REASON_READ_TIMEOUT)
            await self._fail(device, REASON_READ_TIMEOUT)
            return
        errors = self.cache.apply(tags, results)
        elapsed = (self.clock.monotonic() - started) * 1000
        group.metrics.record(elapsed)
        device.read_ms.append(elapsed)
        self.metrics.reads_total += len(tags)
        self.metrics.read_errors_total += errors
        device.last_ok = self.clock.now()

    async def _connect(self, device: DeviceRuntime) -> bool:
        async with device.lock:
            if device.state == DeviceState.CONNECTED:
                return True
            if device.state == DeviceState.BACKOFF and self.clock.monotonic() < device.next_retry:
                return False
            previous = device.state
            device.state = DeviceState.CONNECTING
            try:
                await asyncio.wait_for(device.driver.connect(), READ_TIMEOUT_S)
            except (DeviceError, TimeoutError) as exc:
                device.state = previous
                await self._fail(device, str(exc) or "connect_timeout")
                return False
            recovered = device.failures > 0
            device.state = DeviceState.CONNECTED
            device.backoff = 0.0
            device.last_error = None
            if recovered:
                device.reconnects += 1
                device.failures = 0
                self.cache.mark_reconnected(self._device_tags(device))
            self._diag(device, "reconnected" if recovered else "connected")
            if previous != DeviceState.CONNECTED:
                self.cache.device_event(
                    {
                        "device_code": device.config.code,
                        "from": previous.value,
                        "to": DeviceState.CONNECTED.value,
                        "reason": "reconnected" if recovered else "connected",
                    }
                )
            return True

    def _device_tags(self, device: DeviceRuntime) -> list[TagConfig]:
        return [
            tag
            for group in self.groups.values()
            if group.device_id == device.config.id
            for tag in group.tags
        ]

    async def _fail(self, device: DeviceRuntime, error: str) -> None:
        previous = device.state
        device.failures += 1
        device.backoff = (
            BACKOFF_MIN_S if device.backoff == 0 else min(BACKOFF_MAX_S, device.backoff * 2)
        )
        spread = 1 + self.rng.uniform(-self.jitter, self.jitter) if self.jitter else 1
        device.next_retry = self.clock.monotonic() + device.backoff * spread
        device.last_error = error
        self._diag(device, "failed", error, round(device.backoff * spread, 3))
        device.state = DeviceState.BACKOFF
        try:
            await device.driver.disconnect()
        except Exception:  # pragma: no cover
            logger.exception("No se pudo desconectar %s", device.config.code)
        self.cache.fail(self._device_tags(device), REASON_DEVICE_UNREACHABLE)
        if previous != DeviceState.BACKOFF:
            self.cache.device_event(
                {
                    "device_code": device.config.code,
                    "from": previous.value,
                    "to": DeviceState.BACKOFF.value,
                    "reason": error,
                }
            )

    def _diag(
        self,
        device: DeviceRuntime,
        kind: str,
        reason: str | None = None,
        retry_s: float | None = None,
    ) -> None:
        device.events.appendleft(
            {"at": iso(self.clock.now()), "kind": kind, "reason": reason, "retry_in_s": retry_s}
        )

    def device_diagnostics(self, device_id: str) -> dict[str, Any] | None:
        device = self.devices.get(device_id)
        if device is None:
            return None
        durations = sorted(device.read_ms)

        def pct(p: float) -> float | None:
            if not durations:
                return None
            return round(durations[min(len(durations) - 1, int(p * len(durations)))], 2)

        try:
            health = dict(device.driver.health())
        except Exception:  # noqa: BLE001  # pragma: no cover - el diagnóstico no debe fallar
            health = {}
        groups = [
            {"interval_ms": g.interval_ms, "tags": len(g.tags), **g.metrics.summary()}
            for g in self.groups.values()
            if g.device_id == device_id
        ]
        return {
            "state": device.state.value,
            "failures": device.failures,
            "reconnects": device.reconnects,
            "backoff_s": device.backoff,
            "last_error": device.last_error,
            "last_ok": iso(device.last_ok) if device.last_ok else None,
            "latency_ms": {"p50": pct(0.5), "p95": pct(0.95), "samples": len(durations)},
            "driver": health,
            "groups": groups,
            "events": list(device.events),
        }

    async def test_device(self, device: DeviceConfig, scenario: dict | None) -> dict[str, Any]:
        """Prueba de conexión con un driver aparte: no toca el ciclo en marcha."""
        driver = self.driver_factory(device.driver, device.endpoint_profile, scenario, self.clock)
        try:
            return await asyncio.wait_for(driver.test(), READ_TIMEOUT_S)
        except TimeoutError:
            return {"ok": False, "detail": "connect_timeout", "latency_ms": None}
        finally:
            await driver.disconnect()

    def snapshot(self) -> dict[str, Any]:
        devices = []
        for device in self.devices.values():
            devices.append(
                {
                    "id": device.config.id,
                    "code": device.config.code,
                    "driver": device.config.driver,
                    "state": device.state.value,
                    "failures": device.failures,
                    "reconnects": device.reconnects,
                    "backoff_s": device.backoff,
                    "last_error": device.last_error,
                    "last_ok": iso(device.last_ok) if device.last_ok else None,
                }
            )
        codes = {device.config.id: device.config.code for device in self.devices.values()}
        groups = [
            {
                "device_id": group.device_id,
                "device_code": codes.get(group.device_id, ""),
                "interval_ms": group.interval_ms,
                "tags": len(group.tags),
                **group.metrics.summary(),
            }
            for group in self.groups.values()
        ]
        return {"devices": devices, "groups": groups}
