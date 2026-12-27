"""Motor OEE ``oee-v1`` (decisiones 5, 6 y 7 del Sprint 10).

Para una línea y un periodo [inicio, fin):

- Planificado = turnos del calendario − descansos − paros con causa planificada.
- Marcha = planificado − paros no planificados (incluye los paros sin clasificar).
- Disponibilidad = marcha ÷ planificado.
- Rendimiento = tiempo ideal ÷ marcha, donde tiempo ideal = Σ cantidad total ÷ velocidad ideal.
- Calidad = buena ÷ total, de las declaraciones de las ejecuciones (el reproceso no es bueno).
- OEE = D × R × C. Una división por cero da N/A (``None``), nunca 0 ni 100 %.

Los paros se unen antes de restarlos: dos paros que se solapan (de fuentes distintas) no se cuentan
dos veces. Un paro abierto cuenta hasta «ahora» y el resultado queda provisional. Las declaraciones
se atribuyen a la hora en que se registraron; una corrección, a la hora de la declaración que
corrige. La planta suma tiempos y cantidades de sus líneas: no promedia porcentajes.
"""

import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from zoneinfo import ZoneInfo

from django.db.models import Case, IntegerField, Min, Q, Sum, Value, When
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.catalog.conversion import from_base, to_base
from apps.catalog.models import UnitOfMeasure
from apps.downtime.calendar import CalendarState, calendar_state, windows
from apps.downtime.models import DowntimeEvent, DowntimeReason
from apps.execution.models import ProductionDeclaration
from apps.organization.models import Plant, ProductionLine

from .models import FORMULA_VERSION, Granularity, IdealRate

Interval = tuple[datetime, datetime]
RATIO = Decimal("0.000001")
FORMULA = {
    "version": FORMULA_VERSION,
    "planned": "turnos − descansos − paros planificados",
    "run": "planificado − paros no planificados",
    "availability": "marcha ÷ planificado",
    "performance": "(cantidad total ÷ velocidad ideal) ÷ marcha",
    "quality": "buena ÷ total",
    "oee": "disponibilidad × rendimiento × calidad",
}


# --- Aritmética de intervalos ---------------------------------------------------------------------


def union(intervals: Iterable[Interval]) -> list[Interval]:
    merged: list[Interval] = []
    for start, end in sorted(i for i in intervals if i[1] > i[0]):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def intersect(a: list[Interval], b: list[Interval]) -> list[Interval]:
    result: list[Interval] = []
    i = j = 0
    while i < len(a) and j < len(b):
        start, end = max(a[i][0], b[j][0]), min(a[i][1], b[j][1])
        if start < end:
            result.append((start, end))
        if a[i][1] < b[j][1]:
            i += 1
        else:
            j += 1
    return result


def subtract(a: list[Interval], b: list[Interval]) -> list[Interval]:
    result: list[Interval] = []
    for start, end in a:
        current = start
        for b_start, b_end in b:
            if b_end <= current or b_start >= end:
                continue
            if b_start > current:
                result.append((current, b_start))
            current = max(current, b_end)
        if current < end:
            result.append((current, end))
    return result


def total(intervals: Iterable[Interval]) -> int:
    return int(
        sum(
            (end.astimezone(UTC) - start.astimezone(UTC)).total_seconds()
            for start, end in intervals
        )
    )


def ratio(numerator: Decimal, denominator: Decimal) -> Decimal | None:
    if denominator <= 0:
        return None
    return (numerator / denominator).quantize(RATIO, rounding=ROUND_HALF_UP)


# --- Resultado ------------------------------------------------------------------------------------


