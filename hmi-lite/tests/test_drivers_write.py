"""Escritura de los drivers contra los servidores simulados de 127.0.0.1 (Sprint 14)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from indugestor_hmi.clock import ManualClock, SystemClock
from indugestor_hmi.domain import AccessMode, DataType, TagConfig
from indugestor_hmi.drivers import write_problem
from indugestor_hmi.drivers.base import WriteRejected, unscale
from indugestor_hmi.drivers.modbus import ModbusTcpDriver, encode, parse_address
from indugestor_hmi.drivers.opcua import OpcUaDriver
from indugestor_hmi.drivers.simulator import Scenario, SimulatorDriver
from indugestor_hmi.simservers import ModbusSimServer, OpcUaSimServer


def tag(code, address, data_type=DataType.FLOAT, **extra):
    return TagConfig(
        code, "DEV", code, code, address, data_type, access=AccessMode.READ_WRITE, **extra
    )


def test_escala_inversa_y_codificacion():
    scaled = tag("T", "hr:1:int16", DataType.INT, scale=Decimal("0.1"), offset=Decimal(5))
    assert unscale(25, scaled) == 200  # (25 - 5) / 0.1
    with pytest.raises(ValueError):
        unscale(25.05, scaled)  # 200.5 no cabe en un entero
    with pytest.raises(ValueError):
        unscale(True, scaled)
    assert unscale(True, tag("B", "co:1", DataType.BOOL)) is True
    for text in ("hr:0:int16", "hr:4:float32", "hr:6:float32:CDAB", "hr:8:float64"):
        address = parse_address(text)
        regs = encode(21.5 if "float" in text else -12, address, "big", "big")
        from indugestor_hmi.drivers.modbus import decode

        assert decode(regs, address, "big", "big") == (21.5 if "float" in text else -12)
    with pytest.raises(ValueError):
        encode(70000, parse_address("hr:0:int16"), "big", "big")
    assert write_problem("modbus_tcp", "ir:0:int16", "int")
    assert write_problem("modbus_tcp", "hr:0:int16", "int") is None
    assert write_problem("opcua", "ns=2;s=X", "string")


async def test_simulador_guarda_el_valor_y_simula_respuestas():
    clock = ManualClock()
    driver = SimulatorDriver({}, Scenario(), clock)
    await driver.connect()
    sp = tag("SP", "const(value=10)")
    await driver.write(sp, 42.0)
    assert (await driver.read_batch([sp]))[0].value == 42.0
    rejecting = SimulatorDriver({"write_behavior": "reject"}, Scenario(), clock)
    await rejecting.connect()
    with pytest.raises(WriteRejected):
        await rejecting.write(sp, 1.0)


@pytest.fixture
async def modbus():
    srv = await ModbusSimServer().start()
    yield srv
    await srv.stop()


async def test_modbus_escribe_bobina_y_registros_y_respeta_enclavamiento(modbus):
    driver = ModbusTcpDriver({"host": "127.0.0.1", "port": modbus.port}, ManualClock())
    await driver.connect()
    try:
        coil = tag("M", "co:3", DataType.BOOL)
        await driver.write(coil, True)
        sp = tag("SP", "hr:40:float32")
        await driver.write(sp, 55.25)
        speed = tag("V", "hr:50:int16", DataType.INT)
        await driver.write(speed, -300)
        values = {r.tag_id: r.value for r in await driver.read_batch([coil, sp, speed])}
        assert values == {"M": True, "SP": 55.25, "V": -300}
        assert modbus.writes == 3
        # El «PLC» conserva su enclavamiento: la orden llega y se rechaza con su motivo.
        with pytest.raises(WriteRejected, match="modbus_exception_4"):
            await driver.write(tag("X", "hr:900:int16", DataType.INT), 1)
        with pytest.raises(WriteRejected, match="address_not_writable"):
            await driver.write(tag("I", "ir:0:int16", DataType.INT), 1)
    finally:
        await driver.disconnect()


@pytest.fixture
async def opcua():
    srv = await OpcUaSimServer(tick_s=0.5).start()
    yield srv
    await srv.stop()


async def test_opcua_escribe_value_y_rechaza_nodos_de_solo_lectura(opcua):
    driver = OpcUaDriver({"endpoint": opcua.endpoint, "read_mode": "polling"}, SystemClock())
    await driver.connect()
    try:
        ns = opcua.ns
        sp = tag("SP", f"ns={ns};s=Linea1.Consigna")
        run = tag("RUN", f"ns={ns};s=Linea1.Marcha", DataType.BOOL)
        speed = tag("V", f"ns={ns};s=Linea1.Velocidad", DataType.INT)
        await driver.write(sp, 62.5)
        await driver.write(run, True)
        await driver.write(speed, 1500)
        values = {r.tag_id: r.value for r in await driver.read_batch([sp, run, speed])}
        assert values == {"SP": 62.5, "RUN": True, "V": 1500}
        with pytest.raises(WriteRejected, match="opcua_Bad"):
            await driver.write(tag("T", f"ns={ns};s=Linea1.Temperatura"), 30.0)
        with pytest.raises(WriteRejected):
            await driver.write(speed, 1.5)  # un entero no recibe decimales
    finally:
        await driver.disconnect()
