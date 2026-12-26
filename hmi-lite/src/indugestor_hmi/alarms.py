"""Evaluación de alarmas en memoria (decisión 7 del Sprint 13).

Cada regla vigila un tag. Alta y baja comparan contra un umbral con histéresis; digital compara
con un valor sí/no. El retardo exige que la condición se mantenga antes de activar. Estados:
``normal``, ``active_unack``, ``active_ack`` y ``returned_unack``. Reconocer no borra la alarma;
volver a la normalidad es un evento aparte. Con calidad mala la regla no se evalúa.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from .store import iso

KINDS = ("high", "low", "digital")
SEVERITIES = ("critical", "high", "medium", "low")
SEVERITY_RANK = {name: rank for rank, name in enumerate(SEVERITIES)}
STATES = ("normal", "active_unack", "active_ack", "returned_unack")
MAX_RULES = 2000
RETENTION_DAYS = 90
EVALUABLE = frozenset({"good", "uncertain"})


@dataclass
class AlarmRule:
    id: str
    code: str
    tag_id: str
    kind: str
    threshold: Decimal | bool
    hysteresis: Decimal
    delay_s: int
    severity: str
    message: str
    enabled: bool = True


@dataclass
class AlarmState:
    rule: AlarmRule
    tag_code: str
    state: str = "normal"
    since: str | None = None
    value: Any = None
    evaluable: bool = True
    pending_since: float | None = None
    last_change: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def active(self) -> bool:
        return self.state in ("active_unack", "active_ack")

    @property
    def unacknowledged(self) -> bool:
        return self.state in ("active_unack", "returned_unack")


def rule_from_row(row: dict[str, Any]) -> AlarmRule:
    threshold: Decimal | bool
    if row["kind"] == "digital":
        threshold = row["threshold"] == "true"
    else:
        threshold = Decimal(row["threshold"])
    return AlarmRule(
        id=row["id"],
        code=row["code"],
        tag_id=row["tag_id"],
        kind=row["kind"],
        threshold=threshold,
        hysteresis=Decimal(row["hysteresis"]),
        delay_s=int(row["delay_s"]),
        severity=row["severity"],
        message=row["message"],
        enabled=bool(row["enabled"]),
    )


def _number(value: Any) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, int | float | Decimal):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:  # pragma: no cover - ya filtrado arriba
        return None


def condition(rule: AlarmRule, value: Any, active: bool) -> bool | None:
    """¿Se cumple la condición de alarma? ``None`` si el valor no sirve para esta regla.

    La histéresis solo actúa para salir: una alarma alta activa sigue activa hasta que el valor
    baja del umbral menos la histéresis, y así no se activa y normaliza a cada oscilación.
    """
    if rule.kind == "digital":
        if not isinstance(value, bool):
            return None
        return value is rule.threshold
    number = _number(value)
    if number is None:
        return None
    threshold = rule.threshold
    assert isinstance(threshold, Decimal)
    if rule.kind == "high":
        return number > threshold - rule.hysteresis if active else number > threshold
    return number < threshold + rule.hysteresis if active else number < threshold


class AlarmEngine:
    """Estados de todas las reglas; produce eventos para guardar en lote."""

    def __init__(self, clock) -> None:
        self.clock = clock
        self.states: dict[str, AlarmState] = {}
        self.by_tag: dict[str, list[AlarmState]] = {}
        self.events: list[tuple] = []
        self.version = 0

    def configure(
        self, rules: list[AlarmRule], tag_codes: dict[str, str], restored: dict[str, dict]
    ) -> None:
        """Carga reglas conservando el estado en memoria, o el último evento guardado."""
        previous = self.states
        self.states = {}
        self.by_tag = {}
        for rule in rules:
            if not rule.enabled:
                continue
            state = previous.get(rule.id)
            if state is None:
                state = AlarmState(rule=rule, tag_code=tag_codes.get(rule.tag_id, ""))
                last = restored.get(rule.id)
                if last is not None:
                    state.state = last["state_after"]
                    state.since = last["at"]
                    state.last_change = last["at"]
            else:
                state.rule = rule
                state.tag_code = tag_codes.get(rule.tag_id, state.tag_code)
                state.pending_since = None
            self.states[rule.id] = state
            self.by_tag.setdefault(rule.tag_id, []).append(state)
        self.version += 1

    def _emit(
        self, state: AlarmState, kind: str, actor: str | None = None, comment: str | None = None
    ) -> tuple:
        stamp = iso(self.clock.now())
        state.last_change = stamp
        if kind == "activated":
            state.since = stamp
        rule = state.rule
        row = (
            rule.id,
            rule.code,
            state.tag_code,
            kind,
            state.state,
            rule.severity,
            rule.message,
            json.dumps(state.value) if state.value is not None else None,
            actor,
            comment,
            stamp,
        )
        self.version += 1
        return row

    def evaluate(self, tag_id: str, value: Any, quality: str) -> None:
        """Se llama con cada lectura del tag; barato si el tag no tiene reglas."""
        states = self.by_tag.get(tag_id)
        if not states:
            return
        mono = self.clock.monotonic()
        for state in states:
            state.value = value
            if quality not in EVALUABLE:
                # Sin dato confiable: no activa ni normaliza; la consola lo indica.
                if state.evaluable:
                    state.evaluable = False
                    self.version += 1
                state.pending_since = None
                continue
            if not state.evaluable:
                state.evaluable = True
                self.version += 1
            met = condition(state.rule, value, state.active)
            if met is None:
                continue
            if met and not state.active:
                if state.pending_since is None:
                    state.pending_since = mono
                if mono - state.pending_since >= state.rule.delay_s:
                    state.pending_since = None
                    state.state = "active_unack"
                    self.events.append(self._emit(state, "activated"))
            elif not met:
                state.pending_since = None
                if state.active:
                    state.state = "returned_unack" if state.state == "active_unack" else "normal"
                    self.events.append(self._emit(state, "returned"))

    def tick(self) -> None:
        """Activa las alarmas cuyo retardo venció aunque el tag no se haya vuelto a leer."""
        mono = self.clock.monotonic()
        for state in self.states.values():
            if (
                state.pending_since is not None
                and not state.active
                and mono - state.pending_since >= state.rule.delay_s
            ):
                state.pending_since = None
                state.state = "active_unack"
                self.events.append(self._emit(state, "activated"))

    def acknowledge(self, rule_id: str, actor: str, comment: str) -> tuple | None:
        """Devuelve el evento a guardar, o ``None`` si no hay nada que reconocer."""
        state = self.states.get(rule_id)
        if state is None or not state.unacknowledged:
            return None
        state.state = "active_ack" if state.state == "active_unack" else "normal"
        return self._emit(state, "acknowledged", actor=actor, comment=comment)

    def drain(self) -> list[tuple]:
        events, self.events = self.events, []
        return events

    def summary(self) -> dict[str, int]:
        result = {"active": 0, "unacknowledged": 0, "not_evaluable": 0}
        for state in self.states.values():
            result["active"] += state.active
            result["unacknowledged"] += state.unacknowledged
            result["not_evaluable"] += not state.evaluable
        return result

    def snapshot(self, tag_ids: set[str] | None = None) -> list[dict[str, Any]]:
        """Alarmas que no están en normal (o sin dato), de la más grave a la más reciente."""
        items = []
        for state in self.states.values():
            if state.state == "normal" and state.evaluable:
                continue
            if tag_ids is not None and state.rule.tag_id not in tag_ids:
                continue
            items.append(state_out(state))
        items.sort(key=lambda item: (SEVERITY_RANK[item["severity"]], item["since"] or ""))
        return items


def state_out(state: AlarmState) -> dict[str, Any]:
    rule = state.rule
    return {
        "rule_id": rule.id,
        "rule_code": rule.code,
        "tag_id": rule.tag_id,
        "tag_code": state.tag_code,
        "kind": rule.kind,
        "severity": rule.severity,
        "message": rule.message,
        "state": state.state,
        "evaluable": state.evaluable,
        "since": state.since,
        "last_change": state.last_change,
        "value": state.value,
    }
