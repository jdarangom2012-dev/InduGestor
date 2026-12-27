"""Capa de consultas de KPIs (Sprint 16, decisión 2).

Cada KPI declara su fórmula, periodo, zona horaria y unidad (``DEFINITIONS``). Las consultas
filtran por las ventanas del alcance (``Scope.q``) dentro de la base de datos; ninguna trae filas
de plantas que el usuario no ve. Las cantidades son ``Decimal`` y viajan como texto.

Fuentes, sin tablas propias:

- Producción y rechazo: declaraciones de producción (``execution.ProductionDeclaration``),
  correcciones incluidas con su signo.
- OEE: el motor ``oee-v1`` del Sprint 10 (sin fórmula nueva).
- Primera calidad: decisiones de calidad y no conformidades (Sprint 09).
- Cumplimiento: órdenes y su historial de estados (Sprint 06).
- Consumo real contra teórico: la conciliación del Sprint 08 (requerimiento escalado a lo
  producido).
- Paros: eventos de paro vigentes (Sprint 10).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from zoneinfo import ZoneInfo

from django.db.models import Count, F, Max, Q, Sum
from django.db.models.functions import TruncDay, TruncHour
from django.utils import timezone

from apps.catalog.conversion import to_base
from apps.catalog.models import UnitOfMeasure
from apps.downtime.calendar import calendar_state
from apps.downtime.models import DowntimeEvent
from apps.execution.models import (
    OPEN_RUN,
    Batch,
    ProductionDeclaration,
    ProductionRun,
    QualityStatus,
)
from apps.execution.shifts import _covers
from apps.oee import engine
from apps.oee.services import scope_lines
from apps.orders.models import OrderStatus, OrderStatusHistory, ProductionOrder
from apps.organization.models import Shift
from apps.quality.models import (
    Inspection,
    InspectionStatus,
    NonConformance,
    NonConformanceStatus,
    QualityDecision,
    Severity,
)

from .scope import Scope

ZERO = Decimal(0)
RATIO = Decimal("0.000001")
QTY = Decimal("0.001")
MASS = "mass"

DEFINITIONS: dict[str, dict[str, str]] = {
    "production_good": {
        "label": "Producción buena",
        "formula": "Σ cantidad buena declarada (correcciones con su signo), en kg si la unidad "
        "es de masa; otras unidades se informan aparte, sin mezclar.",
        "unit": "kg",
    },
    "reject_rate": {
        "label": "Rechazo",
        "formula": "rechazado ÷ (bueno + rechazado), en la misma unidad.",
        "unit": "ratio",
    },
    "oee": {
        "label": "OEE",
        "formula": "disponibilidad × rendimiento × calidad (motor oee-v1 del Sprint 10).",
        "unit": "ratio",
    },
    "availability": {
        "label": "Disponibilidad",
        "formula": "tiempo en marcha ÷ tiempo planificado (oee-v1).",
        "unit": "ratio",
    },
    "performance": {
        "label": "Rendimiento",
        "formula": "tiempo ideal de lo producido ÷ tiempo en marcha (oee-v1).",
        "unit": "ratio",
    },
    "quality": {
        "label": "Calidad (OEE)",
        "formula": "bueno ÷ total producido (oee-v1).",
        "unit": "ratio",
    },
    "first_quality": {
        "label": "Primera calidad",
        "formula": "lotes con decisión de calidad en el periodo y sin no conformidad ÷ lotes con "
        "decisión de calidad en el periodo.",
        "unit": "ratio",
    },
    "compliance_quantity": {
        "label": "Cumplimiento de cantidad",
        "formula": "promedio, por orden terminada en el periodo, de min(bueno ÷ planeado, 100 %).",
        "unit": "ratio",
    },
    "compliance_on_time": {
        "label": "Cumplimiento de fecha",
        "formula": "órdenes terminadas a más tardar en su fin planeado ÷ órdenes no canceladas "
        "cuyo fin planeado cae en el periodo (hasta ahora).",
        "unit": "ratio",
    },
    "downtime_minutes": {
        "label": "Paros",
        "formula": "Σ minutos de paro vigentes que se cruzan con el periodo (los abiertos hasta "
        "ahora), por motivo, equipo y turno.",
        "unit": "min",
    },
    "consumption_variance": {
        "label": "Consumo real contra teórico",
        "formula": "(real − teórico) ÷ teórico; teórico = requerimiento de la orden escalado a "
        "lo producido (conciliación del Sprint 08).",
        "unit": "ratio",
    },
}


def fixed(value: Decimal | None, quantum: Decimal = RATIO) -> str | None:
    if value is None:
        return None
    return str(value.quantize(quantum, rounding=ROUND_HALF_UP))


def ratio(numerator: Decimal, denominator: Decimal) -> Decimal | None:
    if denominator <= 0:
        return None
    return (numerator / denominator).quantize(RATIO, rounding=ROUND_HALF_UP)


def kpi(
    code: str,
    value: Decimal | None,
    scope: Scope,
    *,
    unit: str | None = None,
    quantum: Decimal = RATIO,
    detail: dict[str, Any] | None = None,
) -> dict[str, Any]:
    definition = DEFINITIONS[code]
    return {
        "code": code,
        "label": definition["label"],
        "value": fixed(value, quantum),
        "unit": unit or definition["unit"],
        "formula": definition["formula"],
        "period": {"from": scope.date_from.isoformat(), "to": scope.date_to.isoformat()},
        "timezones": scope.timezones,
        "detail": detail or {},
    }


# --- Producción -----------------------------------------------------------------------------------


def _declarations(scope: Scope) -> Any:
    return ProductionDeclaration.objects.filter(
        scope.q(plant="run__plant_id", line="run__line_id", time_field="created_at")
    )


def _units(ids: Iterable[Any]) -> dict[Any, UnitOfMeasure]:
    return {
        u.pk: u for u in UnitOfMeasure.objects.filter(pk__in=set(ids)).select_related("dimension")
    }


def _mass_kg(qty: Decimal, unit: UnitOfMeasure) -> Decimal | None:
    """kg si la unidad es de masa (la base de masa es el kilogramo); si no, None."""
    if unit.dimension.code != MASS:
        return None
    return to_base(qty, unit)


def production(scope: Scope) -> dict[str, Any]:
    rows = (
        _declarations(scope)
        .values("uom_id")
        .annotate(good=Sum("good_qty"), rejected=Sum("rejected_qty"), rework=Sum("rework_qty"))
    )
    units = _units(r["uom_id"] for r in rows)
    mass = {"good": ZERO, "rejected": ZERO, "rework": ZERO}
    other: dict[str, dict[str, Decimal]] = {}
    for row in rows:
        unit = units[row["uom_id"]]
        values = {name: row[name] or ZERO for name in mass}
        if unit.dimension.code == MASS:
            for name, value in values.items():
                mass[name] += _mass_kg(value, unit) or ZERO
        else:
            bucket = other.setdefault(unit.code, {"good": ZERO, "rejected": ZERO, "rework": ZERO})
            for name, value in values.items():
                bucket[name] += value
    return {
        "mass_kg": {name: fixed(v, QTY) for name, v in mass.items()},
        "other_units": [
            {"uom": code, **{name: fixed(v, QTY) for name, v in values.items()}}
            for code, values in sorted(other.items())
        ],
        "_mass": mass,
        "_other": other,
    }


def reject_rate_of(data: dict[str, Any]) -> tuple[Decimal | None, str]:
    mass = data["_mass"]
    if mass["good"] + mass["rejected"] > 0:
        return ratio(mass["rejected"], mass["good"] + mass["rejected"]), "kg"
    other = data["_other"]
    if len(other) == 1:
        (code, values), *_ = other.items()
        return ratio(values["rejected"], values["good"] + values["rejected"]), code
    return None, "kg"


def production_kpis(scope: Scope) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    data = production(scope)
    reject, reject_unit = reject_rate_of(data)
    items = [
        kpi(
            "production_good",
            data["_mass"]["good"],
            scope,
            quantum=QTY,
            detail={
                "mass_kg": data["mass_kg"],
                "other_units": data["other_units"],
            },
        ),
        kpi("reject_rate", reject, scope, detail={"measured_in": reject_unit}),
    ]
    return data, items


def production_series(scope: Scope) -> dict[str, Any]:
    """Producción buena en kg por hora (periodos de un día o turno) o por día."""
    hourly = all((w.end - w.start).total_seconds() <= 86400 for w in scope.windows)
    buckets: dict[str, Decimal] = defaultdict(Decimal)
    for window in scope.windows:
        trunc = TruncHour if hourly else TruncDay
        rows = (
            ProductionDeclaration.objects.filter(
                run__plant_id=window.plant.pk,
                created_at__gte=window.start,
                created_at__lt=window.end,
            )
            .filter(Q(run__line_id__in=[ln.pk for ln in window.lines]) if window.lines else Q())
            .annotate(bucket=trunc("created_at", tzinfo=window.zone))
            .values("bucket", "uom_id")
            .annotate(good=Sum("good_qty"))
        )
        units = _units(r["uom_id"] for r in rows)
        for row in rows:
            kg = _mass_kg(row["good"] or ZERO, units[row["uom_id"]])
            if kg is None:
                continue
            local = row["bucket"].astimezone(window.zone)
            label = local.strftime("%Y-%m-%dT%H:00") if hourly else local.date().isoformat()
            buckets[label] += kg
    return {
        "granularity": "hour" if hourly else "day",
        "unit": "kg",
        "points": [{"key": k, "good": fixed(v, QTY)} for k, v in sorted(buckets.items())],
    }


def production_by_plant(scope: Scope) -> list[dict[str, Any]]:
    rows = (
        _declarations(scope)
        .values("run__plant_id", "uom_id")
        .annotate(good=Sum("good_qty"), rejected=Sum("rejected_qty"))
    )
    units = _units(r["uom_id"] for r in rows)
    totals: dict[Any, dict[str, Decimal]] = defaultdict(lambda: {"good": ZERO, "rejected": ZERO})
    for row in rows:
        unit = units[row["uom_id"]]
        for name in ("good", "rejected"):
            kg = _mass_kg(row[name] or ZERO, unit)
            if kg is not None:
                totals[row["run__plant_id"]][name] += kg
    result = []
    for window in scope.windows:
        values = totals.get(window.plant.pk, {"good": ZERO, "rejected": ZERO})
        result.append(
            {
                "plant": {
                    "id": str(window.plant.pk),
                    "code": window.plant.code,
                    "name": window.plant.name,
                },
                "good_kg": fixed(values["good"], QTY),
                "reject_rate": fixed(
                    ratio(values["rejected"], values["good"] + values["rejected"])
                ),
            }
        )
    return result


# --- OEE -------------------------------------------------------------------------------------------


def oee(scope: Scope, now: datetime | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    now = now or timezone.now()
    total = engine.Result()
    by_line: list[dict[str, Any]] = []
    for window in scope.windows:
        lines = list(window.lines) if window.lines else scope_lines(window.plant, None)
        if not lines:
            continue
        end = min(window.end, now)
        if end <= window.start:
            continue
        result = engine.compute(
            window.plant,
            lines,
            window.start,
            end,
            state=calendar_state(window.plant),
            now=now,
            detail=False,
        )
        total.add(result)
        for item in result.inputs["lines"]:
            figures = item["figures"]
            by_line.append(
                {
                    "plant": window.plant.code,
                    "line_id": item["line"],
                    "line": item["line_code"],
                    "oee": figures["oee"],
                    "availability": figures["availability"],
                    "performance": figures["performance"],
                    "quality": figures["quality"],
                    "provisional": figures["provisional"],
                }
            )
    figures = total.figures()
    detail = {
        "formula_version": engine.FORMULA_VERSION,
        "provisional": figures["provisional"],
        "missing_rates": figures["missing_rates"],
        "planned_seconds": figures["planned_seconds"],
        "run_seconds": figures["run_seconds"],
    }
    items = [
        kpi("oee", total.oee, scope, detail=detail),
        kpi("availability", total.availability, scope),
        kpi("performance", total.performance, scope),
        kpi("quality", total.quality, scope),
    ]
    return items, {"lines": by_line}


# --- Calidad --------------------------------------------------------------------------------------


def first_quality(scope: Scope) -> dict[str, Any]:
    decided = (
        QualityDecision.objects.filter(scope.q(line="batch__run__line_id"))
        .values_list("batch_id", flat=True)
        .distinct()
    )
    batch_ids = set(decided)
    with_nc = set(
        NonConformance.objects.filter(batch_id__in=batch_ids)
        .values_list("batch_id", flat=True)
        .distinct()
    )
    clean = len(batch_ids - with_nc)
    return kpi(
        "first_quality",
        ratio(Decimal(clean), Decimal(len(batch_ids))),
        scope,
        detail={"batches_decided": len(batch_ids), "without_nonconformance": clean},
    )


def quality_status(scope: Scope, limit: int = 20) -> dict[str, Any]:
    """Estado actual (no del periodo) de bloqueos y no conformidades, más lo abierto en el
    periodo. Los lotes y no conformidades se filtran por planta (y línea si se eligió)."""
    plants = [w.plant.pk for w in scope.windows]
    lines = [ln.pk for w in scope.windows if w.lines for ln in w.lines]
    batches = Batch.objects.filter(plant_id__in=plants)
    ncs = NonConformance.objects.filter(plant_id__in=plants)
    if lines:
        batches = batches.filter(run__line_id__in=lines)
        ncs = ncs.filter(batch__run__line_id__in=lines)
    counts = dict(
        batches.filter(quality_status__in=[QualityStatus.BLOCKED, QualityStatus.PENDING])
        .values_list("quality_status")
        .annotate(n=Count("pk"))
    )
    open_ncs = ncs.exclude(status=NonConformanceStatus.CLOSED)
    by_severity = dict(open_ncs.values_list("severity").annotate(n=Count("pk")))
    blocked = (
        batches.filter(quality_status=QualityStatus.BLOCKED)
        .select_related("product", "plant")
        .order_by("-updated_at")[:limit]
    )
    open_list = open_ncs.select_related("plant", "batch").order_by("-created_at")[:limit]
    inspections_open = Inspection.objects.filter(
        plant_id__in=plants, status=InspectionStatus.OPEN
    ).count()
    return {
        "blocked_batches": counts.get(QualityStatus.BLOCKED, 0),
        "pending_batches": counts.get(QualityStatus.PENDING, 0),
        "open_inspections": inspections_open,
        "open_nonconformances": {
            "total": sum(by_severity.values()),
            **{s: by_severity.get(s, 0) for s in Severity.values},
        },
        "opened_in_period": ncs.filter(scope.q(line=None)).count(),
        "blocked": [
            {
                "id": str(b.pk),
                "code": b.code,
                "plant": b.plant.code,
                "product": b.product.code,
                "since": b.updated_at.isoformat(),
            }
            for b in blocked
        ],
        "nonconformances": [
            {
                "id": str(nc.pk),
                "code": nc.code,
                "plant": nc.plant.code,
                "batch": nc.batch.code if nc.batch_id else None,
                "severity": nc.severity,
                "status": nc.status,
                "opened_at": nc.created_at.isoformat(),
            }
            for nc in open_list
        ],
    }


def rejects_by_reason(scope: Scope, limit: int = 10) -> list[dict[str, Any]]:
    rows = (
        _declarations(scope)
        .filter(rejected_qty__gt=0)
        .values("reject_reason__code", "reject_reason__name", "uom__code")
        .annotate(qty=Sum("rejected_qty"), n=Count("pk"))
        .order_by("-qty")[:limit]
    )
    return [
        {
            "reason": r["reject_reason__name"] or "Sin causa",
            "code": r["reject_reason__code"] or "",
            "uom": r["uom__code"],
            "quantity": fixed(r["qty"], QTY),
            "count": r["n"],
        }
        for r in rows
    ]


# --- Cumplimiento ---------------------------------------------------------------------------------


def compliance(scope: Scope, now: datetime | None = None) -> list[dict[str, Any]]:
    now = now or timezone.now()
    completions = (
        OrderStatusHistory.objects.filter(to_status=OrderStatus.COMPLETED)
        .values("order_id")
        .annotate(at=Max("created_at"))
    )
    completed_at = {
        row["order_id"]: row["at"]
        for row in completions.filter(scope.q(plant="order__plant_id", line="order__line_id"))
    }
    orders = ProductionOrder.objects.filter(pk__in=completed_at.keys()).only(
        "planned_quantity", "produced_quantity"
    )
    shares = [
        min(o.produced_quantity / o.planned_quantity, Decimal(1))
        for o in orders
        if o.planned_quantity > 0
    ]
    quantity = (
        (sum(shares, ZERO) / len(shares)).quantize(RATIO, rounding=ROUND_HALF_UP)
        if shares
        else None
    )
    due = (
        ProductionOrder.objects.exclude(status=OrderStatus.CANCELLED)
        .filter(scope.q(time_field="planned_end", line="line_id"))
        .filter(planned_end__lte=now)
    )
    due_ids = list(due.values_list("pk", "planned_end"))
    done = {
        row["order_id"]: row["at"]
        for row in completions.filter(order_id__in=[pk for pk, _ in due_ids])
    }
    on_time = sum(1 for pk, end in due_ids if pk in done and done[pk] <= end)
    return [
        kpi(
            "compliance_quantity",
            quantity,
            scope,
            detail={"orders_completed": len(shares)},
        ),
        kpi(
            "compliance_on_time",
            ratio(Decimal(on_time), Decimal(len(due_ids))),
            scope,
            detail={"orders_due": len(due_ids), "on_time": on_time},
        ),
    ]


# --- Paros -----------------------------------------------------------------------------------------


def shift_name(shifts: list[Shift], moment: datetime, zone: ZoneInfo) -> str:
    local = moment.astimezone(zone)
    for shift in shifts:
        if _covers(shift, local.time(), local.date()) is not None:
            return shift.name
    return "Fuera de turno"


def downtime(scope: Scope, now: datetime | None = None, limit: int = 10) -> dict[str, Any]:
    now = now or timezone.now()
    events = (
        DowntimeEvent.objects.filter(superseded_by__isnull=True)
        .filter(scope.q(time_field="started_at", overlap_end="ended_at"))
        .select_related("reason", "equipment", "plant", "line")
    )
    shifts_by_plant: dict[Any, list[Shift]] = {}
    totals = {"minutes": ZERO, "count": 0, "open": 0, "unclassified": 0}
    by_reason: dict[str, dict[str, Any]] = {}
    by_equipment: dict[str, dict[str, Any]] = {}
    by_shift: dict[str, dict[str, Any]] = {}
    for event in events:
        window = scope.window_for(event.plant_id)
        if window is None:
            continue
        start = max(event.started_at, window.start)
        end = min(event.ended_at or now, window.end, now)
        minutes = Decimal(max(0, (end - start).total_seconds())) / 60
        totals["minutes"] += minutes
        totals["count"] += 1
        totals["open"] += event.ended_at is None
        totals["unclassified"] += event.reason_id is None
        if event.plant_id not in shifts_by_plant:
            shifts_by_plant[event.plant_id] = list(
                Shift.objects.filter(plant_id=event.plant_id, is_active=True)
            )
        keys = (
            (by_reason, event.reason.name if event.reason else "Sin clasificar"),
            (
                by_equipment,
                event.equipment.code if event.equipment else f"Línea {event.line.code}",
            ),
            (by_shift, shift_name(shifts_by_plant[event.plant_id], event.started_at, window.zone)),
        )
        for table, key in keys:
            slot = table.setdefault(key, {"name": key, "minutes": ZERO, "count": 0})
            slot["minutes"] += minutes
            slot["count"] += 1

    def top(table: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        rows = sorted(table.values(), key=lambda r: r["minutes"], reverse=True)[:limit]
        return [{**r, "minutes": fixed(r["minutes"], Decimal("0.1"))} for r in rows]

    return {
        "kpi": kpi(
            "downtime_minutes",
            totals["minutes"],
            scope,
            quantum=Decimal("0.1"),
            detail={
                "events": totals["count"],
                "open": totals["open"],
                "unclassified": totals["unclassified"],
            },
        ),
        "by_reason": top(by_reason),
        "by_equipment": top(by_equipment),
        "by_shift": top(by_shift),
    }


# --- Consumo real contra teórico ------------------------------------------------------------------


def consumption_deviation(scope: Scope, limit: int = 30) -> dict[str, Any]:
    """Conciliación de las ejecuciones del periodo (las más recientes, hasta ``limit``)."""
    from apps.inventory.services import reconciliation

    runs = (
        ProductionRun.objects.filter(
            scope.q(time_field="started_at", line="line_id", overlap_end="ended_at")
        )
        .select_related("batch", "order", "line", "plant")
        .order_by("-started_at")[:limit]
    )
    counts = {"ok": 0, "over": 0, "under": 0, "unplanned": 0}
    worst: list[dict[str, Any]] = []
    theoretical_total = actual_total = ZERO
    for run in runs:
        data = reconciliation(run)
        for line in data["lines"]:
            counts[line["status"]] = counts.get(line["status"], 0) + 1
            theoretical = Decimal(line["theoretical"])
            actual = Decimal(line["actual"])
            theoretical_total += theoretical
            actual_total += actual
            if line["status"] != "ok":
                worst.append(
                    {
                        "order": run.order.order_no,
                        "batch": data["batch"]["code"],
                        "line": run.line.code,
                        "material": line["material"]["code"],
                        "uom": line["uom"],
                        "theoretical": line["theoretical"],
                        "actual": line["actual"],
                        "variance": fixed(
                            ratio(actual - theoretical, theoretical) if theoretical else None
                        ),
                        "status": line["status"],
                    }
                )
        counts["unplanned"] += len(data["unplanned"])
    worst.sort(
        key=lambda r: abs(Decimal(r["variance"])) if r["variance"] else Decimal(9), reverse=True
    )
    variance = (
        ((actual_total - theoretical_total) / theoretical_total).quantize(RATIO)
        if theoretical_total
        else None
    )
    return {
        "kpi": kpi(
            "consumption_variance",
            variance,
            scope,
            detail={"runs": len(runs), "lines": counts},
        ),
        "deviations": worst[:15],
    }


# --- Turno -----------------------------------------------------------------------------------------


def shift_panel(scope: Scope, now: datetime | None = None) -> dict[str, Any]:
    """Prioridades del supervisor: ejecuciones abiertas, paros sin clasificar, lotes por decidir
    y próximas órdenes liberadas."""
    now = now or timezone.now()
    plants = [w.plant.pk for w in scope.windows]
    lines = [ln.pk for w in scope.windows if w.lines for ln in w.lines]
    runs = ProductionRun.objects.filter(plant_id__in=plants, status__in=OPEN_RUN)
    open_stops = DowntimeEvent.objects.filter(
        plant_id__in=plants, superseded_by__isnull=True, ended_at__isnull=True
    )
    unclassified = DowntimeEvent.objects.filter(
        plant_id__in=plants, superseded_by__isnull=True, reason__isnull=True
    ).filter(scope.q(time_field="started_at", overlap_end="ended_at"))
    queue = ProductionOrder.objects.filter(
        plant_id__in=plants, status__in=[OrderStatus.RELEASED, OrderStatus.HELD]
    )
    if lines:
        runs = runs.filter(line_id__in=lines)
        open_stops = open_stops.filter(line_id__in=lines)
        unclassified = unclassified.filter(line_id__in=lines)
        queue = queue.filter(line_id__in=lines)
    run_rows = []
    for run in runs.select_related("order", "line", "product", "uom", "batch").order_by(
        "line__code"
    ):
        progress = ratio(run.good_quantity, run.assigned_quantity)
        run_rows.append(
            {
                "id": str(run.pk),
                "line": run.line.code,
                "order": run.order.order_no,
                "batch": run.batch.code,
                "product": run.product.code,
                "status": run.status,
                "good": fixed(run.good_quantity, QTY),
                "rejected": fixed(run.rejected_quantity, QTY),
                "assigned": fixed(run.assigned_quantity, QTY),
                "uom": run.uom.code,
                "progress": fixed(progress),
                "handover_pending": run.handover_pending,
                "started_at": run.started_at.isoformat(),
            }
        )
    stops = [
        {
            "id": str(e.pk),
            "line": e.line.code,
            "equipment": e.equipment.code if e.equipment else None,
            "reason": e.reason.name if e.reason else None,
            "since": e.started_at.isoformat(),
            "minutes": fixed(Decimal((now - e.started_at).total_seconds()) / 60, Decimal("0.1")),
        }
        for e in open_stops.select_related("line", "equipment", "reason").order_by("started_at")
    ]
    priorities = [
        {
            "id": str(o.pk),
            "order_no": o.order_no,
            "product": o.product.code,
            "line": o.line.code if o.line else None,
            "status": o.status,
            "priority": o.priority,
            "planned_start": o.planned_start.isoformat() if o.planned_start else None,
            "planned_end": o.planned_end.isoformat() if o.planned_end else None,
            "late": bool(o.planned_end and o.planned_end < now),
            "pending": fixed(o.planned_quantity - o.produced_quantity, QTY),
            "uom": o.uom.code,
        }
        for o in queue.select_related("product", "line", "uom").order_by(
            "priority", F("planned_start").asc(nulls_last=True), "order_no"
        )[:10]
    ]
    return {
        "runs": run_rows,
        "open_stops": stops,
        "unclassified_stops": unclassified.count(),
        "handover_pending": sum(1 for r in run_rows if r["handover_pending"]),
        "priorities": priorities,
    }
