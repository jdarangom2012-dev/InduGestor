"""Driver Modbus TCP con lecturas agrupadas en bloques (Sprint 12) y escritura en bobinas y
registros de retención con política publicada (Sprint 14, ADR-0009)."""

from __future__ import annotations

import ipaddress
import math
import re
import struct
import time
from dataclasses import dataclass, field
from typing import Any

from ..clock import Clock
from ..domain import DataType, DeviceError, ReadResult, TagConfig
from .base import (
    ERR_CLOSED,
    ERR_CONNECT,
    ERR_INVALID_VALUE,
    ERR_NOT_WRITABLE,
    ERR_TIMEOUT,
    DriverInfo,
    DriverStats,
    WriteRejected,
)

AREAS = {"co": "coil", "di": "discrete_input", "ir": "input_register", "hr": "holding_register"}
BIT_AREAS = frozenset({"co", "di"})
WRITABLE_AREAS = frozenset({"co", "hr"})
# Registros que ocupa cada tipo.
TYPES = {
    "bool": 0,
    "int16": 1,
    "uint16": 1,
    "int32": 2,
    "uint32": 2,
    "float32": 2,
    "float64": 4,
    "string": None,
}
STRUCT = {"int16": "h", "uint16": "H", "int32": "i", "uint32": "I", "float32": "f", "float64": "d"}
# Orden de bytes y palabras: A es el byte más significativo.
ORDERS = {
    "ABCD": ("big", "big"),
    "BADC": ("little", "big"),
    "CDAB": ("big", "little"),
    "DCBA": ("little", "little"),
}
COMPATIBLE = {
    DataType.BOOL: {"bool"},
    DataType.INT: {"int16", "uint16", "int32", "uint32"},
    DataType.FLOAT: {"int16", "uint16", "int32", "uint32", "float32", "float64"},
    DataType.STRING: {"string"},
}
MAX_REGISTERS = 125
MAX_BITS = 2000
MAX_STRING_REGISTERS = 60
HOST_RE = re.compile(
    r"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9\-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9\-]{0,61}[A-Za-z0-9])?)*$"
)

DEFAULTS = {
    "port": 502,
    "unit_id": 1,
    "timeout_ms": 1000,
    "byte_order": "big",
    "word_order": "big",
    "max_gap": 10,
    "max_registers": MAX_REGISTERS,
    "max_bits": MAX_BITS,
}

INFO = DriverInfo(
    id="modbus_tcp",
    label="Modbus TCP",
    version="1.0.0",
    library="pymodbus 3",
    capabilities=("read", "batch_read", "write", "block_planning", "byte_order", "word_order"),
    data_types=tuple(TYPES),
    address_help=(
        "área:posición[:tipo[:registros]][:orden]. Áreas co, di, ir, hr; posición desde 0; "
        "tipos bool, int16, uint16, int32, uint32, float32, float64 y string:N; "
        "orden ABCD, BADC, CDAB o DCBA. Ejemplos: hr:100:float32, co:5, hr:200:string:8."
    ),
    profile_fields=(
        {"key": "host", "label": "Equipo (IP o nombre)", "type": "string", "required": True},
        {"key": "port", "label": "Puerto", "type": "int", "default": 502, "min": 1, "max": 65535},
        {"key": "unit_id", "label": "Unidad", "type": "int", "default": 1, "min": 0, "max": 255},
        {
            "key": "timeout_ms",
            "label": "Tiempo máximo (ms)",
            "type": "int",
            "default": 1000,
            "min": 100,
            "max": 10000,
        },
        {
            "key": "byte_order",
            "label": "Orden de bytes",
            "type": "choice",
            "choices": ["big", "little"],
            "default": "big",
        },
        {
            "key": "word_order",
            "label": "Orden de palabras",
            "type": "choice",
            "choices": ["big", "little"],
            "default": "big",
        },
        {
            "key": "max_gap",
            "label": "Hueco máximo al agrupar",
            "type": "int",
            "default": 10,
            "min": 0,
            "max": 100,
        },
        {
            "key": "max_registers",
            "label": "Registros por petición",
            "type": "int",
            "default": MAX_REGISTERS,
            "min": 1,
            "max": MAX_REGISTERS,
        },
        {
            "key": "max_bits",
            "label": "Bits por petición",
            "type": "int",
            "default": MAX_BITS,
            "min": 1,
            "max": MAX_BITS,
        },
    ),
    tested_against=(
        "Servidor Modbus TCP simulado de HMI Lite (funciones 1 a 4) en el propio equipo, con el cliente pymodbus 3.17",
    ),
    limits={"max_registers": MAX_REGISTERS, "max_bits": MAX_BITS, "write": "deshabilitada"},
)


