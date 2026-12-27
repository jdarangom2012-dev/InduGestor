"""Filtros comunes de tableros, reportes y BI (decisiones 1, 2 y 4 del Sprint 16).

Un filtro se traduce en **ventanas por planta**: cada planta usa su propia zona horaria para
saber dónde empieza y termina un día, así que «hoy» en dos plantas de zonas distintas son dos
intervalos UTC distintos. Las consultas filtran ``planta = p AND instante ∈ [inicio, fin)`` por
cada ventana; nunca se consulta una planta fuera del alcance del usuario.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from django.db.models import Q, QuerySet
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.catalog.views import parse_uuid
from apps.organization.models import Plant, ProductionLine

MAX_DAYS = 366


class Period:
    SHIFT = "shift"
    TODAY = "today"
    YESTERDAY = "yesterday"
    LAST_7 = "7d"
    LAST_30 = "30d"
    MONTH = "month"
    CUSTOM = "custom"
    ALL = (SHIFT, TODAY, YESTERDAY, LAST_7, LAST_30, MONTH, CUSTOM)
    LABELS = {
        SHIFT: "Turno actual",
        TODAY: "Hoy",
        YESTERDAY: "Ayer",
        LAST_7: "Últimos 7 días",
        LAST_30: "Últimos 30 días",
        MONTH: "Este mes",
        CUSTOM: "Personalizado",
    }


@dataclass(frozen=True)
class Window:
    plant: Plant
    lines: tuple[ProductionLine, ...] | None
    start: datetime
    end: datetime
    shift: Any = None

    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.plant.timezone)


@dataclass(frozen=True)
class Scope:
    windows: tuple[Window, ...]
    period: str
    date_from: date
    date_to: date
    filters: dict[str, Any] = field(default_factory=dict)

    @property
    def plants(self) -> list[Plant]:
        return [w.plant for w in self.windows]

    @property
    def timezones(self) -> list[str]:
        return sorted({w.plant.timezone for w in self.windows})

    def describe(self) -> dict[str, Any]:
        return {
            "period": self.period,
            "label": Period.LABELS[self.period],
            "date_from": self.date_from.isoformat(),
            "date_to": self.date_to.isoformat(),
            "timezones": self.timezones,
            "windows": [
                {
                    "plant": {"id": str(w.plant.pk), "code": w.plant.code, "name": w.plant.name},
                    "lines": [ln.code for ln in w.lines] if w.lines else None,
                    "from": w.start.isoformat(),
                    "to": w.end.isoformat(),
                    "timezone": w.plant.timezone,
                    "shift": w.shift.name if w.shift is not None else None,
                }
                for w in self.windows
            ],
            "filters": self.filters,
        }

    def q(
        self,
        *,
        plant: str = "plant_id",
        time_field: str | None = "created_at",
        line: str | None = "line_id",
        overlap_end: str | None = None,
    ) -> Q:
        """Condición OR de las ventanas. Sin ventanas, una condición que no devuelve nada.

        ``overlap_end``: para intervalos (paros), el campo de fin; se cuenta todo lo que se cruza
        con la ventana, también lo abierto.
        """
        condition = Q(pk__in=[])
        for w in self.windows:
            part = Q(**{plant: w.plant.pk})
            if time_field is not None:
                if overlap_end is None:
                    part &= Q(**{f"{time_field}__gte": w.start, f"{time_field}__lt": w.end})
                else:
                    part &= Q(**{f"{time_field}__lt": w.end}) & (
                        Q(**{f"{overlap_end}__isnull": True}) | Q(**{f"{overlap_end}__gt": w.start})
                    )
            if w.lines and line is not None:
                part &= Q(**{f"{line}__in": [ln.pk for ln in w.lines]})
            condition |= part
        return condition

    def window_for(self, plant_id: Any) -> Window | None:
        for w in self.windows:
            if w.plant.pk == plant_id:
                return w
        return None


def _local(day: date, zone: ZoneInfo) -> datetime:
    return datetime.combine(day, time.min, tzinfo=zone)


def _parse_date(name: str, raw: str) -> date:
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise ValidationError({name: ["Usa una fecha AAAA-MM-DD."]}) from None


def _days(period: str, today: date, raw_from: str, raw_to: str) -> tuple[date, date]:
    if period == Period.TODAY or period == Period.SHIFT:
        return today, today
    if period == Period.YESTERDAY:
        day = today - timedelta(days=1)
        return day, day
    if period == Period.LAST_7:
        return today - timedelta(days=6), today
    if period == Period.LAST_30:
        return today - timedelta(days=29), today
    if period == Period.MONTH:
        return today.replace(day=1), today
    if not raw_from or not raw_to:
        raise ValidationError({"date_from": ["Indica date_from y date_to."]})
    first = _parse_date("date_from", raw_from)
    last = _parse_date("date_to", raw_to)
    if last < first:
        raise ValidationError({"date_to": ["La fecha final es anterior a la inicial."]})
    if (last - first).days + 1 > MAX_DAYS:
        raise ValidationError({"date_to": [f"El periodo máximo es de {MAX_DAYS} días."]})
    return first, last


def resolve(
    visible: QuerySet[Plant],
    params: Any,
    *,
    default_period: str = Period.TODAY,
    single_plant: bool = False,
    now: datetime | None = None,
) -> Scope:
    """Filtros ``company``, ``plant``, ``line``, ``period``, ``date_from`` y ``date_to``.

    ``visible`` son las plantas del alcance del permiso; una empresa, planta o línea fuera de
    ese alcance responde 404 (como un recurso directo).
    """
    now = now or timezone.now()
    period = params.get("period") or default_period
    if period not in Period.ALL:
        raise ValidationError({"period": ["Valor no válido."]})
    plants = visible
    filters: dict[str, Any] = {"period": period}
    company = params.get("company", "")
    if company:
        company_id = parse_uuid("company", company)
        plants = plants.filter(company_id=company_id)
        if not plants.exists():
            raise Http404
        filters["company"] = str(company_id)
    lines: tuple[ProductionLine, ...] | None = None
    line_raw = params.get("line", "")
    plant_raw = params.get("plant", "")
    if line_raw:
        line_id = parse_uuid("line", line_raw)
        line = (
            ProductionLine.objects.filter(pk=line_id, plant__in=plants)
            .select_related("plant")
            .first()
        )
        if line is None:
            raise Http404
        plants = plants.filter(pk=line.plant_id)
        lines = (line,)
        filters["line"] = str(line.pk)
    if plant_raw:
        plant_id = parse_uuid("plant", plant_raw)
        plants = plants.filter(pk=plant_id)
        if not plants.exists():
            raise Http404
        filters["plant"] = str(plant_id)
    chosen = list(plants)
    if single_plant and len(chosen) != 1:
        raise ValidationError({"plant": ["Elige una planta."]})
    if not chosen:
        raise Http404
    windows: list[Window] = []
    first_day = last_day = None
    for plant in chosen:
        zone = ZoneInfo(plant.timezone)
        today = now.astimezone(zone).date()
        if period == Period.SHIFT:
            window = _shift_window(plant, lines, now)
            if window is not None:
                windows.append(window)
                day = window.start.astimezone(zone).date()
                first_day, last_day = day, day
                continue
        day_from, day_to = _days(
            period, today, params.get("date_from", ""), params.get("date_to", "")
        )
        first_day, last_day = day_from, day_to
        windows.append(
            Window(
                plant=plant,
                lines=lines,
                start=_local(day_from, zone),
                end=_local(day_to + timedelta(days=1), zone),
            )
        )
    assert first_day is not None and last_day is not None
    return Scope(
        windows=tuple(windows),
        period=period,
        date_from=first_day,
        date_to=last_day,
        filters=filters,
    )


def _shift_window(
    plant: Plant, lines: tuple[ProductionLine, ...] | None, now: datetime
) -> Window | None:
    """Turno vigente con la hora del servidor; sin turno vigente se usa el día (``today``)."""
    from apps.downtime.calendar import shift_bounds
    from apps.execution.shifts import current_slot

    slot = current_slot(plant, now)
    if slot is None:
        return None
    start, end = shift_bounds(slot.shift, plant, slot.day)
    return Window(plant=plant, lines=lines, start=start, end=end, shift=slot.shift)
