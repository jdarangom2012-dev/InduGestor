"""Reglas de dominio de la estructura organizacional (sin dependencias de la API)."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, time
from typing import Any
from uuid import UUID

from django.db.models import Model, Q

from .models import Area, Company, Plant, ProductionLine, Shift, Site

DAY_MINUTES = 24 * 60

# --- Estado de los ancestros -------------------------------------------------------------------


def ancestors(obj: Model) -> list[Model]:
    """Ancestros desde el padre inmediato hasta la empresa (sin incluir ``obj``)."""
    chain: list[Model] = []
    if isinstance(obj, Site):
        chain = [obj.company]
    elif isinstance(obj, Plant):
        chain = [obj.site, obj.site.company]
    elif isinstance(obj, Area):
        parents: list[Model] = []
        current = obj.parent
        seen: set[UUID] = set()
        while current is not None and current.id not in seen:
            seen.add(current.id)
            parents.append(current)
            current = current.parent
        chain = [*parents, obj.plant, obj.plant.site, obj.plant.site.company]
    elif isinstance(obj, ProductionLine):
        chain = [obj.area, *ancestors(obj.area)]
    elif isinstance(obj, Shift):
        chain = [obj.plant, obj.plant.site, obj.plant.site.company]
    return chain


def first_inactive_ancestor(obj: Model) -> Model | None:
    return next((item for item in ancestors(obj) if not item.is_active), None)  # type: ignore[attr-defined]


LABELS: dict[type[Model], tuple[str, str]] = {
    Company: ("La empresa", "inactiva"),
    Site: ("La sede", "inactiva"),
    Plant: ("La planta", "inactiva"),
    Area: ("El área", "inactiva"),
    ProductionLine: ("La línea", "inactiva"),
    Shift: ("El turno", "inactivo"),
}


def inactive_message(item: Model) -> str:
    label, state = LABELS.get(type(item), ("El elemento superior", "inactivo"))
    return f"{label} «{item.code}» está {state} y no acepta configuraciones."  # type: ignore[attr-defined]


# --- Ciclos entre áreas ------------------------------------------------------------------------


def creates_cycle(area_id: UUID | None, new_parent: Area | None) -> bool:
    """True si asignar ``new_parent`` como padre de ``area_id`` formaría un ciclo."""
    if area_id is None or new_parent is None:
        return False
    current: Area | None = new_parent
    seen: set[UUID] = set()
    while current is not None:
        if current.id == area_id or current.id in seen:
            return True
        seen.add(current.id)
        current = current.parent
    return False


# --- Horarios de turnos ------------------------------------------------------------------------


def minutes(value: time) -> int:
    return value.hour * 60 + value.minute


def window(start: time, end: time) -> tuple[int, int]:
    """Intervalo semiabierto en minutos; si cruza medianoche, el fin pasa al día siguiente."""
    begin, finish = minutes(start), minutes(end)
    if finish <= begin:
        finish += DAY_MINUTES
    return begin, finish


def windows_overlap(a: tuple[int, int], b: tuple[int, int]) -> bool:
    """Solapamiento en un ciclo diario (considera el día anterior y el siguiente)."""
    return any(
        a[0] < b[1] + shift and b[0] + shift < a[1] for shift in (-DAY_MINUTES, 0, DAY_MINUTES)
    )


def validity_overlaps(a_from: date, a_to: date | None, b_from: date, b_to: date | None) -> bool:
    return (b_to is None or a_from <= b_to) and (a_to is None or b_from <= a_to)


def overlapping_shifts(
    plant: Plant,
    start: time,
    end: time,
    effective_from: date,
    effective_to: date | None,
    exclude_id: UUID | None = None,
) -> list[Shift]:
    """Turnos activos de la planta cuya vigencia y horario se cruzan con los indicados."""
    candidates = Shift.objects.filter(plant=plant, is_active=True).filter(
        Q(effective_to__isnull=True) | Q(effective_to__gte=effective_from)
    )
    if effective_to is not None:
        candidates = candidates.filter(effective_from__lte=effective_to)
    if exclude_id is not None:
        candidates = candidates.exclude(id=exclude_id)
    target = window(start, end)
    return [
        shift
        for shift in candidates
        if windows_overlap(target, window(shift.start_time, shift.end_time))
    ]


@dataclass(frozen=True)
class BreakError:
    index: int
    message: str


def validate_breaks(start: time, end: time, breaks: Iterable[dict[str, Any]]) -> list[BreakError]:
    """Cada descanso dentro del turno y sin solaparse con los demás."""
    shift_begin, shift_end = window(start, end)
    errors: list[BreakError] = []
    placed: list[tuple[int, int, int]] = []
    for index, item in enumerate(breaks):
        b_start, b_end = minutes(item["start_time"]), minutes(item["end_time"])
        if b_start == b_end:
            errors.append(BreakError(index, "El descanso debe durar al menos un minuto."))
            continue
        # Ubica el descanso en la línea de tiempo del turno (puede caer después de medianoche).
        if b_start < shift_begin:
            b_start += DAY_MINUTES
        while b_end <= b_start:
            b_end += DAY_MINUTES
        if not (shift_begin <= b_start and b_end <= shift_end):
            errors.append(BreakError(index, "El descanso debe estar dentro del horario del turno."))
            continue
        for other_index, o_start, o_end in placed:
            if b_start < o_end and o_start < b_end:
                errors.append(BreakError(index, f"Se cruza con el descanso {other_index + 1}."))
                break
        else:
            placed.append((index, b_start, b_end))
    return errors
