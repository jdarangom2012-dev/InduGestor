"""Servicios OEE: velocidades ideales, consulta en vivo y snapshots reproducibles.

Ningún servicio lee ni escribe PLC, OPC UA, Modbus o SCADA.
"""

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from django.db import transaction
from django.http import HttpRequest
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.audit.models import AuditEvent
from apps.catalog.models import Product, UnitOfMeasure
from apps.common.errors import Conflict
from apps.downtime import access as perms
from apps.downtime.access import DowntimeAccess
from apps.downtime.audit import audit
from apps.downtime.calendar import calendar_state
from apps.downtime.services import _create, _save, clean_reason_text, require
from apps.organization.models import Plant, ProductionLine

from . import engine
from .models import FORMULA_VERSION, Granularity, IdealRate, OeeSnapshot, Scope

Action = AuditEvent.Action
MAX_PERIODS = 400
MAX_RANGE = {
    Granularity.SHIFT: timedelta(days=62),
    Granularity.DAY: timedelta(days=93),
    Granularity.WEEK: timedelta(days=371),
    Granularity.MONTH: timedelta(days=371),
}


# --- Velocidades ideales --------------------------------------------------------------------------


def set_rate(
    request: HttpRequest,
    access: DowntimeAccess,
    *,
    line: ProductionLine,
    product: Product,
    rate_per_hour: Decimal,
    uom: UnitOfMeasure,
    effective_from: datetime | None,
    reason: str = "",
) -> IdealRate:
    """Crea la velocidad vigente desde ``effective_from`` y cierra la anterior (decisión 6)."""
    plant = Plant.objects.get(pk=line.plant_id)
    require(access, perms.MANAGE_RATES, plant, "ideal_rate", "create")
    if product.company_id != plant.company_id:
        raise ValidationError({"product": ["No existe o no tienes acceso."]})
    start = effective_from or timezone.now()
    with transaction.atomic():
        ProductionLine.objects.select_for_update().get(pk=line.pk)
        current = IdealRate.objects.filter(
            line=line, product=product, effective_to__isnull=True
        ).first()
        if current is not None:
            if start <= current.effective_from:
                raise Conflict(
                    "La nueva velocidad debe empezar después de la vigente.",
                    code="rate_not_after_current",
                )
            current.effective_to = start
            _save(current)
        if current is not None and reason.strip() == "":
            raise ValidationError({"reason": ["Indica el motivo del cambio."]})
        rate = _create(
            IdealRate,
            company_id=plant.company_id,
            plant=plant,
            line=line,
            product=product,
            rate_per_hour=rate_per_hour,
            uom=uom,
            effective_from=start,
            reason=reason.strip(),
            created_by=request.user,
        )
        audit(
            request,
            Action.IDEAL_RATE_CHANGED,
            rate,
            code=f"{line.code}/{product.code}",
            changes={
                "rate_per_hour": [
                    str(current.rate_per_hour) if current else None,
                    str(rate_per_hour),
                ],
                "uom": uom.code,
                "effective_from": start,
            },
            reason=reason.strip(),
        )
    return rate


# --- Cálculo --------------------------------------------------------------------------------------


def check_range(start: datetime, end: datetime, granularity: str) -> None:
    if end <= start:
        raise ValidationError({"to": ["El fin debe ser posterior al inicio."]})
    if end - start > MAX_RANGE[Granularity(granularity)]:
        raise ValidationError({"to": ["El periodo es demasiado largo para esa granularidad."]})


def scope_lines(plant: Plant, line: ProductionLine | None) -> list[ProductionLine]:
    if line is not None:
        return [line]
    return list(
        ProductionLine.objects.filter(plant=plant, is_active=True).order_by("sort_order", "code")
    )


