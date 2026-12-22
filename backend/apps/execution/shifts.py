"""Turno vigente con la hora del servidor y la zona horaria de la planta.

Un turno que cruza medianoche pertenece a la fecha local en la que comenzó. Los turnos activos
de una planta no se cruzan (Sprint 01), así que a lo sumo uno está vigente en un instante.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.db.models import Q

from apps.organization.models import Plant, Shift


@dataclass(frozen=True)
class ShiftSlot:
    shift: Shift
    day: date

    @property
    def key(self) -> tuple[str, str]:
        return (str(self.shift.pk), self.day.isoformat())


def local_now(plant: Plant, moment: datetime) -> datetime:
    return moment.astimezone(ZoneInfo(plant.timezone))


def _effective(shift: Shift, day: date) -> bool:
    return shift.effective_from <= day and (shift.effective_to is None or day <= shift.effective_to)


def _covers(shift: Shift, at: time, day: date) -> date | None:
    """Fecha del turno si cubre la hora local ``at`` del día ``day``."""
    if not shift.crosses_midnight:
        if shift.start_time <= at < shift.end_time and _effective(shift, day):
            return day
        return None
    if at >= shift.start_time and _effective(shift, day):
        return day
    previous = day - timedelta(days=1)
    if at < shift.end_time and _effective(shift, previous):
        return previous
    return None


def current_slot(plant: Plant, moment: datetime) -> ShiftSlot | None:
    local = local_now(plant, moment)
    day, at = local.date(), local.time()
    candidates = Shift.objects.filter(plant=plant, is_active=True).filter(
        Q(effective_to__isnull=True) | Q(effective_to__gte=day - timedelta(days=1))
    )
    for shift in candidates.filter(effective_from__lte=day).order_by("start_time"):
        found = _covers(shift, at, day)
        if found is not None:
            return ShiftSlot(shift, found)
    return None


def slot_for(plant: Plant, shift: Shift, moment: datetime) -> ShiftSlot:
    """Turno elegido explícitamente por un supervisor: la fecha local de hoy, o la de ayer si el
    turno cruza medianoche y la hora local está antes de su fin."""
    local = local_now(plant, moment)
    day = local.date()
    if shift.crosses_midnight and local.time() < shift.end_time:
        day = day - timedelta(days=1)
    return ShiftSlot(shift, day)
