"""Driver Modbus TCP contra el servidor simulado local."""

import asyncio
import math

import pytest

from indugestor_hmi.clock import ManualClock
from indugestor_hmi.domain import DataType, DeviceError, TagConfig
from indugestor_hmi.drivers import check_address, validate_profile
from indugestor_hmi.drivers.modbus import (
    ModbusAddress,
    ModbusTcpDriver,
    decode,
    parse_address,
    plan_blocks,
)
from indugestor_hmi.simservers import (
    HR_DYNAMIC,
    HR_FLOAT32,
    HR_FLOAT32_BADC,
    HR_FLOAT32_CDAB,
    HR_FLOAT64,
    HR_INT16,
    HR_INT32,
    HR_NAN,
    HR_STRING,
    HR_UINT16,
    ModbusSimServer,
    words,
)


def tag(code, address, data_type=DataType.FLOAT, interval=1000):
    return TagConfig(code, "DEV", code, code, address, data_type, poll_interval_ms=interval)


@pytest.fixture
async def server():
    srv = await ModbusSimServer().start()
    yield srv
    await srv.stop()


def driver_for(server, **profile):
    return ModbusTcpDriver({"host": "127.0.0.1", "port": server.port, **profile}, ManualClock())


# Direcciones y perfil ----------------------------------------------------------------------


def test_direcciones_validas_y_normalizadas():
    assert check_address("modbus_tcp", "HR:10:Float32:cdab", "float") == (
        None,
        "hr:10:float32:CDAB",
    )
    assert parse_address("co:5") == ModbusAddress("co", 5, "bool", 1)
    assert parse_address("hr:7") == ModbusAddress("hr", 7, "int16", 1)
    assert parse_address("hr:200:string:8").registers == 8


@pytest.mark.parametrize(
    ("address", "data_type"),
    [
        ("xx:1", "float"),
        ("hr:-1", "float"),
        ("hr:70000", "float"),
        ("hr:1:float16", "float"),
        ("co:1:int16", "bool"),
        ("hr:1:bool", "bool"),
        ("hr:1:string", "string"),
        ("hr:1:string:61", "string"),
        ("hr:65535:float32", "float"),
        ("hr:1:float32", "int"),
        ("co:1", "float"),
        ("hr:1:int16:XYZW", "int"),
    ],
)
def test_direcciones_invalidas(address, data_type):
    error, normalized = check_address("modbus_tcp", address, data_type)
    assert error and normalized is None


def test_perfil_valida_equipo_puertos_y_ordenes():
    assert validate_profile("modbus_tcp", {"host": "10.0.0.5", "port": 502}) == []
    assert validate_profile("modbus_tcp", {"host": "plc-linea1.local"}) == []
    problems = validate_profile(
        "modbus_tcp",
        {"host": "tcp://x:502", "port": 0, "unit_id": 300, "byte_order": "middle", "foo": 1},
    )
    assert len(problems) == 5


# Decodificación y orden de bytes ----------------------------------------------------------


@pytest.mark.parametrize("order", ["ABCD", "BADC", "CDAB", "DCBA"])
def test_decodifica_float_en_los_cuatro_ordenes(order):
    regs = words("f", 21.5, order)
    address = parse_address(f"hr:0:float32:{order}")
    assert decode(regs, address, "big", "big") == 21.5
    # El orden del equipo aplica cuando el tag no lo anula.
    byte, word = {
        "ABCD": ("big", "big"),
        "BADC": ("little", "big"),
        "CDAB": ("big", "little"),
        "DCBA": ("little", "little"),
    }[order]
    assert decode(regs, parse_address("hr:0:float32"), byte, word) == 21.5


def test_orden_equivocado_da_otro_valor_y_nan_es_invalido():
    regs = words("f", 21.5, "CDAB")
    assert decode(regs, parse_address("hr:0:float32"), "big", "big") != 21.5
    with pytest.raises(ValueError, match="invalid_value"):
        decode(words("f", float("nan")), parse_address("hr:0:float32"), "big", "big")


# Planificación de bloques -----------------------------------------------------------------


def test_agrupa_contiguas_respeta_hueco_y_limite():
    items = [
        (tag(f"T{i}", f"hr:{i * 2}:float32"), parse_address(f"hr:{i * 2}:float32"))
        for i in range(100)
    ]
    blocks = plan_blocks(items, max_gap=10)
    # 200 registros seguidos: dos peticiones de hasta 125 registros.
    assert [b.count for b in blocks] == [124, 76]
    assert all(b.count <= 125 for b in blocks)
    # Con hueco mayor que el permitido, se separan.
    far = [
        (tag("A", "hr:0"), parse_address("hr:0")),
        (tag("B", "hr:20"), parse_address("hr:20")),
        (tag("C", "co:0", DataType.BOOL), parse_address("co:0")),
    ]
    assert len(plan_blocks(far, max_gap=10)) == 3
    assert len(plan_blocks(far, max_gap=19)) == 2


def test_bits_hasta_2000_por_peticion():
    items = [
        (tag(f"B{i}", f"co:{i}", DataType.BOOL), parse_address(f"co:{i}")) for i in range(2500)
    ]
    assert [b.count for b in plan_blocks(items, max_gap=0)] == [2000, 500]


