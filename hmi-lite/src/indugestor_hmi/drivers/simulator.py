"""Simulador determinista: la dirección del tag describe el patrón.

Sintaxis de la dirección: ``patron(param=valor, ...)``. Patrones:

- ``const(value=5)``
- ``ramp(min=0, max=100, period=60)``: sube de ``min`` a ``max`` en ``period`` segundos y repite.
- ``sine(offset=50, amplitude=10, period=30, phase=0)``
- ``pulse(low=0, high=1, period=10, width=2)``: ``high`` durante ``width`` segundos de cada periodo.
- ``random(min=0, max=10, step=1)``: valor acotado que cambia cada ``step`` segundos.
- ``fault(every=60, duration=10, value=0)``: falla la lectura ``duration`` segundos de cada
  ``every``; fuera de esa ventana devuelve ``value``.

El valor depende solo de la semilla del escenario, el código del tag y los segundos desde la época
del escenario, así que la misma configuración da siempre la misma secuencia.
"""

from __future__ import annotations

import math
import random
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from ..clock import Clock
from ..domain import DeviceError, ReadResult, TagConfig
from .base import DriverInfo, WriteRejected

PATTERNS: dict[str, dict[str, float]] = {
    "const": {"value": 0.0},
    "ramp": {"min": 0.0, "max": 100.0, "period": 60.0},
    "sine": {"offset": 0.0, "amplitude": 1.0, "period": 60.0, "phase": 0.0},
    "pulse": {"low": 0.0, "high": 1.0, "period": 10.0, "width": 1.0},
    "random": {"min": 0.0, "max": 1.0, "step": 1.0},
    "fault": {"every": 60.0, "duration": 10.0, "value": 0.0},
}
ADDRESS_RE = re.compile(r"^\s*([a-z]+)\s*(?:\((.*)\))?\s*$")
DEFAULT_EPOCH = datetime(2027, 1, 1, tzinfo=UTC)
MAX_LATENCY_MS = 5000
WRITE_BEHAVIORS = ("accept", "reject", "ignore", "drift", "hang")


class AddressError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Pattern:
    name: str
    params: dict[str, float]


@dataclass(frozen=True, slots=True)
class Fault:
    """Ventana de falla de un escenario: del dispositivo (``target='device'``) o de un tag."""

    target: str
    start: float
    duration: float
    every: float | None = None

    def active(self, t: float) -> bool:
        if t < self.start:
            return False
        offset = t - self.start
        if self.every:
            offset %= self.every
        return offset < self.duration


@dataclass(frozen=True, slots=True)
class Scenario:
    seed: int = 0
    epoch: datetime = DEFAULT_EPOCH
    faults: tuple[Fault, ...] = field(default_factory=tuple)


def parse_address(address: str) -> Pattern:
    match = ADDRESS_RE.match(address or "")
    if not match or match.group(1) not in PATTERNS:
        raise AddressError(
            "Patrón desconocido. Usa const, ramp, sine, pulse, random o fault, "
            "por ejemplo sine(offset=50, amplitude=10, period=30)."
        )
    name = match.group(1)
    params = dict(PATTERNS[name])
    body = (match.group(2) or "").strip()
    if body:
        for part in body.split(","):
            key, sep, raw = part.partition("=")
            key = key.strip()
            if not sep or key not in params:
                raise AddressError(f"Parámetro no válido para {name}: «{part.strip()}».")
            try:
                value = float(raw)
            except ValueError as exc:
                raise AddressError(f"«{key}» debe ser un número.") from exc
            if not math.isfinite(value):
                raise AddressError(f"«{key}» debe ser un número finito.")
            params[key] = value
    for key in ("period", "step", "every"):
        if key in params and params[key] <= 0:
            raise AddressError(f"«{key}» debe ser mayor que cero.")
    if name == "ramp" and params["max"] <= params["min"]:
        raise AddressError("En ramp, max debe ser mayor que min.")
    if name == "random" and params["max"] < params["min"]:
        raise AddressError("En random, max no puede ser menor que min.")
    if name == "pulse" and not 0 <= params["width"] <= params["period"]:
        raise AddressError("En pulse, width debe estar entre 0 y period.")
    if name == "fault" and not 0 <= params["duration"] <= params["every"]:
        raise AddressError("En fault, duration debe estar entre 0 y every.")
    return Pattern(name, params)


