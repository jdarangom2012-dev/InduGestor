import math
from datetime import timedelta

import pytest

from indugestor_hmi.clock import ManualClock
from indugestor_hmi.domain import DataType, DeviceError, TagConfig
from indugestor_hmi.drivers.simulator import (
    AddressError,
    Fault,
    Scenario,
    SimulatorDriver,
    evaluate,
    parse_address,
    preview,
)


def at(address: str, t: float, seed: int = 0, code: str = "T") -> float:
    return evaluate(parse_address(address), t, seed, code)


def test_patrones_basicos():
    assert at("const(value=5)", 999) == 5
    assert at("ramp(min=0, max=100, period=10)", 0) == 0
    assert at("ramp(min=0, max=100, period=10)", 5) == 50
    assert at("ramp(min=0, max=100, period=10)", 12.5) == 25
    assert math.isclose(at("sine(offset=50, amplitude=10, period=40)", 10), 60)
    assert math.isclose(at("sine(offset=50, amplitude=10, period=40, phase=90)", 0), 60)
    assert at("pulse(low=0, high=1, period=10, width=3)", 2.9) == 1
    assert at("pulse(low=0, high=1, period=10, width=3)", 3) == 0
    assert at("pulse(low=0, high=1, period=10, width=3)", 11) == 1


def test_aleatorio_acotado_y_determinista():
    values = [at("random(min=10, max=20, step=1)", t, seed=7, code="A") for t in range(200)]
    assert all(10 <= v <= 20 for v in values)
    assert len(set(values)) > 50
    again = [at("random(min=10, max=20, step=1)", t, seed=7, code="A") for t in range(200)]
    assert values == again
    other_seed = [at("random(min=10, max=20, step=1)", t, seed=8, code="A") for t in range(200)]
    assert values != other_seed
    # Dentro del mismo paso el valor no cambia, aunque se lea varias veces.
    assert at("random(min=0, max=1, step=5)", 1, 3) == at("random(min=0, max=1, step=5)", 4.9, 3)


def test_patron_de_falla():
    address = "fault(every=10, duration=2, value=3)"
    with pytest.raises(LookupError):
        at(address, 1)
    assert at(address, 2) == 3
    with pytest.raises(LookupError):
        at(address, 21.5)


@pytest.mark.parametrize(
    "address",
    [
        "",
        "plc(db=1)",
        "const(valor=1)",
        "ramp(min=5, max=1)",
        "sine(period=0)",
        "pulse(period=5, width=6)",
        "fault(every=5, duration=6)",
        "const(value=abc)",
        "const(value=inf)",
    ],
)
def test_direcciones_no_validas(address):
    with pytest.raises(AddressError):
        parse_address(address)


def test_ventanas_de_falla_del_escenario():
    fault = Fault(target="device", start=10, duration=5, every=60)
    assert not fault.active(9.9)
    assert fault.active(10)
    assert not fault.active(15)
    assert fault.active(72)
    once = Fault(target="T1", start=0, duration=3)
    assert once.active(2.9) and not once.active(3) and not once.active(61)


def tag(code: str, address: str) -> TagConfig:
    return TagConfig(code, "dev", code, code, address, DataType.FLOAT)


async def test_driver_respeta_semilla_reloj_y_fallas():
    clock = ManualClock()
    scenario = Scenario(
        seed=1,
        epoch=clock.now(),
        faults=(Fault("device", 10, 5), Fault("B", 0, 2)),
    )
    driver = SimulatorDriver({}, scenario, clock)
    await driver.connect()
    tags = [tag("A", "ramp(min=0, max=10, period=10)"), tag("B", "const(value=1)")]
    first = await driver.read_batch(tags)
    assert first[0].value == 0 and first[1].error == "simulated_fault"
    clock._elapsed = 4
    second = await driver.read_batch(tags)
    assert second[0].value == 4 and second[1].value == 1
    clock._elapsed = 11
    with pytest.raises(DeviceError):
        await driver.read_batch(tags)
    with pytest.raises(DeviceError):
        await driver.connect()
    clock._elapsed = 16
    await driver.connect()
    assert (await driver.read_batch(tags))[0].value == 6


async def test_latencia_usa_el_reloj_controlable():
    clock = ManualClock()
    driver = SimulatorDriver({"latency_ms": 500}, Scenario(epoch=clock.now()), clock)
    await driver.connect()
    import asyncio

    task = asyncio.ensure_future(driver.read_batch([tag("A", "const(value=1)")]))
    await clock.settle()
    assert not task.done()
    await clock.advance(0.5)
    assert (await task)[0].value == 1


def test_vista_previa():
    scenario = Scenario(seed=0, faults=(Fault("device", 2, 1),))
    points = preview("ramp(min=0, max=10, period=10)", scenario, "T", 0, 1, 4)
    assert [p["value"] for p in points] == [0, 1, None, 3]
    assert points[2]["error"] == "simulated_fault"


def test_epoca_del_escenario():
    clock = ManualClock()
    driver = SimulatorDriver({}, Scenario(epoch=clock.now() - timedelta(seconds=5)), clock)
    assert driver._t() == 5
