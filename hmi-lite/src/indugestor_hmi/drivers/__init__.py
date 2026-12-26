"""Registro de drivers. En el Sprint 11 solo existe el simulador; no hay drivers de PLC reales."""

from __future__ import annotations

from typing import Any, Protocol

from ..clock import Clock
from ..domain import ReadResult, TagConfig
from . import simulator


class Driver(Protocol):
    name: str

    async def connect(self) -> None: ...

    async def disconnect(self) -> None: ...

    async def read(self, tags: list[TagConfig]) -> list[ReadResult]: ...

    async def test(self) -> dict[str, Any]: ...


DRIVERS = ("simulator",)


def validate_profile(driver: str, profile: dict[str, Any]) -> list[str]:
    if driver == "simulator":
        return simulator.validate_profile(profile)
    return [f"Driver desconocido: {driver}."]


def validate_address(driver: str, address: str) -> str | None:
    if driver == "simulator":
        try:
            simulator.parse_address(address)
        except simulator.AddressError as exc:
            return str(exc)
        return None
    return f"Driver desconocido: {driver}."


def build(driver: str, profile: dict[str, Any], scenario: dict[str, Any] | None, clock: Clock):
    if driver == "simulator":
        return simulator.SimulatorDriver(profile, simulator.scenario_from_row(scenario), clock)
    raise ValueError(driver)
