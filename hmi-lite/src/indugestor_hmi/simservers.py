"""Servidores simulados Modbus TCP y OPC UA para pruebas y demostración (decisión 1).

Escuchan solo en 127.0.0.1. No son equipos reales: sirven un mapa fijo y conocido, más una zona
que cambia con el tiempo, y permiten provocar fallas (caída, lentitud, respuesta inválida).
"""

from __future__ import annotations

import asyncio
import contextlib
import math
import struct
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

LOOPBACK = "127.0.0.1"

# Mapa fijo de registros de retención (posición desde 0).
HR_INT16 = 0  # -1234
HR_UINT16 = 1  # 54321
HR_INT32 = 2  # -123456, ABCD
HR_FLOAT32 = 4  # 21.5, ABCD
HR_FLOAT32_CDAB = 6  # 21.5, palabras invertidas
HR_FLOAT64 = 8  # 3.141592653589793, ABCD
HR_STRING = 12  # "LOTE-01", 4 registros
HR_NAN = 20  # float32 NaN: dato inválido
HR_FLOAT32_BADC = 22  # 21.5, bytes invertidos en cada registro
HR_DYNAMIC = 1000  # zona que cambia cada segundo: valor (i + segundo) % 1000
IR_FIXED = 0  # 777
# Zona protegida por un enclavamiento simulado: escribir aquí responde la excepción 4.
HR_INTERLOCK = range(900, 1000)
CO_INTERLOCK = range(900, 1000)
REGISTERS = 10_000
FLOAT_VALUE = 21.5


def words(fmt: str, value: Any, order: str = "ABCD") -> list[int]:
    raw = struct.pack(">" + fmt, value)
    regs = [raw[i : i + 2] for i in range(0, len(raw), 2)]
    if order in ("BADC", "DCBA"):
        regs = [reg[::-1] for reg in regs]
    if order in ("CDAB", "DCBA"):
        regs = regs[::-1]
    return [int.from_bytes(reg, "big") for reg in regs]


def fixed_holding() -> dict[int, int]:
    values: dict[int, int] = {}

    def put(start: int, regs: list[int]) -> None:
        for i, reg in enumerate(regs):
            values[start + i] = reg

    put(HR_INT16, words("h", -1234))
    put(HR_UINT16, words("H", 54321))
    put(HR_INT32, words("i", -123456))
    put(HR_FLOAT32, words("f", FLOAT_VALUE))
    put(HR_FLOAT32_CDAB, words("f", FLOAT_VALUE, "CDAB"))
    put(HR_FLOAT64, words("d", math.pi))
    text = b"LOTE-01\x00"
    put(HR_STRING, [int.from_bytes(text[i : i + 2], "big") for i in range(0, 8, 2)])
    put(HR_NAN, words("f", float("nan")))
    put(HR_FLOAT32_BADC, words("f", FLOAT_VALUE, "BADC"))
    return values