def report(
    plant: Plant,
    line: ProductionLine | None,
    start: datetime,
    end: datetime,
    granularity: str,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    check_range(start, end, granularity)
    state = calendar_state(plant)
    lines = scope_lines(plant, line)
    buckets = engine.periods(plant, start, end, granularity, state)
    if len(buckets) > MAX_PERIODS:
        raise ValidationError(
            {"granularity": ["Demasiados periodos: elige una granularidad mayor."]}
        )
    rows = []
    for period in buckets:
        result = engine.compute(plant, lines, period.start, period.end, state=state, now=now)
        rows.append(
            {
                "key": period.key,
                "start": period.start.isoformat(),
                "end": period.end.isoformat(),
                **result.figures(),
                "lines": [
                    {"line": item["line"], "code": item["line_code"], **item["figures"]}
                    for item in result.inputs["lines"]
                ],
            }
        )
    totals = engine.compute(plant, lines, start, end, state=state, now=now)
    return {
        "scope": Scope.LINE if line else Scope.PLANT,
        "plant": {"id": str(plant.pk), "code": plant.code, "name": plant.name},
        "line": {"id": str(line.pk), "code": line.code, "name": line.name} if line else None,
        "from": start.isoformat(),
        "to": end.isoformat(),
        "granularity": granularity,
        "formula": engine.FORMULA,
        "calendar_version": state.version,
        "timezone": plant.timezone,
        "totals": totals.figures(),
        "periods": rows,
        "sources": {
            "planned": "Calendario productivo (turnos, descansos y excepciones)",
            "downtime": "Paros vigentes de la línea (pausas, manuales y automáticos)",
            "quantities": "Declaraciones de producción de las ejecuciones",
            "ideal_rate": "Velocidad ideal por línea y producto; si falta, capacidad nominal",
        },
    }


def recalculate(
    request: HttpRequest,
    access: DowntimeAccess,
    *,
    plant: Plant,
    line: ProductionLine | None,
    start: datetime,
    end: datetime,
    granularity: str,
    reason: str,
) -> list[tuple[OeeSnapshot, OeeSnapshot | None]]:
    """Guarda un snapshot por periodo; reemplaza al vigente del mismo periodo sin borrarlo."""
    require(access, perms.RECALCULATE, plant, "oee_snapshot", "recalculate")
    reason = clean_reason_text(reason)
    check_range(start, end, granularity)
    state = calendar_state(plant)
    lines = scope_lines(plant, line)
    buckets = engine.periods(plant, start, end, granularity, state)
    if not buckets:
        raise ValidationError({"from": ["El periodo no tiene turnos planificados."]})
    if len(buckets) > MAX_PERIODS:
        raise ValidationError(
            {"granularity": ["Demasiados periodos: elige una granularidad mayor."]}
        )
    scope = Scope.LINE if line else Scope.PLANT
    saved: list[tuple[OeeSnapshot, OeeSnapshot | None]] = []
    with transaction.atomic():
        Plant.objects.select_for_update().get(pk=plant.pk)
        for period in buckets:
            result = engine.compute(plant, lines, period.start, period.end, state=state)
            inputs = result.inputs
            previous = (
                OeeSnapshot.objects.filter(
                    plant=plant,
                    line=line,
                    scope=scope,
                    granularity=granularity,
                    period_key=period.key,
                    superseded_by__isnull=True,
                )
                .order_by("-created_at")
                .first()
            )
            snapshot = _create(
                OeeSnapshot,
                company_id=plant.company_id,
                plant=plant,
                line=line,
                scope=scope,
                granularity=granularity,
                period_key=period.key,
                period_start=period.start,
                period_end=period.end,
                formula_version=FORMULA_VERSION,
                calendar_version=state.version,
                planned_seconds=result.planned_seconds,
                run_seconds=result.run_seconds,
                unplanned_seconds=result.unplanned_seconds,
                planned_stop_seconds=result.planned_stop_seconds,
                ideal_seconds=result.ideal_seconds.quantize(Decimal("0.001")),
                total_qty=result.total_qty,
                good_qty=result.good_qty,
                availability=result.availability,
                performance=result.performance,
                quality=result.quality,
                oee=result.oee,
                provisional=result.provisional,
                inputs=inputs,
                inputs_hash=engine.digest(inputs),
                supersedes=previous,
                reason=reason,
                created_by=request.user,
            )
            saved.append((snapshot, previous))
        audit(
            request,
            Action.OEE_RECALCULATED,
            saved[0][0],
            code=line.code if line else plant.code,
            changes={
                "scope": scope,
                "granularity": granularity,
                "from": start,
                "to": end,
                "snapshots": [str(s.pk) for s, _ in saved],
            },
            reason=reason,
        )
    return saved
