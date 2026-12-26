"""Motor de alarmas: alta, baja, digital, retardo, histéresis, oscilación y calidad mala."""

from __future__ import annotations

from decimal import Decimal

from indugestor_hmi.alarms import AlarmEngine, AlarmRule, condition
from indugestor_hmi.clock import ManualClock


def rule(kind="high", threshold="80", hysteresis="5", delay_s=0, rule_id="r1", tag="t1"):
    value = (threshold == "true") if kind == "digital" else Decimal(threshold)
    return AlarmRule(
        id=rule_id,
        code=rule_id.upper(),
        tag_id=tag,
        kind=kind,
        threshold=value,
        hysteresis=Decimal(hysteresis),
        delay_s=delay_s,
        severity="high",
        message="Nivel alto",
    )


def engine_with(*rules) -> tuple[AlarmEngine, ManualClock]:
    clock = ManualClock()
    engine = AlarmEngine(clock)
    engine.configure(list(rules), {"t1": "T-001", "t2": "T-002"}, {})
    return engine, clock


def kinds(engine) -> list[tuple[str, str]]:
    return [(event[3], event[4]) for event in engine.drain()]


def test_alta_con_histeresis_no_oscila():
    engine, _ = engine_with(rule())
    for value in (79, 81, 78, 81, 76, 74.9, 81):
        engine.evaluate("t1", value, "good")
    # Activa en 81; 78 y 76 siguen dentro de la histéresis (80 - 5); 74.9 normaliza.
    assert kinds(engine) == [
        ("activated", "active_unack"),
        ("returned", "returned_unack"),
        ("activated", "active_unack"),
    ]


def test_baja_y_digital():
    assert condition(rule("low", "10", "2"), 9, active=False) is True
    assert condition(rule("low", "10", "2"), 11, active=True) is True
    assert condition(rule("low", "10", "2"), 12, active=True) is False
    digital = rule("digital", "true", "0")
    assert condition(digital, True, active=False) is True
    assert condition(digital, False, active=True) is False
    assert condition(digital, 1, active=False) is None  # un entero no es un sí/no
    assert condition(rule(), "texto", active=False) is None
    assert condition(rule(), True, active=False) is None


def test_retardo_exige_condicion_sostenida():
    engine, clock = engine_with(rule(delay_s=5))
    engine.evaluate("t1", 90, "good")
    clock._elapsed += 3
    engine.evaluate("t1", 70, "good")  # se cae antes de cumplir el retardo: no activa
    engine.evaluate("t1", 90, "good")
    clock._elapsed += 4
    engine.evaluate("t1", 91, "good")
    assert kinds(engine) == []
    clock._elapsed += 1.5
    engine.tick()  # el retardo vence aunque no llegue una lectura nueva
    assert kinds(engine) == [("activated", "active_unack")]


def test_reconocer_y_volver_son_eventos_distintos():
    engine, _ = engine_with(rule())
    engine.evaluate("t1", 90, "good")
    event = engine.acknowledge("r1", "jefe", "Revisado en campo")
    assert event[3:5] == ("acknowledged", "active_ack")
    assert event[8:10] == ("jefe", "Revisado en campo")
    assert engine.acknowledge("r1", "jefe", "otra vez") is None
    engine.evaluate("t1", 10, "good")
    assert kinds(engine)[-1] == ("returned", "normal")
    # Vuelve sin reconocer: queda pendiente hasta que alguien la reconoce.
    engine.evaluate("t1", 90, "good")
    engine.evaluate("t1", 10, "good")
    assert engine.states["r1"].state == "returned_unack"
    assert engine.acknowledge("r1", "jefe", "Ya normal")[4] == "normal"


def test_calidad_mala_no_evalua():
    engine, _ = engine_with(rule())
    engine.evaluate("t1", 90, "good")
    engine.drain()
    engine.evaluate("t1", 10, "bad")
    assert engine.states["r1"].state == "active_unack"  # no normaliza con un dato malo
    assert engine.states["r1"].evaluable is False
    assert engine.summary()["not_evaluable"] == 1
    assert engine.snapshot()[0]["evaluable"] is False
    engine.evaluate("t1", 10, "good")
    assert kinds(engine) == [("returned", "returned_unack")]
    assert engine.states["r1"].evaluable is True


def test_estado_se_restaura_del_ultimo_evento_y_tags_sin_reglas_son_baratos():
    clock = ManualClock()
    engine = AlarmEngine(clock)
    engine.configure(
        [rule()], {"t1": "T-001"}, {"r1": {"state_after": "active_ack", "at": "2027-01-01"}}
    )
    assert engine.states["r1"].state == "active_ack"
    engine.evaluate("t2", 1000, "good")  # sin reglas: no hace nada
    assert engine.drain() == []
    deshabilitada = rule(rule_id="r2")
    deshabilitada.enabled = False
    engine.configure([rule(), deshabilitada], {"t1": "T-001"}, {})
    assert set(engine.states) == {"r1"}