@dataclass
class Result:
    planned_seconds: int = 0
    run_seconds: int = 0
    unplanned_seconds: int = 0
    planned_stop_seconds: int = 0
    scheduled_seconds: int = 0
    ideal_seconds: Decimal = Decimal(0)
    total_qty: Decimal = Decimal(0)
    good_qty: Decimal = Decimal(0)
    rejected_qty: Decimal = Decimal(0)
    rework_qty: Decimal = Decimal(0)
    provisional: bool = False
    missing_rates: list[str] = field(default_factory=list)
    inputs: dict[str, Any] = field(default_factory=dict)

    def add(self, other: Result) -> None:
        for name in (
            "planned_seconds",
            "run_seconds",
            "unplanned_seconds",
            "planned_stop_seconds",
            "scheduled_seconds",
            "ideal_seconds",
            "total_qty",
            "good_qty",
            "rejected_qty",
            "rework_qty",
        ):
            setattr(self, name, getattr(self, name) + getattr(other, name))
        self.provisional = self.provisional or other.provisional
        self.missing_rates.extend(other.missing_rates)

    @property
    def availability(self) -> Decimal | None:
        return ratio(Decimal(self.run_seconds), Decimal(self.planned_seconds))

    @property
    def performance(self) -> Decimal | None:
        if self.missing_rates or self.total_qty <= 0:
            return None
        return ratio(self.ideal_seconds, Decimal(self.run_seconds))

    @property
    def quality(self) -> Decimal | None:
        return ratio(self.good_qty, self.total_qty)

    @property
    def oee(self) -> Decimal | None:
        parts = (self.availability, self.performance, self.quality)
        if any(p is None for p in parts):
            return None
        value = parts[0] * parts[1] * parts[2]  # type: ignore[operator]
        return value.quantize(RATIO, rounding=ROUND_HALF_UP)

    def figures(self) -> dict[str, Any]:
        performance = self.performance
        return {
            "planned_seconds": self.planned_seconds,
            "run_seconds": self.run_seconds,
            "unplanned_seconds": self.unplanned_seconds,
            "planned_stop_seconds": self.planned_stop_seconds,
            "scheduled_seconds": self.scheduled_seconds,
            "ideal_seconds": fixed(self.ideal_seconds, 3),
            "total_qty": fixed(self.total_qty),
            "good_qty": fixed(self.good_qty),
            "rejected_qty": fixed(self.rejected_qty),
            "rework_qty": fixed(self.rework_qty),
            "availability": fixed(self.availability),
            "performance": fixed(performance),
            "performance_over_100": performance is not None and performance > 1,
            "quality": fixed(self.quality),
            "oee": fixed(self.oee),
            "provisional": self.provisional,
            "missing_rates": sorted(set(self.missing_rates)),
        }


def fixed(value: Decimal | None, places: int = 6) -> str | None:
    if value is None:
        return None
    return str(value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))