@dataclass
class ModbusSimServer:
    """Servidor Modbus TCP mínimo (lectura 1 a 4, escritura 5, 6 y 16). Cuenta las peticiones."""

    port: int = 0
    unit_id: int = 1
    clock: Callable[[], float] = time.time
    requests: int = 0
    delay_s: float = 0.0
    garbage: bool = False
    holding: dict[int, int] = field(default_factory=fixed_holding)
    coils: dict[int, bool] = field(default_factory=dict)
    # ``ignore_writes`` acepta la orden y no cambia nada (para probar «valor distinto»).
    ignore_writes: bool = False
    writes: int = 0
    _server: asyncio.Server | None = None
    _writers: set[asyncio.StreamWriter] = field(default_factory=set)

    async def start(self) -> ModbusSimServer:
        self._server = await asyncio.start_server(self._handle, LOOPBACK, self.port)
        self.port = self._server.sockets[0].getsockname()[1]
        return self

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            for writer in list(self._writers):
                writer.close()
            with contextlib.suppress(Exception):
                await self._server.wait_closed()
            self._server = None

    def register(self, area: str, address: int) -> int:
        if area == "hr" and address >= HR_DYNAMIC:
            return (address - HR_DYNAMIC + int(self.clock())) % 1000
        if area == "hr":
            return self.holding.get(address, 0)
        if area == "ir":
            return 777 if address == IR_FIXED else address % 100
        raise KeyError(area)

    def bit(self, area: str, address: int) -> bool:
        if area == "co":
            return self.coils.get(address, address % 2 == 0)
        return address % 3 == 0

    def _write(self, function: int, pdu: bytes) -> bytes:
        if function == 5 and len(pdu) == 5:
            address, raw = struct.unpack(">HH", pdu[1:5])
            if raw not in (0x0000, 0xFF00):
                return bytes([function | 0x80, 3])
            if address >= REGISTERS:
                return bytes([function | 0x80, 2])
            if address in CO_INTERLOCK:
                return bytes([function | 0x80, 4])
            self.writes += 1
            if not self.ignore_writes:
                self.coils[address] = raw == 0xFF00
            return pdu[:5]
        if function == 6 and len(pdu) == 5:
            address, value = struct.unpack(">HH", pdu[1:5])
            regs = {address: value}
            echo = pdu[:5]
        elif function == 16 and len(pdu) >= 6:
            address, count, size = struct.unpack(">HHB", pdu[1:6])
            if not 1 <= count <= 123 or size != 2 * count or len(pdu) != 6 + size:
                return bytes([function | 0x80, 3])
            values = struct.unpack(f">{count}H", pdu[6:])
            regs = {address + i: v for i, v in enumerate(values)}
            echo = pdu[:5]
        else:
            return bytes([function | 0x80, 1])
        if max(regs) >= REGISTERS or max(regs) >= HR_DYNAMIC:
            return bytes([function | 0x80, 2])
        if any(reg in HR_INTERLOCK for reg in regs):
            return bytes([function | 0x80, 4])
        self.writes += 1
        if not self.ignore_writes:
            self.holding.update(regs)
        return echo

    def _respond(self, function: int, start: int, count: int) -> bytes:
        bit_fn = function in (1, 2)
        limit = 2000 if bit_fn else 125
        if not 1 <= count <= limit:
            return bytes([function | 0x80, 3])
        if start + count > REGISTERS:
            return bytes([function | 0x80, 2])
        if bit_fn:
            area = "co" if function == 1 else "di"
            bits = [self.bit(area, start + i) for i in range(count)]
            payload = bytearray((count + 7) // 8)
            for i, value in enumerate(bits):
                if value:
                    payload[i // 8] |= 1 << (i % 8)
            return bytes([function, len(payload)]) + bytes(payload)
        area = "hr" if function == 3 else "ir"
        regs = [self.register(area, start + i) for i in range(count)]
        return bytes([function, 2 * count]) + b"".join(r.to_bytes(2, "big") for r in regs)

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._writers.add(writer)
        try:
            while True:
                header = await reader.readexactly(7)
                tid, _, length, unit = struct.unpack(">HHHB", header)
                pdu = await reader.readexactly(length - 1)
                self.requests += 1
                if self.delay_s:
                    await asyncio.sleep(self.delay_s)
                function = pdu[0]
                if unit != self.unit_id:
                    body = bytes([function | 0x80, 11])
                elif function in (1, 2, 3, 4) and len(pdu) == 5:
                    start, count = struct.unpack(">HH", pdu[1:5])
                    body = self._respond(function, start, count)
                elif function in (5, 6, 16):
                    body = self._write(function, pdu)
                else:
                    body = bytes([function | 0x80, 1])
                if self.garbage:
                    body = bytes([function, 7, 1])
                writer.write(struct.pack(">HHHB", tid, 0, len(body) + 1, unit) + body)
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            self._writers.discard(writer)
            writer.close()


# OPC UA ---------------------------------------------------------------------------------------

OPCUA_NAMESPACE = "urn:indugestor:sim"
OPCUA_PATH = "/indugestor/sim"


@dataclass
class OpcUaSimServer:
    """Servidor OPC UA simulado con variables de cada tipo y una zona de carga."""

    port: int = 0
    load_tags: int = 0
    certificate: Path | None = None
    private_key: Path | None = None
    users: dict[str, str] | None = None
    tick_s: float = 1.0
    server: Any = None
    ns: int = 0
    nodes: dict[str, Any] = field(default_factory=dict)
    _task: asyncio.Task | None = None

    @property
    def endpoint(self) -> str:
        return f"opc.tcp://{LOOPBACK}:{self.port}{OPCUA_PATH}"

    async def start(self) -> OpcUaSimServer:
        from asyncua import Server, ua

        if not self.port:
            probe = await asyncio.start_server(lambda r, w: None, LOOPBACK, 0)
            self.port = probe.sockets[0].getsockname()[1]
            probe.close()
            await probe.wait_closed()
        user_manager = _UserManager(self.users) if self.users is not None else None
        server = Server(user_manager=user_manager)
        await server.init()
        server.set_endpoint(self.endpoint)
        server.set_server_name("InduGestor simulador OPC UA")
        if self.certificate and self.private_key:
            await server.load_certificate(str(self.certificate))
            await server.load_private_key(str(self.private_key))
            server.set_security_policy(
                [
                    ua.SecurityPolicyType.NoSecurity,
                    ua.SecurityPolicyType.Basic256Sha256_SignAndEncrypt,
                    ua.SecurityPolicyType.Basic256Sha256_Sign,
                ]
            )
        else:
            server.set_security_policy([ua.SecurityPolicyType.NoSecurity])
        if self.users is not None:
            server.set_security_IDs(["Username"])
        self.ns = await server.register_namespace(OPCUA_NAMESPACE)
        ns = self.ns

        def ids(text: str, name: str) -> tuple[Any, Any]:
            return ua.NodeId(text, ns), ua.QualifiedName(name, ns)

        line = await server.nodes.objects.add_object_with_id(*ids("Linea1", "Linea1"))

        async def var(name: str, value: Any, variant: Any) -> None:
            self.nodes[name] = await line.add_variable_with_id(
                *ids(f"Linea1.{name}", name), ua.Variant(value, variant)
            )

        await var("Temperatura", FLOAT_VALUE, ua.VariantType.Double)
        await var("Encendido", True, ua.VariantType.Boolean)
        await var("Contador", 0, ua.VariantType.Int32)
        await var("Lote", "LOTE-01", ua.VariantType.String)
        await var("Presion", 2.5, ua.VariantType.Float)
        await var("Matriz", [1, 2, 3], ua.VariantType.Int32)
        await var("Fecha", datetime(2027, 1, 1, tzinfo=UTC), ua.VariantType.DateTime)
        # Variables escribibles (Sprint 14). Las demás son de solo lectura para los clientes.
        await var("Consigna", 50.0, ua.VariantType.Double)
        await var("Marcha", False, ua.VariantType.Boolean)
        await var("Velocidad", 1200, ua.VariantType.Int32)
        for name in ("Consigna", "Marcha", "Velocidad"):
            await self.nodes[name].set_writable()
        if self.load_tags:
            folder = await server.nodes.objects.add_folder_with_id(*ids("Carga", "Carga"))
            for i in range(self.load_tags):
                self.nodes[f"Carga.{i}"] = await folder.add_variable_with_id(
                    *ids(f"Carga.{i}", f"C{i}"), ua.Variant(float(i), ua.VariantType.Double)
                )
        await server.start()
        self.server = server
        self._task = asyncio.ensure_future(self._tick())
        return self

    async def _tick(self) -> None:
        from asyncua import ua

        count = 0
        with contextlib.suppress(asyncio.CancelledError):
            while True:
                await asyncio.sleep(self.tick_s)
                count += 1
                await self.nodes["Contador"].write_value(count, ua.VariantType.Int32)
                for i in range(self.load_tags):
                    await self.nodes[f"Carga.{i}"].write_value(
                        float((i + count) % 1000), ua.VariantType.Double
                    )

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task
            self._task = None
        if self.server is not None:
            with contextlib.suppress(Exception):
                await self.server.stop()
            self.server = None


class _UserManager:
    def __init__(self, users: dict[str, str]) -> None:
        self.users = users

    def get_user(self, iserver: Any, username=None, password=None, certificate=None):
        from asyncua.server.user_managers import User, UserRole

        if username is not None and self.users.get(username) == password:
            return User(role=UserRole.User, name=username)
        return None


async def make_certificate(directory: Path, name: str) -> tuple[Path, Path]:
    """Certificado autofirmado de prueba (nunca de producción)."""
    from asyncua.crypto.cert_gen import setup_self_signed_certificate
    from cryptography.x509.oid import ExtendedKeyUsageOID

    directory.mkdir(parents=True, exist_ok=True)
    key, cert = directory / f"{name}.pem", directory / f"{name}.der"
    await setup_self_signed_certificate(
        key,
        cert,
        f"urn:indugestor:{name}",
        "localhost",
        [ExtendedKeyUsageOID.CLIENT_AUTH, ExtendedKeyUsageOID.SERVER_AUTH],
        {"countryName": "CO", "organizationName": "InduGestor pruebas", "commonName": name},
    )
    return cert, key


async def serve_forever(
    modbus_port: int | None, opcua_port: int | None, load_tags: int = 0
) -> None:
    """Arranca los servidores pedidos; ``None`` deja uno apagado."""
    running: list[Any] = []
    try:
        if modbus_port is not None:
            modbus = await ModbusSimServer(port=modbus_port).start()
            running.append(modbus)
            print(f"Modbus TCP simulado en {LOOPBACK}:{modbus.port}", flush=True)
        if opcua_port is not None:
            opcua = await OpcUaSimServer(port=opcua_port, load_tags=load_tags).start()
            running.append(opcua)
            print(f"OPC UA simulado en {opcua.endpoint}", flush=True)
        await asyncio.Event().wait()
    finally:
        for server in reversed(running):
            await server.stop()