def evaluate(pattern: Pattern, t: float, seed: int, tag_code: str) -> float:
    """Valor del patrón ``t`` segundos después de la época. Lanza ``LookupError`` si falla."""
    p = pattern.params
    match pattern.name:
        case "const":
            return p["value"]
        case "ramp":
            return p["min"] + (p["max"] - p["min"]) * ((t % p["period"]) / p["period"])
        case "sine":
            angle = 2 * math.pi * t / p["period"] + math.radians(p["phase"])
            return p["offset"] + p["amplitude"] * math.sin(angle)
        case "pulse":
            return p["high"] if (t % p["period"]) < p["width"] else p["low"]
        case "random":
            step = math.floor(t / p["step"])
            # Semilla de texto: Python la convierte con SHA-512, estable entre ejecuciones.
            rng = random.Random(f"{seed}:{tag_code}:{step}")
            return round(rng.uniform(p["min"], p["max"]), 6)
        case "fault":
            if (t % p["every"]) < p["duration"]:
                raise LookupError("simulated_fault")
            return p["value"]
    raise AddressError(pattern.name)  # pragma: no cover


def scenario_from_row(row: dict[str, Any] | None) -> Scenario:
    if not row:
        return Scenario()
    faults = tuple(
        Fault(
            target=str(item["target"]),
            start=float(item["start"]),
            duration=float(item["duration"]),
            every=float(item["every"]) if item.get("every") else None,
        )
        for item in row.get("faults", [])
    )
    epoch = row.get("epoch") or DEFAULT_EPOCH
    if isinstance(epoch, str):
        epoch = datetime.fromisoformat(epoch)
    return Scenario(seed=int(row.get("seed", 0)), epoch=epoch, faults=faults)


class SimulatorDriver:
    """Driver simulado. ``latency_ms`` del perfil simula el tiempo de respuesta del equipo."""

    name = "simulator"

    def __init__(self, profile: dict[str, Any], scenario: Scenario, clock: Clock) -> None:
        self.scenario = scenario
        self.clock = clock
        self.latency = float(profile.get("latency_ms", 0)) / 1000
        self.connected = False
        self._patterns: dict[str, Pattern] = {}
        # Valores escritos (Sprint 14): mandan sobre el patrón hasta reiniciar el driver.
        self.written: dict[str, Any] = {}
        self.write_behavior = str(profile.get("write_behavior", "accept"))

    def _t(self) -> float:
        return (self.clock.now() - self.scenario.epoch).total_seconds()

    def _device_fault(self, t: float) -> bool:
        return any(f.target == "device" and f.active(t) for f in self.scenario.faults)

    async def connect(self) -> None:
        if self._device_fault(self._t()):
            raise DeviceError("simulated_device_fault")
        self.connected = True

    async def disconnect(self) -> None:
        self.connected = False

    async def read_batch(self, tags: list[TagConfig]) -> list[ReadResult]:
        if self.latency:
            await self.clock.sleep(self.latency)
        t = self._t()
        if not self.connected or self._device_fault(t):
            self.connected = False
            raise DeviceError("simulated_device_fault")
        results = []
        for tag in tags:
            pattern = self._patterns.get(tag.address)
            if pattern is None:
                pattern = self._patterns[tag.address] = parse_address(tag.address)
            if any(f.target == tag.code and f.active(t) for f in self.scenario.faults):
                results.append(ReadResult(tag.id, error="simulated_fault"))
                continue
            if tag.id in self.written:
                results.append(ReadResult(tag.id, self.written[tag.id]))
                continue
            try:
                results.append(
                    ReadResult(tag.id, evaluate(pattern, t, self.scenario.seed, tag.code))
                )
            except LookupError as exc:
                results.append(ReadResult(tag.id, error=str(exc)))
        return results

    async def write(self, tag: TagConfig, raw: Any) -> None:
        """Escritura simulada. ``write_behavior`` del perfil provoca los casos de prueba:

        - ``accept``: guarda el valor y la lectura siguiente lo devuelve.
        - ``reject``: el «PLC» rechaza la orden (enclavamiento simulado).
        - ``ignore``: acepta la orden pero el valor no cambia.
        - ``drift``: guarda el valor con una diferencia de una unidad.
        - ``hang``: no responde (vence el plazo de escritura).
        """
        if self.latency:
            await self.clock.sleep(self.latency)
        if not self.connected or self._device_fault(self._t()):
            self.connected = False
            raise DeviceError("simulated_device_fault")
        behavior = self.write_behavior
        if behavior == "reject":
            raise WriteRejected("simulated_interlock")
        if behavior == "hang":
            await self.clock.sleep(3600)
            return
        if behavior == "ignore":
            return
        if behavior == "drift" and not isinstance(raw, bool):
            raw = raw + 1
        self.written[tag.id] = raw

    def health(self) -> dict[str, Any]:
        return {"connected": self.connected}

    async def test(self) -> dict[str, Any]:
        started = self.clock.monotonic()
        try:
            await self.connect()
        except DeviceError as exc:
            return {"ok": False, "detail": str(exc), "latency_ms": 0}
        if self.latency:
            await self.clock.sleep(self.latency)
        return {
            "ok": True,
            "detail": "simulator_ready",
            "latency_ms": round((self.clock.monotonic() - started) * 1000, 1),
        }