class AddressError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class ModbusAddress:
    area: str
    offset: int
    type: str
    registers: int
    order: str | None = None

    @property
    def size(self) -> int:
        return 1 if self.area in BIT_AREAS else self.registers

    def text(self) -> str:
        parts = [self.area, str(self.offset)]
        if self.area not in BIT_AREAS:
            parts.append(self.type)
            if self.type == "string":
                parts.append(str(self.registers))
        if self.order:
            parts.append(self.order)
        return ":".join(parts)


def parse_address(address: str) -> ModbusAddress:
    parts = [part.strip() for part in (address or "").strip().split(":")]
    if len(parts) < 2 or parts[0].lower() not in AREAS:
        raise AddressError("Usa área:posición, por ejemplo hr:100:float32 o co:5.")
    area = parts[0].lower()
    if not parts[1].isdigit() or not 0 <= int(parts[1]) <= 65535:
        raise AddressError("La posición debe ser un número de 0 a 65535.")
    offset = int(parts[1])
    rest = parts[2:]
    order = None
    if rest and rest[-1].upper() in ORDERS:
        order = rest.pop().upper()
    kind = rest.pop(0).lower() if rest else ("bool" if area in BIT_AREAS else "int16")
    if kind not in TYPES:
        raise AddressError(f"Tipo desconocido «{kind}».")
    if area in BIT_AREAS:
        if kind != "bool" or rest or order:
            raise AddressError("Las bobinas y entradas discretas solo admiten bool.")
        return ModbusAddress(area, offset, "bool", 1)
    if kind == "bool":
        raise AddressError("bool solo aplica a bobinas (co) y entradas discretas (di).")
    if kind == "string":
        if len(rest) != 1 or not rest[0].isdigit():
            raise AddressError("string necesita el número de registros, por ejemplo string:8.")
        registers = int(rest[0])
        if not 1 <= registers <= MAX_STRING_REGISTERS:
            raise AddressError(f"string admite de 1 a {MAX_STRING_REGISTERS} registros.")
    else:
        if rest:
            raise AddressError("Sobra información en la dirección.")
        registers = TYPES[kind]
    if offset + registers - 1 > 65535:
        raise AddressError("La dirección se sale del mapa Modbus.")
    return ModbusAddress(area, offset, kind, registers, order)