# Contra el servidor simulado --------------------------------------------------------------


async def test_lee_todos_los_tipos(server):
    driver = driver_for(server)
    await driver.connect()
    tags = [
        tag("I16", f"hr:{HR_INT16}:int16", DataType.INT),
        tag("U16", f"hr:{HR_UINT16}:uint16", DataType.INT),
        tag("I32", f"hr:{HR_INT32}:int32", DataType.INT),
        tag("F32", f"hr:{HR_FLOAT32}:float32"),
        tag("F32W", f"hr:{HR_FLOAT32_CDAB}:float32:CDAB"),
        tag("F32B", f"hr:{HR_FLOAT32_BADC}:float32:BADC"),
        tag("F64", f"hr:{HR_FLOAT64}:float64"),
        tag("TXT", f"hr:{HR_STRING}:string:4", DataType.STRING),
        tag("NAN", f"hr:{HR_NAN}:float32"),
        tag("IR", "ir:0", DataType.INT),
        tag("CO0", "co:0", DataType.BOOL),
        tag("CO1", "co:1", DataType.BOOL),
        tag("DI3", "di:3", DataType.BOOL),
    ]
    values = {r.tag_id: (r.value, r.error) for r in await driver.read_batch(tags)}
    assert values["I16"] == (-1234, None)
    assert values["U16"] == (54321, None)
    assert values["I32"] == (-123456, None)
    assert values["F32"] == (21.5, None)
    assert values["F32W"] == (21.5, None)
    assert values["F32B"] == (21.5, None)
    assert values["F64"][0] == pytest.approx(math.pi)
    assert values["TXT"] == ("LOTE-01", None)
    assert values["NAN"] == (None, "invalid_value")
    assert values["IR"] == (777, None)
    assert values["CO0"] == (True, None) and values["CO1"] == (False, None)
    assert values["DI3"] == (True, None)
    await driver.disconnect()


async def test_lecturas_agrupadas_reducen_peticiones(server):
    driver = driver_for(server)
    await driver.connect()
    tags = [tag(f"D{i}", f"hr:{HR_DYNAMIC + i}", DataType.INT) for i in range(500)]
    before = server.requests
    results = await driver.read_batch(tags)
    assert len(results) == 500 and all(r.error is None for r in results)
    # 500 registros seguidos caben en 4 peticiones de hasta 125.
    assert server.requests - before == 4
    assert driver.health()["plan"] == {"tags": 500, "requests": 4}
    # Sin agrupar (hueco 0 y 1 registro por petición) serían 500.
    single = driver_for(server, max_registers=1, max_gap=0)
    await single.connect()
    before = server.requests
    await single.read_batch(tags[:50])
    assert server.requests - before == 50
    await driver.disconnect()
    await single.disconnect()


async def test_direccion_fuera_del_mapa_da_error_por_tag_sin_tumbar_el_resto(server):
    driver = driver_for(server)
    await driver.connect()
    results = await driver.read_batch(
        [tag("OK", "hr:0:int16", DataType.INT), tag("FUERA", "hr:9999:float32")]
    )
    by_id = {r.tag_id: r for r in results}
    assert by_id["OK"].value == -1234
    assert by_id["FUERA"].error == "modbus_exception_2"
    await driver.disconnect()


async def test_equipo_apagado_timeout_y_respuesta_invalida(server):
    # Apagado: no conecta.
    port = server.port
    await server.stop()
    off = ModbusTcpDriver({"host": "127.0.0.1", "port": port}, ManualClock())
    with pytest.raises(DeviceError, match="connect_failed"):
        await off.connect()
    # Lento: se agota el tiempo de la petición.
    slow = await ModbusSimServer(delay_s=1.0).start()
    driver = driver_for(slow, timeout_ms=200)
    await driver.connect()
    with pytest.raises(DeviceError):
        await driver.read_batch([tag("A", "hr:0", DataType.INT)])
    await driver.disconnect()
    await slow.stop()
    # Respuesta inválida: el driver no entrega un valor inventado.
    bad = await ModbusSimServer(garbage=True).start()
    driver = driver_for(bad, timeout_ms=300)
    await driver.connect()
    try:
        results = await driver.read_batch([tag("A", "hr:0:float32")])
    except DeviceError:
        pass
    else:
        assert all(r.value is None for r in results)
    await driver.disconnect()
    await bad.stop()


async def test_reconecta_cuando_el_servidor_vuelve():
    srv = await ModbusSimServer().start()
    port = srv.port
    driver = ModbusTcpDriver({"host": "127.0.0.1", "port": port, "timeout_ms": 300}, ManualClock())
    await driver.connect()
    await srv.stop()
    await asyncio.sleep(0.05)
    with pytest.raises(DeviceError):
        await driver.read_batch([tag("A", "hr:0", DataType.INT)])
    srv = await ModbusSimServer(port=port).start()
    await driver.connect()
    assert (await driver.read_batch([tag("A", "hr:0", DataType.INT)]))[0].value == -1234
    await driver.disconnect()
    await srv.stop()
