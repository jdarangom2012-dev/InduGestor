"""Tiempo planificado de una planta según su calendario versionado (decisión 4).

Planificado = horas de turno − descansos − festivos y días sin producción + turnos extra. Los paros
con causa planificada se restan después, en el motor OEE. Todo se calcula en UTC a partir de las
horas locales de la planta: un turno que cruza medianoche pertenece a la fecha en que empezó y un
cambio de horario (DST) se respeta porque cada borde se convierte con la zona de la planta.
"""

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from apps.organization.models import Plant, Shift

from .models import CalendarException, ExceptionKind, ProductionCalendar, ShiftBreak

Interval = tuple[datetime, datetime]


@dataclass(frozen=True)
class Window:
    """Un turno (o turno extra) en una fecha, con sus descansos ya identificados."""

    start: datetime
    end: datetime
    day: date
    shift_id: str | None
    shift_code: str
    breaks: tuple[Interval, ...] = field(default_factory=tuple)

    @property
    def key(self) -> str:
        return f"{self.day.isoformat()}/{self.shift_code}"


@dataclass(frozen=True)
class CalendarState:
    """Calendario de una planta en una versión: lo que estaba vigente en ella."""

    version: int
    breaks: tuple[ShiftBreak, ...]
    exceptions: tuple[CalendarException, ...]


def _active(rows: Any, version: int) -> list[Any]:
    return [
        row
        for row in rows
        if row.added_in <= version and (row.removed_in is None or row.removed_in > version)
    ]


def calendar_state(plant: Plant, version: int | None = None) -> CalendarState:
    calendar = ProductionCalendar.objects.filter(plant=plant).first()
    if calendar is None:
        return CalendarState(0, (), ())
    wanted = calendar.version if version is None else min(version, calendar.version)
    breaks = _active(ShiftBreak.objects.filter(calendar=calendar), wanted)
    exceptions = _active(CalendarException.objects.filter(calendar=calendar), wanted)
    return CalendarState(wanted, tuple(breaks), tuple(exceptions))


def _local(day: date, at: time, zone: ZoneInfo) -> datetime:
    """Hora local de la planta convertida a UTC.

    Se devuelve en UTC a propósito: Python resta dos horas con la misma zona como horas de reloj,
    sin aplicar el cambio de horario, y un turno de noche en un cambio DST mediría mal.
    """
    return datetime.combine(day, at).replace(tzinfo=zone).astimezone(UTC)


def _span(day: date, start: time, end: time, zone: ZoneInfo) -> Interval:
    end_day = day + timedelta(days=1) if end <= start else day
    return _local(day, start, zone), _local(end_day, end, zone)


def _effective(shift: Shift, day: date) -> bool:
    return shift.effective_from <= day and (shift.effective_to is None or day <= shift.effective_to)


def windows(
    plant: Plant, start: datetime, end: datetime, state: CalendarState | None = None
) -> list[Window]:
    """Turnos planificados que tocan [start, end), recortados a ese rango, en orden."""
    state = state or calendar_state(plant)
    zone = ZoneInfo(plant.timezone)
    first = start.astimezone(zone).date() - timedelta(days=1)
    last = end.astimezone(zone).date()
    shifts = list(Shift.objects.filter(plant=plant, is_active=True).order_by("start_time"))
    breaks_by_shift: dict[str, list[ShiftBreak]] = {}
    for brk in state.breaks:
        breaks_by_shift.setdefault(str(brk.shift_id), []).append(brk)
    by_day: dict[date, list[CalendarException]] = {}
    for exc in state.exceptions:
        by_day.setdefault(exc.date, []).append(exc)

    result: list[Window] = []
    day = first
    while day <= last:
        exceptions = by_day.get(day, [])
        holiday = any(e.kind == ExceptionKind.HOLIDAY for e in exceptions)
        closed = {
            str(e.shift_id) if e.shift_id else "*"
            for e in exceptions
            if e.kind == ExceptionKind.NO_PRODUCTION
        }
        if not holiday and "*" not in closed:
            for shift in shifts:
                if not _effective(shift, day) or str(shift.pk) in closed:
                    continue
                w_start, w_end = _span(day, shift.start_time, shift.end_time, zone)
                breaks = []
                for brk in breaks_by_shift.get(str(shift.pk), []):
                    b_day = day if brk.start_time >= shift.start_time else day + timedelta(days=1)
                    local = datetime.combine(b_day, brk.start_time).replace(tzinfo=zone)
                    b_end = (local + timedelta(minutes=brk.minutes)).astimezone(UTC)
                    breaks.append((local.astimezone(UTC), b_end))
                result.append(Window(w_start, w_end, day, str(shift.pk), shift.code, tuple(breaks)))
        for exc in exceptions:
            if exc.kind == ExceptionKind.EXTRA_SHIFT and exc.start_time and exc.end_time:
                w_start, w_end = _span(day, exc.start_time, exc.end_time, zone)
                result.append(Window(w_start, w_end, day, None, f"EXTRA-{exc.start_time:%H%M}"))
        day += timedelta(days=1)

    clipped = []
    for window in result:
        w_start, w_end = max(window.start, start), min(window.end, end)
        if w_start >= w_end:
            continue
        breaks = tuple(
            (max(b0, w_start), min(b1, w_end))
            for b0, b1 in window.breaks
            if b0 < w_end and b1 > w_start
        )
        clipped.append(
            Window(w_start, w_end, window.day, window.shift_id, window.shift_code, breaks)
        )
    return sorted(clipped, key=lambda w: w.start)


def shift_bounds(shift: Shift, plant: Plant, day: date) -> Interval:
    return _span(day, shift.start_time, shift.end_time, ZoneInfo(plant.timezone))