def check_address(address: str, data_type: str | None) -> tuple[str | None, str | None]:
    """Devuelve (error, dirección normalizada)."""
    try:
        parsed = parse_address(address)
    except AddressError as exc:
        return str(exc), None
    if data_type and parsed.type not in COMPATIBLE.get(DataType(data_type), set()):
        return (
            f"La dirección es {parsed.type}, que no encaja con un tag de tipo {data_type}.",
            None,
        )
    return None, parsed.text()


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def validate_profile(profile: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    allowed = {"host", *DEFAULTS}
    for key in profile:
        if key not in allowed:
            errors.append(f"Modbus TCP no usa «{key}».")
    host = profile.get("host")
    if not isinstance(host, str) or not host:
        errors.append("Indica el equipo: una IP o un nombre.")
    else:
        try:
            ipaddress.ip_address(host)
        except ValueError:
            if not HOST_RE.match(host):
                errors.append("El equipo debe ser una IP o un nombre válido, sin puerto ni ruta.")
    for spec in INFO.profile_fields:
        key = spec["key"]
        if key not in profile or spec["type"] == "string":
            continue
        value = profile[key]
        if spec["type"] == "int":
            if not _is_int(value) or not spec["min"] <= value <= spec["max"]:
                errors.append(f"«{key}» debe ser un entero de {spec['min']} a {spec['max']}.")
        elif spec["type"] == "choice" and value not in spec["choices"]:
            errors.append(f"«{key}» debe ser {' o '.join(spec['choices'])}.")
    return errors


# Planificación de bloques -------------------------------------------------------------------


@dataclass(slots=True)
class ReadBlock:
    area: str
    start: int
    count: int
    items: list[tuple[TagConfig, ModbusAddress]] = field(default_factory=list)

    @property
    def end(self) -> int:
        return self.start + self.count


def plan_blocks(
    items: list[tuple[TagConfig, ModbusAddress]],
    max_gap: int,
    max_registers: int = MAX_REGISTERS,
    max_bits: int = MAX_BITS,
) -> list[ReadBlock]:
    """Agrupa direcciones cercanas del mismo área sin pasar el máximo por petición."""
    blocks: list[ReadBlock] = []
    ordered = sorted(items, key=lambda item: (item[1].area, item[1].offset, -item[1].size))
    current: ReadBlock | None = None
    for tag, address in ordered:
        limit = max_bits if address.area in BIT_AREAS else max_registers
        end = address.offset + address.size
        if (
            current is not None
            and current.area == address.area
            and address.offset - current.end <= max_gap
            and max(end, current.end) - current.start <= limit
        ):
            current.count = max(end, current.end) - current.start
            current.items.append((tag, address))
            continue
        current = ReadBlock(address.area, address.offset, address.size, [(tag, address)])
        blocks.append(current)
    return blocks


# Decodificación -----------------------------------------------------------------------------


def decode(registers: list[int], address: ModbusAddress, byte_order: str, word_order: str) -> Any:
    if address.order:
        byte_order, word_order = ORDERS[address.order]
    words = [int(reg).to_bytes(2, "big") for reg in registers]
    if byte_order == "little":
        words = [word[::-1] for word in words]
    if address.type == "string":
        raw = b"".join(words)
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError(ERR_INVALID_VALUE) from exc
        return text.rstrip("\x00 ")
    if word_order == "little":
        words = words[::-1]
    value = struct.unpack(">" + STRUCT[address.type], b"".join(words))[0]
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(ERR_INVALID_VALUE)
    return value


def encode(value: Any, address: ModbusAddress, byte_order: str, word_order: str) -> list[int]:
    """Inverso de ``decode`` para los tipos numéricos. Lanza ``ValueError`` si no cabe."""
    if address.type not in STRUCT:
        raise ValueError(ERR_NOT_WRITABLE)
    if address.order:
        byte_order, word_order = ORDERS[address.order]
    fmt = STRUCT[address.type]
    if fmt in "hHiI" and isinstance(value, float):
        if not value.is_integer():
            raise ValueError(ERR_INVALID_VALUE)
        value = int(value)
    try:
        raw = struct.pack(">" + fmt, value)
    except struct.error as exc:
        raise ValueError(ERR_INVALID_VALUE) from exc
    words = [raw[i : i + 2] for i in range(0, len(raw), 2)]
    if word_order == "little":
        words = words[::-1]
    if byte_order == "little":
        words = [word[::-1] for word in words]
    return [int.from_bytes(word, "big") for word in words]


def writable(address: str) -> bool:
    try:
        parsed = parse_address(address)
    except AddressError:
        return False
    return parsed.area in WRITABLE_AREAS and (parsed.area == "co" or parsed.type in STRUCT)


# Driver -------------------------------------------------------------------------------------


class ModbusTcpDriver:
    name = "modbus_tcp"

    def __init__(self, profile: dict[str, Any], clock: Clock) -> None:
        self.profile = {**DEFAULTS, **profile}
        self.clock = clock
        self.client: Any = None
        self.stats = DriverStats()
        self._addresses: dict[tuple[str, str], ModbusAddress] = {}
        # Un plan por grupo de lectura: el motor llama una vez por cada intervalo.
        self._plans: dict[tuple, tuple[list[ReadBlock], list[ReadResult]]] = {}

    async def connect(self) -> None:
        from pymodbus.client import AsyncModbusTcpClient

        await self.disconnect()
        self.client = AsyncModbusTcpClient(
            self.profile["host"],
            port=self.profile["port"],
            timeout=self.profile["timeout_ms"] / 1000,
            retries=0,
            reconnect_delay=0,
        )
        try:
            ok = await self.client.connect()
        except Exception as exc:
            raise DeviceError(ERR_CONNECT) from exc
        if not ok:
            raise DeviceError(ERR_CONNECT)

    async def disconnect(self) -> None:
        if self.client is not None:
            try:
                self.client.close()
            finally:
                self.client = None

    def _blocks(self, tags: list[TagConfig]) -> tuple[list[ReadBlock], list[ReadResult]]:
        key = tuple((tag.id, tag.address) for tag in tags)
        cached = self._plans.get(key)
        if cached is not None:
            return cached
        items, bad = [], []
        for tag in tags:
            cache_key = (tag.id, tag.address)
            address = self._addresses.get(cache_key)
            if address is None:
                try:
                    address = self._addresses[cache_key] = parse_address(tag.address)
                except AddressError:
                    bad.append(ReadResult(tag.id, error="invalid_address"))
                    continue
            items.append((tag, address))
        plan = plan_blocks(
            items,
            self.profile["max_gap"],
            self.profile["max_registers"],
            self.profile["max_bits"],
        )
        if len(self._plans) >= 64:
            self._plans.clear()
        self._plans[key] = (plan, bad)
        return plan, bad

    async def read_batch(self, tags: list[TagConfig]) -> list[ReadResult]:
        from pymodbus.exceptions import ModbusException

        if self.client is None or not self.client.connected:
            raise DeviceError(ERR_CLOSED)
        blocks, bad = self._blocks(tags)
        results = list(bad)
        unit = self.profile["unit_id"]
        readers = {
            "co": self.client.read_coils,
            "di": self.client.read_discrete_inputs,
            "ir": self.client.read_input_registers,
            "hr": self.client.read_holding_registers,
        }
        started = time.perf_counter()
        for block in blocks:
            self.stats.requests += 1
            try:
                response = await readers[block.area](block.start, count=block.count, device_id=unit)
            except TimeoutError as exc:
                self.stats.request_errors += 1
                raise DeviceError(ERR_TIMEOUT) from exc
            except ModbusException as exc:
                self.stats.request_errors += 1
                text = str(exc).lower()
                raise DeviceError(ERR_TIMEOUT if "timeout" in text else ERR_CLOSED) from exc
            if response.isError():
                self.stats.request_errors += 1
                code = getattr(response, "exception_code", 0)
                reason = f"modbus_exception_{code}"
                results.extend(ReadResult(tag.id, error=reason) for tag, _ in block.items)
                continue
            results.extend(self._decode_block(block, response))
        self.stats.last_request_ms = round((time.perf_counter() - started) * 1000, 2)
        self.stats.last_plan = {"tags": len(tags), "requests": len(blocks)}
        return results

    def _decode_block(self, block: ReadBlock, response: Any) -> list[ReadResult]:
        out = []
        if block.area in BIT_AREAS:
            bits = list(response.bits)
            for tag, address in block.items:
                index = address.offset - block.start
                if index >= len(bits):
                    out.append(ReadResult(tag.id, error=ERR_INVALID_VALUE))
                else:
                    out.append(ReadResult(tag.id, bool(bits[index])))
            return out
        registers = list(response.registers)
        for tag, address in block.items:
            index = address.offset - block.start
            chunk = registers[index : index + address.registers]
            if len(chunk) != address.registers:
                out.append(ReadResult(tag.id, error=ERR_INVALID_VALUE))
                continue
            try:
                value = decode(
                    chunk, address, self.profile["byte_order"], self.profile["word_order"]
                )
            except ValueError as exc:
                out.append(ReadResult(tag.id, error=str(exc)))
                continue
            out.append(ReadResult(tag.id, value))
        return out

    async def write(self, tag: TagConfig, raw: Any) -> None:
        """Escribe una bobina (función 5) o registros de retención (funciones 6 y 16)."""
        from pymodbus.exceptions import ModbusException

        if self.client is None or not self.client.connected:
            raise DeviceError(ERR_CLOSED)
        try:
            address = parse_address(tag.address)
        except AddressError as exc:
            raise WriteRejected(ERR_NOT_WRITABLE) from exc
        if address.area not in WRITABLE_AREAS:
            raise WriteRejected(ERR_NOT_WRITABLE)
        unit = self.profile["unit_id"]
        self.stats.requests += 1
        try:
            if address.area == "co":
                if not isinstance(raw, bool):
                    raise WriteRejected(ERR_INVALID_VALUE)
                response = await self.client.write_coil(address.offset, raw, device_id=unit)
            else:
                try:
                    regs = encode(
                        raw, address, self.profile["byte_order"], self.profile["word_order"]
                    )
                except ValueError as exc:
                    raise WriteRejected(str(exc)) from exc
                if len(regs) == 1:
                    response = await self.client.write_register(
                        address.offset, regs[0], device_id=unit
                    )
                else:
                    response = await self.client.write_registers(
                        address.offset, regs, device_id=unit
                    )
        except TimeoutError as exc:
            self.stats.request_errors += 1
            raise DeviceError(ERR_TIMEOUT) from exc
        except ModbusException as exc:
            self.stats.request_errors += 1
            text = str(exc).lower()
            raise DeviceError(ERR_TIMEOUT if "timeout" in text else ERR_CLOSED) from exc
        if response.isError():
            self.stats.request_errors += 1
            raise WriteRejected(f"modbus_exception_{getattr(response, 'exception_code', 0)}")

    def health(self) -> dict[str, Any]:
        return {"connected": bool(self.client and self.client.connected), **self.stats.as_dict()}

    async def test(self) -> dict[str, Any]:
        started = time.perf_counter()
        try:
            await self.connect()
        except DeviceError as exc:
            return {"ok": False, "detail": str(exc), "latency_ms": None}
        return {
            "ok": True,
            "detail": "connected",
            "latency_ms": round((time.perf_counter() - started) * 1000, 1),
        }