def digest(inputs: dict[str, Any]) -> str:
    canonical = json.dumps(inputs, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


# --- Cálculo por línea ----------------------------------------------------------------------------


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat()


def _rate_for(
    line: ProductionLine, product_id: Any, at: datetime, rates: list[IdealRate]
) -> IdealRate | None:
    for rate in rates:
        if (
            rate.product_id == product_id
            and rate.effective_from <= at
            and (rate.effective_to is None or at < rate.effective_to)
        ):
            return rate
    return None


def _in_unit(qty: Decimal, source: UnitOfMeasure, target: UnitOfMeasure) -> Decimal | None:
    if source.pk == target.pk:
        return qty
    if source.dimension_id != target.dimension_id or source.offset or target.offset:
        return None
    return from_base(to_base(qty, source), target)


def _nominal(line: ProductionLine, uom: UnitOfMeasure) -> Decimal | None:
    """Respaldo de la decisión 6: capacidad nominal (por hora) si su unidad es la de la orden."""
    if line.nominal_capacity is None:
        return None
    unit = line.capacity_unit.strip().lower().removesuffix("/h").strip()
    return line.nominal_capacity if unit == uom.code.lower() else None


def line_result(
    line: ProductionLine,
    start: datetime,
    end: datetime,
    *,
    plant: Plant,
    state: CalendarState,
    now: datetime | None = None,
    detail: bool = True,
) -> Result:
    """Resultado de una línea en [start, end).

    Con ``detail=False`` (tableros del Sprint 16) las cantidades y el tiempo ideal se suman en
    PostgreSQL por producto, unidad y tramo de velocidad vigente, en vez de recorrer cada
    declaración: las cifras son las mismas (el tiempo ideal es lineal en la cantidad), pero las
    entradas no listan las declaraciones, así que ese modo no sirve para guardar snapshots.
    """
    now = now or timezone.now()
    start, end = start.astimezone(UTC), end.astimezone(UTC)
    result = Result()
    plan_windows = windows(plant, start, end, state)
    scheduled = union((w.start, w.end) for w in plan_windows)
    breaks = union(b for w in plan_windows for b in w.breaks)
    available = subtract(scheduled, breaks)

    events = list(
        DowntimeEvent.objects.filter(line=line, superseded_by__isnull=True, started_at__lt=end)
        .filter(Q(ended_at__isnull=True) | Q(ended_at__gt=start))
        .order_by("started_at")
    )
    reasons = {
        r.pk: r
        for r in DowntimeReason.objects.filter(pk__in={e.reason_id for e in events if e.reason_id})
    }
    planned_stops: list[Interval] = []
    unplanned_stops: list[Interval] = []
    event_inputs = []
    for event in events:
        stop_end = event.ended_at
        if stop_end is None:
            stop_end = min(now, end)
            result.provisional = True
        interval = (max(event.started_at, start), min(stop_end, end))
        reason = reasons.get(event.reason_id) if event.reason_id else None
        planned = bool(reason and reason.planned)
        (planned_stops if planned else unplanned_stops).append(interval)
        event_inputs.append(
            {
                "id": str(event.pk),
                "source": event.source,
                "reason": reason.code if reason else None,
                "planned": planned,
                "start": _iso(event.started_at),
                "end": _iso(event.ended_at) if event.ended_at else None,
            }
        )
    planned_stop_time = intersect(union(planned_stops), available)
    planned_time = subtract(available, planned_stop_time)
    unplanned_time = intersect(union(unplanned_stops), planned_time)
    result.scheduled_seconds = total(available)
    result.planned_stop_seconds = total(planned_stop_time)
    result.planned_seconds = total(planned_time)
    result.unplanned_seconds = total(unplanned_time)
    result.run_seconds = result.planned_seconds - result.unplanned_seconds
    if end > now and any(w.end > now for w in plan_windows):
        result.provisional = True

    in_range = ProductionDeclaration.objects.filter(run__line=line).filter(
        Q(corrects__isnull=True, created_at__gte=start, created_at__lt=end)
        | Q(corrects__created_at__gte=start, corrects__created_at__lt=end)
    )
    rates = list(
        IdealRate.objects.filter(line=line)
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gt=start))
        .select_related("uom")
    )
    units = {u.pk: u for u in UnitOfMeasure.objects.filter(pk__in={r.uom_id for r in rates})}
    declaration_inputs: list[dict[str, Any]] = []
    if not detail:
        _summarize_declarations(result, line, in_range, rates, units)
        declarations: list[ProductionDeclaration] = []
    else:
        declarations = list(
            in_range.select_related("run__order", "uom", "corrects").order_by("created_at")
        )
    for declaration in declarations:
        at = declaration.corrects.created_at if declaration.corrects else declaration.created_at
        qty = declaration.good_qty + declaration.rejected_qty + declaration.rework_qty
        result.total_qty += qty
        result.good_qty += declaration.good_qty
        result.rejected_qty += declaration.rejected_qty
        result.rework_qty += declaration.rework_qty
        product_id = declaration.run.order.product_id
        rate = _rate_for(line, product_id, at, rates)
        per_hour: Decimal | None = None
        source = None
        converted: Decimal | None = None
        if rate is not None:
            converted = _in_unit(qty, declaration.uom, units[rate.uom_id])
            per_hour, source = rate.rate_per_hour, f"rate:{rate.pk}"
        if per_hour is None or converted is None:
            nominal = _nominal(line, declaration.uom)
            if nominal is not None:
                per_hour, source, converted = nominal, "nominal_capacity", qty
        if per_hour is None or converted is None:
            result.missing_rates.append(str(product_id))
        else:
            result.ideal_seconds += converted / per_hour * 3600
        declaration_inputs.append(
            {
                "id": str(declaration.pk),
                "at": _iso(at),
                "good": str(declaration.good_qty),
                "rejected": str(declaration.rejected_qty),
                "rework": str(declaration.rework_qty),
                "uom": declaration.uom.code,
                "product": str(product_id),
                "rate_per_hour": str(per_hour) if per_hour is not None else None,
                "rate_source": source,
            }
        )
    result.inputs = {
        "line": str(line.pk),
        "line_code": line.code,
        "windows": [
            {
                "key": w.key,
                "start": _iso(w.start),
                "end": _iso(w.end),
                "breaks": [[_iso(b0), _iso(b1)] for b0, b1 in w.breaks],
            }
            for w in plan_windows
        ],
        "downtime": event_inputs,
        "declarations": declaration_inputs if detail else None,
    }
    return result


def _ideal(
    line: ProductionLine,
    qty: Decimal,
    uom: UnitOfMeasure,
    rate: IdealRate | None,
    units: dict[Any, UnitOfMeasure],
) -> Decimal | None:
    """Segundos ideales para ``qty`` (misma regla que el recorrido detallado)."""
    per_hour: Decimal | None = None
    converted: Decimal | None = None
    if rate is not None:
        converted = _in_unit(qty, uom, units[rate.uom_id])
        per_hour = rate.rate_per_hour
    if per_hour is None or converted is None:
        nominal = _nominal(line, uom)
        if nominal is not None:
            per_hour, converted = nominal, qty
    if per_hour is None or converted is None:
        return None
    return converted / per_hour * 3600


