"""Registro de drivers (ADR-0007 y ADR-0009). Todos cumplen el contrato de ``base.PlcDriver``;
los que declaran la capacidad ``write`` también ``base.WritableDriver``. Agregar un driver es
agregar un módulo aquí; el motor de lectura no cambia."""

from __future__ import annotations

from types import ModuleType
from typing import Any

from ..clock import Clock
from . import modbus, opcua, simulator
from .base import DriverInfo, PlcDriver

PLUGINS: dict[str, ModuleType] = {
    "simulator": simulator,
    "modbus_tcp": modbus,
    "opcua": opcua,
}
DRIVERS = tuple(PLUGINS)

__all__ = ["DRIVERS", "PLUGINS", "DriverInfo", "PlcDriver", "build", "info", "validate_address"]


def info(driver: str) -> DriverInfo | None:
    module = PLUGINS.get(driver)
    return module.INFO if module else None


def validate_profile(driver: str, profile: dict[str, Any]) -> list[str]:
    module = PLUGINS.get(driver)
    if module is None:
        return [f"Driver desconocido: {driver}."]
    return module.validate_profile(profile)


def check_address(driver: str, address: str, data_type: str | None = None):
    """Devuelve (error, dirección normalizada)."""
    module = PLUGINS.get(driver)
    if module is None:
        return f"Driver desconocido: {driver}.", None
    return module.check_address(address, data_type)


def validate_address(driver: str, address: str, data_type: str | None = None) -> str | None:
    return check_address(driver, address, data_type)[0]


def can_write(driver: str) -> bool:
    found = info(driver)
    return bool(found and "write" in found.capabilities)


def write_problem(driver: str, address: str | None, data_type: str | None) -> str | None:
    """Motivo por el que un tag no puede ser de escritura, o ``None`` si puede serlo."""
    if not can_write(driver):
        return "Este driver no admite escritura."
    if data_type == "string":
        return "Los tags de texto no se escriben."
    if driver == "modbus_tcp" and address and not modbus.writable(address):
        return "En Modbus solo se escriben bobinas (co) y registros de retención (hr) numéricos."
    return None


def build(driver: str, profile: dict[str, Any], scenario: dict[str, Any] | None, clock: Clock):
    if driver == "simulator":
        return simulator.SimulatorDriver(profile, simulator.scenario_from_row(scenario), clock)
    if driver == "modbus_tcp":
        return modbus.ModbusTcpDriver(profile, clock)
    if driver == "opcua":
        return opcua.OpcUaDriver(profile, clock)
    raise ValueError(driver)