def validate_profile(profile: dict[str, Any]) -> list[str]:
    errors = []
    allowed = {"scenario", "latency_ms", "write_behavior"}
    for key in profile:
        if key not in allowed:
            errors.append(f"El simulador no usa «{key}».")
    latency = profile.get("latency_ms", 0)
    if not isinstance(latency, int | float) or isinstance(latency, bool):
        errors.append("latency_ms debe ser un número.")
    elif not 0 <= latency <= MAX_LATENCY_MS:
        errors.append(f"latency_ms debe estar entre 0 y {MAX_LATENCY_MS}.")
    if profile.get("write_behavior", "accept") not in WRITE_BEHAVIORS:
        errors.append("write_behavior debe ser " + ", ".join(WRITE_BEHAVIORS) + ".")
    scenario = profile.get("scenario")
    if scenario is not None and not isinstance(scenario, str):
        errors.append("scenario debe ser el código de un escenario.")
    return errors


def preview(address: str, scenario: Scenario, tag_code: str, start: float, step: float, count: int):
    pattern = parse_address(address)
    points = []
    for i in range(count):
        t = start + i * step
        if any(f.target in ("device", tag_code) and f.active(t) for f in scenario.faults):
            points.append({"t": round(t, 3), "value": None, "error": "simulated_fault"})
            continue
        try:
            points.append(
                {"t": round(t, 3), "value": evaluate(pattern, t, scenario.seed, tag_code)}
            )
        except LookupError as exc:
            points.append({"t": round(t, 3), "value": None, "error": str(exc)})
    return points


INFO = DriverInfo(
    id="simulator",
    label="Simulador",
    version="1.0.0",
    library="propio",
    capabilities=("read", "batch_read", "write", "scenarios", "faults", "deterministic"),
    data_types=("bool", "int", "float", "string"),
    address_help="Patrón: const, ramp, sine, pulse, random o fault, por ejemplo sine(period=30).",
    profile_fields=(
        {"key": "scenario", "label": "Escenario", "type": "string"},
        {
            "key": "latency_ms",
            "label": "Latencia simulada (ms)",
            "type": "int",
            "default": 0,
            "min": 0,
            "max": MAX_LATENCY_MS,
        },
        {
            "key": "write_behavior",
            "label": "Respuesta simulada a escrituras",
            "type": "choice",
            "choices": list(WRITE_BEHAVIORS),
            "default": "accept",
        },
    ),
    tested_against=("Pruebas propias deterministas",),
    limits={"write": "valor guardado en memoria; requiere política publicada"},
)


def check_address(address: str, data_type: str | None) -> tuple[str | None, str | None]:
    try:
        parse_address(address)
    except AddressError as exc:
        return str(exc), None
    return None, address.strip()