def _summarize_declarations(
    result: Result,
    line: ProductionLine,
    in_range: Any,
    rates: list[IdealRate],
    units: dict[Any, UnitOfMeasure],
) -> None:
    """Suma por producto, unidad y tramo entre cambios de velocidad (``detail=False``)."""
    bounds = sorted(
        {r.effective_from for r in rates} | {r.effective_to for r in rates if r.effective_to}
    )
    at = Coalesce("corrects__created_at", "created_at")
    bucket = Case(
        *[When(at__lt=bound, then=Value(i)) for i, bound in enumerate(bounds)],
        default=Value(len(bounds)),
        output_field=IntegerField(),
    )
    groups = (
        in_range.annotate(at=at)
        .annotate(bucket=bucket)
        .values("run__order__product_id", "uom_id", "bucket")
        .annotate(
            good=Sum("good_qty"),
            rejected=Sum("rejected_qty"),
            rework=Sum("rework_qty"),
            first_at=Min("at"),
        )
        .order_by()
    )
    groups = list(groups)
    group_units = {
        u.pk: u for u in UnitOfMeasure.objects.filter(pk__in={g["uom_id"] for g in groups})
    }
    for group in groups:
        good = group["good"] or Decimal(0)
        rejected = group["rejected"] or Decimal(0)
        rework = group["rework"] or Decimal(0)
        qty = good + rejected + rework
        result.total_qty += qty
        result.good_qty += good
        result.rejected_qty += rejected
        result.rework_qty += rework
        product_id = group["run__order__product_id"]
        rate = _rate_for(line, product_id, group["first_at"], rates)
        ideal = _ideal(line, qty, group_units[group["uom_id"]], rate, units)
        if ideal is None:
            result.missing_rates.append(str(product_id))
        else:
            result.ideal_seconds += ideal


# --- Periodos -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Period:
    key: str
    start: datetime
    end: datetime


def periods(
    plant: Plant, start: datetime, end: datetime, granularity: str, state: CalendarState
) -> list[Period]:
    zone = ZoneInfo(plant.timezone)
    if granularity == Granularity.SHIFT:
        found: dict[str, Period] = {}
        for window in windows(plant, start, end, state):
            if window.key not in found:
                found[window.key] = Period(window.key, window.start, window.end)
            else:
                previous = found[window.key]
                found[window.key] = Period(window.key, previous.start, window.end)
        return sorted(found.values(), key=lambda p: p.start)

    def floor(day: date) -> date:
        if granularity == Granularity.WEEK:
            return day - timedelta(days=day.weekday())
        if granularity == Granularity.MONTH:
            return day.replace(day=1)
        return day

    def step(day: date) -> date:
        if granularity == Granularity.WEEK:
            return day + timedelta(days=7)
        if granularity == Granularity.MONTH:
            return (day.replace(day=28) + timedelta(days=4)).replace(day=1)
        return day + timedelta(days=1)

    def label(day: date) -> str:
        if granularity == Granularity.WEEK:
            iso = day.isocalendar()
            return f"{iso.year}-W{iso.week:02d}"
        if granularity == Granularity.MONTH:
            return day.strftime("%Y-%m")
        return day.isoformat()

    result: list[Period] = []
    day = floor(start.astimezone(zone).date())
    while True:
        p_start = datetime.combine(day, datetime.min.time()).replace(tzinfo=zone).astimezone(UTC)
        nxt = step(day)
        p_end = datetime.combine(nxt, datetime.min.time()).replace(tzinfo=zone).astimezone(UTC)
        if p_start >= end:
            break
        clipped = (max(p_start, start), min(p_end, end))
        if clipped[0] < clipped[1]:
            result.append(Period(label(day), clipped[0], clipped[1]))
        day = nxt
    return result


def compute(
    plant: Plant,
    lines: list[ProductionLine],
    start: datetime,
    end: datetime,
    *,
    state: CalendarState | None = None,
    now: datetime | None = None,
    detail: bool = True,
) -> Result:
    state = state or calendar_state(plant)
    combined = Result()
    line_inputs = []
    for line in lines:
        partial = line_result(line, start, end, plant=plant, state=state, now=now, detail=detail)
        combined.add(partial)
        line_inputs.append({**partial.inputs, "figures": partial.figures()})
    combined.inputs = {
        "formula": FORMULA_VERSION,
        "calendar_version": state.version,
        "plant": str(plant.pk),
        "timezone": plant.timezone,
        "start": _iso(start),
        "end": _iso(end),
        "lines": line_inputs,
    }
    return combined
