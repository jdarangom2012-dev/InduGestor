"""Catálogo cerrado de reportes (Sprint 16, decisión 4; ADR-0005 «tableros que reemplazan los
reportes anteriores»).

Un reporte es código revisado, no SQL del usuario: cada uno declara sus columnas, sus parámetros
tipados y un generador de filas que recibe un ``Scope`` ya filtrado por el alcance. Los mismos
generadores alimentan los archivos CSV/Excel y el acceso de solo lectura para BI.

Las filas usan tipos de Python (``Decimal``, ``date``, ``datetime``, ``bool``, ``int``, ``str``);
el formato de salida decide cómo escribirlos. Las fechas y horas se expresan en la zona horaria
de la planta de cada fila.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from django.db.models import Max, Min, Q, Sum
from django.utils import timezone

from apps.catalog.models import UnitOfMeasure
from apps.dashboards.kpis import ratio, shift_name
from apps.dashboards.scope import Period, Scope
from apps.downtime.calendar import calendar_state
from apps.downtime.models import DowntimeEvent
from apps.execution.models import LineMode, ProductionDeclaration, ProductionRun
from apps.inventory.models import InventoryBalance, LotStatus, MaterialConsumption
from apps.oee import engine
from apps.oee.models import Granularity
from apps.oee.services import scope_lines
from apps.orders.models import (
    OPEN,
    OrderRequirement,
    OrderStatus,
    OrderStatusHistory,
    ProductionOrder,
)
from apps.organization.models import Plant, Shift
from apps.quality.models import NonConformance, NonConformanceStatus, Severity
from apps.recipes.scaling import to_unit

ZERO = Decimal(0)
QTY = Decimal("0.001")
RATIO = Decimal("0.000001")


@dataclass(frozen=True)
class Param:
    name: str
    type: str  # period | date | uuid | choice | bool
    label: str
    required: bool = False
    choices: tuple[str, ...] = ()

    def spec(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "name": self.name,
            "type": self.type,
            "label": self.label,
            "required": self.required,
        }
        if self.choices:
            data["choices"] = list(self.choices)
        return data


COMMON = (
    Param("company", "uuid", "Empresa"),
    Param("plant", "uuid", "Planta"),
    Param("line", "uuid", "Línea"),
    Param("period", "choice", "Periodo", choices=Period.ALL),
    Param("date_from", "date", "Desde (fecha local de la planta)"),
    Param("date_to", "date", "Hasta (fecha local de la planta)"),
)
PRODUCT = Param("product", "uuid", "Producto")


@dataclass(frozen=True)
class Report:
    code: str
    version: int
    name: str
    description: str
    columns: tuple[tuple[str, str], ...]
    rows: Callable[[Scope, dict[str, Any]], Iterator[dict[str, Any]]]
    extra: tuple[Param, ...] = ()
    snapshot: bool = False  # el estado actual, no un periodo
    params: tuple[Param, ...] = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "params", COMMON + self.extra)

    def definition(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "version": self.version,
            "name": self.name,
            "description": self.description,
            "params": [p.spec() for p in self.params],
            "columns": [{"key": k, "label": label} for k, label in self.columns],
            "snapshot": self.snapshot,
        }


def q3(value: Decimal | None) -> Decimal | None:
    return None if value is None else value.quantize(QTY, rounding=ROUND_HALF_UP)


def local(value: datetime | None, zone: ZoneInfo) -> datetime | None:
    return None if value is None else value.astimezone(zone).replace(microsecond=0)


def _chunks[T](items: list[T], size: int = 1000) -> Iterator[list[T]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


# --- 1. Producción por orden --------------------------------------------------------------------


def production_by_order(scope: Scope, params: dict[str, Any]) -> Iterator[dict[str, Any]]:
    declarations = ProductionDeclaration.objects.filter(
        scope.q(plant="run__plant_id", line="run__line_id", time_field="created_at")
    )
    if params.get("product"):
        declarations = declarations.filter(run__product_id=params["product"])
    totals = (
        declarations.values("run__order_id", "uom__code")
        .annotate(
            good=Sum("good_qty"),
            rejected=Sum("rejected_qty"),
            rework=Sum("rework_qty"),
            first=Min("created_at"),
            last=Max("created_at"),
        )
        .order_by("run__order_id")
    )
    rows = list(totals)
    for chunk in _chunks(rows):
        orders = {
            o.pk: o
            for o in ProductionOrder.objects.filter(
                pk__in=[r["run__order_id"] for r in chunk]
            ).select_related("plant", "line", "product", "uom")
        }
        for row in chunk:
            order = orders[row["run__order_id"]]
            zone = ZoneInfo(order.plant.timezone)
            good, rejected = row["good"] or ZERO, row["rejected"] or ZERO
            yield {
                "plant": order.plant.code,
                "line": order.line.code if order.line else "",
                "order_no": order.order_no,
                "external_no": order.external_no,
                "product": order.product.code,
                "product_name": order.product.name,
                "status": OrderStatus(order.status).label,
                "planned": q3(order.planned_quantity),
                "produced_order": q3(order.produced_quantity),
                "uom": row["uom__code"],
                "good": q3(good),
                "rejected": q3(rejected),
                "rework": q3(row["rework"] or ZERO),
                "reject_rate": ratio(rejected, good + rejected),
                "first_declaration": local(row["first"], zone),
                "last_declaration": local(row["last"], zone),
                "timezone": order.plant.timezone,
            }


# --- 2. Consumo real contra teórico -------------------------------------------------------------


def _status(theoretical: Decimal, actual: Decimal, tolerance: Decimal) -> str:
    if theoretical == 0:
        return "unplanned" if actual else "ok"
    deviation = (actual - theoretical) / theoretical * 100
    if abs(deviation) <= tolerance:
        return "ok"
    return "over" if deviation > 0 else "under"


STATUS_LABEL = {
    "ok": "Dentro de tolerancia",
    "over": "Sobreconsumo",
    "under": "Subconsumo",
    "unplanned": "No planeado",
}


def consumption_variance(scope: Scope, params: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Conciliación del Sprint 08 en lote: por ejecución (lote producido) e ingrediente, o por
    bache (ciclo) si ``by_cycle``."""
    from apps.catalog.models import Material
    from apps.inventory.services import policy_for

    by_cycle = bool(params.get("by_cycle"))
    runs_qs = (
        ProductionRun.objects.filter(
            scope.q(time_field="started_at", line="line_id", overlap_end="ended_at")
        )
        .select_related("order", "batch", "line", "plant", "product")
        .order_by("started_at", "pk")
    )
    if params.get("product"):
        runs_qs = runs_qs.filter(product_id=params["product"])
    runs = list(runs_qs)
    units = {u.code: u for u in UnitOfMeasure.objects.all()}
    tolerances: dict[Any, Decimal] = {}
    materials: dict[Any, Material] = {}
    for chunk in _chunks(runs, 500):
        ids = [r.pk for r in chunk]
        group = ["run_id", "requirement_line_no", "material_id"]
        if by_cycle:
            group.append("cycle_no")
        sums = (
            MaterialConsumption.objects.filter(run_id__in=ids)
            .values(*group)
            .annotate(
                pos=Sum("quantity", filter=Q(reverses__isnull=True)),
                neg=Sum("quantity", filter=Q(reverses__isnull=False)),
            )
        )
        actual: dict[tuple[Any, ...], Decimal] = defaultdict(Decimal)
        needed = set()
        for s in sums:
            key = tuple(s[g] for g in group)
            actual[key] += (s["pos"] or ZERO) - (s["neg"] or ZERO)
            needed.add(s["material_id"])
        for run in chunk:
            for row in run.snapshot.get("requirements") or []:
                needed.add(UUID(row["material"]["id"]))
        missing = needed - set(materials)
        materials.update(
            {m.pk: m for m in Material.objects.filter(pk__in=missing).select_related("base_uom")}
        )
        for run in chunk:
            if run.plant_id not in tolerances:
                tolerances[run.plant_id] = policy_for(run.plant).consumption_tolerance
            tolerance = tolerances[run.plant_id]
            zone = ZoneInfo(run.plant.timezone)
            order_planned = Decimal(run.snapshot["order"]["planned_quantity"])
            produced = run.good_quantity + run.rejected_quantity + run.rework_quantity
            factor = produced / order_planned if order_planned else ZERO
            assigned_factor = run.assigned_quantity / order_planned if order_planned else ZERO
            base = {
                "date": run.started_at.astimezone(zone).date(),
                "plant": run.plant.code,
                "line": run.line.code,
                "order_no": run.order.order_no,
                "batch": run.batch.code,
                "product": run.product.code,
            }
            seen_lines: set[Any] = set()
            for row in run.snapshot.get("requirements") or []:
                material = materials[UUID(row["material"]["id"])]
                unit = units.get(row["uom"], material.base_uom)
                full = to_unit(Decimal(row["quantity"]), unit, material.base_uom)
                seen_lines.add(row["line_no"])
                if by_cycle:
                    if run.line_mode != LineMode.CYCLES or not run.planned_cycles:
                        continue
                    per_cycle = full * assigned_factor / run.planned_cycles
                    cycles = sorted(
                        k[3]
                        for k in actual
                        if k[0] == run.pk and k[1] == row["line_no"] and k[3] is not None
                    )
                    for cycle_no in cycles:
                        value = actual[(run.pk, row["line_no"], material.pk, cycle_no)]
                        yield _consumption_row(
                            base, cycle_no, material, per_cycle, value, tolerance
                        )
                    continue
                value = sum(
                    (v for k, v in actual.items() if k[0] == run.pk and k[1] == row["line_no"]),
                    ZERO,
                )
                yield _consumption_row(base, None, material, full * factor, value, tolerance)
            if not by_cycle:
                extra: dict[Any, Decimal] = defaultdict(Decimal)
                for key, value in actual.items():
                    if key[0] == run.pk and (key[1] is None or key[1] not in seen_lines):
                        extra[key[2]] += value
                for material_id, value in extra.items():
                    if value:
                        yield _consumption_row(
                            base, None, materials[material_id], ZERO, value, tolerance
                        )


def _consumption_row(
    base: dict[str, Any],
    cycle_no: int | None,
    material: Any,
    theoretical: Decimal,
    actual: Decimal,
    tolerance: Decimal,
) -> dict[str, Any]:
    theoretical = q3(theoretical) or ZERO
    actual = q3(actual) or ZERO
    status = _status(theoretical, actual, tolerance)
    return {
        **base,
        "cycle_no": cycle_no,
        "material": material.code,
        "material_name": material.name,
        "uom": material.base_uom.code,
        "theoretical": theoretical,
        "actual": actual,
        "difference": actual - theoretical,
        "variance": ratio(actual - theoretical, theoretical) if theoretical else None,
        "status": STATUS_LABEL[status],
    }


# --- 3. Necesidades de materiales ---------------------------------------------------------------


def material_needs(scope: Scope, params: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Requerimientos pendientes de las órdenes abiertas (proporción no producida) contra el saldo
    disponible en la planta."""
    from apps.catalog.models import Material

    statuses = [s for s in OPEN if s != OrderStatus.DRAFT] + [OrderStatus.IN_PROGRESS]
    orders = ProductionOrder.objects.filter(status__in=statuses).filter(
        scope.q(time_field="planned_start", line="line_id")
        | Q(
            planned_start__isnull=True,
            plant_id__in=[w.plant.pk for w in scope.windows],
        )
    )
    if params.get("product"):
        orders = orders.filter(product_id=params["product"])
    units = {u.code: u for u in UnitOfMeasure.objects.all()}
    need: dict[tuple[Any, Any], Decimal] = defaultdict(Decimal)
    counts: dict[tuple[Any, Any], set[Any]] = defaultdict(set)
    materials: dict[Any, Material] = {}
    order_list = list(orders.only("pk", "plant_id", "planned_quantity", "produced_quantity"))
    for chunk in _chunks(order_list):
        by_id = {o.pk: o for o in chunk}
        reqs = list(
            OrderRequirement.objects.filter(order_id__in=by_id).select_related(
                "material__base_uom", "uom"
            )
        )
        for req in reqs:
            order = by_id[req.order_id]
            pending = max(order.planned_quantity - order.produced_quantity, ZERO)
            share = pending / order.planned_quantity if order.planned_quantity else ZERO
            base_qty = to_unit(
                req.quantity, units.get(req.uom.code, req.uom), req.material.base_uom
            )
            key = (order.plant_id, req.material_id)
            need[key] += base_qty * share
            counts[key].add(order.pk)
            materials[req.material_id] = req.material
    plants = {w.plant.pk: w.plant for w in scope.windows}
    available = {
        (row["plant_id"], row["lot__material_id"]): row["total"] or ZERO
        for row in InventoryBalance.objects.filter(
            plant_id__in=plants,
            lot__material_id__in=list(materials),
            lot__status=LotStatus.AVAILABLE,
            quantity__gt=0,
        )
        .values("plant_id", "lot__material_id")
        .annotate(total=Sum("quantity"))
    }
    for (plant_id, material_id), required in sorted(
        need.items(), key=lambda kv: (plants[kv[0][0]].code, materials[kv[0][1]].code)
    ):
        material = materials[material_id]
        stock = available.get((plant_id, material_id), ZERO)
        yield {
            "plant": plants[plant_id].code,
            "material": material.code,
            "material_name": material.name,
            "uom": material.base_uom.code,
            "orders": len(counts[(plant_id, material_id)]),
            "required": q3(required),
            "available": q3(stock),
            "shortfall": q3(max(required - stock, ZERO)),
        }


# --- 4. Inventario por ubicación ----------------------------------------------------------------


def inventory_by_location(scope: Scope, params: dict[str, Any]) -> Iterator[dict[str, Any]]:
    balances = (
        InventoryBalance.objects.filter(plant_id__in=[w.plant.pk for w in scope.windows])
        .exclude(quantity=0)
        .select_related(
            "plant",
            "location",
            "location__line",
            "lot",
            "lot__material__base_uom",
            "lot__product__base_uom",
        )
        .order_by("plant__code", "location__code", "lot__lot_code")
    )
    lines = {ln.pk for w in scope.windows if w.lines for ln in w.lines}
    if lines:
        balances = balances.filter(location__line_id__in=lines)
    for balance in balances.iterator(chunk_size=2000):
        lot = balance.lot
        item = lot.material or lot.product
        zone = ZoneInfo(balance.plant.timezone)
        yield {
            "plant": balance.plant.code,
            "location": balance.location.code,
            "location_name": balance.location.name,
            "kind": balance.location.get_kind_display(),
            "line": balance.location.line.code if balance.location.line else "",
            "item": item.code if item else "",
            "item_name": item.name if item else "",
            "lot": lot.lot_code,
            "lot_status": LotStatus(lot.status).label,
            "quantity": q3(balance.quantity),
            "uom": item.base_uom.code if item else "",
            "expiry_date": lot.expiry_date,
            "updated_at": local(balance.updated_at, zone),
        }


# --- 5. Paros ------------------------------------------------------------------------------------


def downtime(scope: Scope, params: dict[str, Any]) -> Iterator[dict[str, Any]]:
    now = timezone.now()
    events = (
        DowntimeEvent.objects.filter(superseded_by__isnull=True)
        .filter(scope.q(time_field="started_at", overlap_end="ended_at"))
        .select_related("plant", "line", "equipment", "reason")
        .order_by("started_at", "pk")
    )
    shifts: dict[Any, list[Shift]] = {}
    for event in events.iterator(chunk_size=2000):
        window = scope.window_for(event.plant_id)
        if window is None:
            continue
        zone = window.zone
        start = max(event.started_at, window.start)
        end = min(event.ended_at or now, window.end, now)
        if event.plant_id not in shifts:
            shifts[event.plant_id] = list(
                Shift.objects.filter(plant_id=event.plant_id, is_active=True)
            )
        yield {
            "plant": event.plant.code,
            "line": event.line.code,
            "equipment": event.equipment.code if event.equipment else "",
            "reason": event.reason.name if event.reason else "Sin clasificar",
            "category": event.reason.get_category_display() if event.reason else "",
            "source": event.get_source_display(),
            "shift": shift_name(shifts[event.plant_id], event.started_at, zone),
            "started_at": local(event.started_at, zone),
            "ended_at": local(event.ended_at, zone),
            "minutes": (Decimal(max(0, (end - start).total_seconds())) / 60).quantize(
                Decimal("0.1"), rounding=ROUND_HALF_UP
            ),
            "open": event.ended_at is None,
            "comment": event.comment,
        }


# --- 6. OEE ---------------------------------------------------------------------------------------


def oee(scope: Scope, params: dict[str, Any]) -> Iterator[dict[str, Any]]:
    now = timezone.now()
    for window in scope.windows:
        plant: Plant = window.plant
        lines = list(window.lines) if window.lines else scope_lines(plant, None)
        if not lines:
            continue
        state = calendar_state(plant)
        end = min(window.end, now)
        if end <= window.start:
            continue
        for period in engine.periods(plant, window.start, end, Granularity.DAY, state):
            result = engine.compute(
                plant, lines, period.start, period.end, state=state, now=now, detail=False
            )
            for item in result.inputs["lines"]:
                f = item["figures"]
                yield {
                    "date": period.key,
                    "plant": plant.code,
                    "line": item["line_code"],
                    "planned_minutes": Decimal(f["planned_seconds"]) / 60,
                    "run_minutes": Decimal(f["run_seconds"]) / 60,
                    "good": Decimal(f["good_qty"]),
                    "total": Decimal(f["total_qty"]),
                    "availability": _dec(f["availability"]),
                    "performance": _dec(f["performance"]),
                    "quality": _dec(f["quality"]),
                    "oee": _dec(f["oee"]),
                    "provisional": f["provisional"],
                }


def _dec(value: str | None) -> Decimal | None:
    return None if value is None else Decimal(value)


# --- 7. No conformidades --------------------------------------------------------------------------


def nonconformances(scope: Scope, params: dict[str, Any]) -> Iterator[dict[str, Any]]:
    items = (
        NonConformance.objects.filter(scope.q(line="batch__run__line_id"))
        .select_related("plant", "batch", "opened_by", "closed_by")
        .order_by("created_at", "pk")
    )
    if params.get("severity"):
        items = items.filter(severity=params["severity"])
    if params.get("status"):
        items = items.filter(status=params["status"])
    now = timezone.now()
    for nc in items.iterator(chunk_size=2000):
        zone = ZoneInfo(nc.plant.timezone)
        end = nc.closed_at or now
        yield {
            "code": nc.code,
            "plant": nc.plant.code,
            "batch": nc.batch.code if nc.batch_id else "",
            "severity": Severity(nc.severity).label,
            "status": NonConformanceStatus(nc.status).label,
            "disposition": nc.get_disposition_display() if nc.disposition else "",
            "description": nc.description,
            "opened_at": local(nc.created_at, zone),
            "opened_by": nc.opened_by.username if nc.opened_by else "",
            "closed_at": local(nc.closed_at, zone),
            "days_open": Decimal((end - nc.created_at).total_seconds() / 86400).quantize(
                Decimal("0.1"), rounding=ROUND_HALF_UP
            ),
        }


# --- 8. Cumplimiento del plan --------------------------------------------------------------------


def plan_compliance(scope: Scope, params: dict[str, Any]) -> Iterator[dict[str, Any]]:
    now = timezone.now()
    completed = {
        row["order_id"]: row["at"]
        for row in OrderStatusHistory.objects.filter(to_status=OrderStatus.COMPLETED)
        .values("order_id")
        .annotate(at=Max("created_at"))
    }
    in_window_done = [
        pk for pk, at in completed.items() if any(w.start <= at < w.end for w in scope.windows)
    ]
    orders = (
        ProductionOrder.objects.exclude(status=OrderStatus.CANCELLED)
        .filter(scope.q(time_field="planned_end", line="line_id") | Q(pk__in=in_window_done))
        .filter(plant_id__in=[w.plant.pk for w in scope.windows])
        .select_related("plant", "line", "product", "uom")
        .order_by("planned_end", "order_no")
    )
    if params.get("product"):
        orders = orders.filter(product_id=params["product"])
    for order in orders.iterator(chunk_size=2000):
        zone = ZoneInfo(order.plant.timezone)
        done_at = completed.get(order.pk)
        if order.planned_end is None:
            on_time = ""
        elif done_at is not None:
            on_time = "Sí" if done_at <= order.planned_end else "No"
        else:
            on_time = "No" if order.planned_end < now else "Pendiente"
        share = (
            min(order.produced_quantity / order.planned_quantity, Decimal(1)).quantize(RATIO)
            if order.planned_quantity
            else None
        )
        yield {
            "plant": order.plant.code,
            "line": order.line.code if order.line else "",
            "order_no": order.order_no,
            "external_no": order.external_no,
            "product": order.product.code,
            "status": OrderStatus(order.status).label,
            "planned": q3(order.planned_quantity),
            "produced": q3(order.produced_quantity),
            "uom": order.uom.code,
            "quantity_share": share,
            "planned_end": local(order.planned_end, zone),
            "completed_at": local(done_at, zone),
            "on_time": on_time,
        }


REPORTS: dict[str, Report] = {
    r.code: r
    for r in (
        Report(
            "production_by_order",
            1,
            "Producción por orden",
            "Cantidades declaradas por orden en el periodo, con rechazo y reproceso.",
            (
                ("plant", "Planta"),
                ("line", "Línea"),
                ("order_no", "Orden"),
                ("external_no", "Orden ERP"),
                ("product", "Producto"),
                ("product_name", "Nombre del producto"),
                ("status", "Estado"),
                ("planned", "Planeado"),
                ("produced_order", "Producido (orden)"),
                ("uom", "Unidad"),
                ("good", "Bueno en el periodo"),
                ("rejected", "Rechazo"),
                ("rework", "Reproceso"),
                ("reject_rate", "Tasa de rechazo"),
                ("first_declaration", "Primera declaración"),
                ("last_declaration", "Última declaración"),
                ("timezone", "Zona horaria"),
            ),
            production_by_order,
            extra=(PRODUCT,),
        ),
        Report(
            "consumption_variance",
            1,
            "Consumo real contra teórico",
            "Por orden, fecha, ingrediente y lote producido (o por bache). Teórico = "
            "requerimiento de la orden escalado a lo producido.",
            (
                ("date", "Fecha"),
                ("plant", "Planta"),
                ("line", "Línea"),
                ("order_no", "Orden"),
                ("batch", "Lote producido"),
                ("cycle_no", "Bache"),
                ("product", "Producto"),
                ("material", "Ingrediente"),
                ("material_name", "Nombre del ingrediente"),
                ("uom", "Unidad"),
                ("theoretical", "Teórico"),
                ("actual", "Real"),
                ("difference", "Diferencia"),
                ("variance", "Variación"),
                ("status", "Estado"),
            ),
            consumption_variance,
            extra=(PRODUCT, Param("by_cycle", "bool", "Detalle por bache")),
        ),
        Report(
            "material_needs",
            1,
            "Necesidades de materiales",
            "Requerimientos pendientes de las órdenes abiertas contra el saldo disponible.",
            (
                ("plant", "Planta"),
                ("material", "Material"),
                ("material_name", "Nombre"),
                ("uom", "Unidad"),
                ("orders", "Órdenes"),
                ("required", "Requerido pendiente"),
                ("available", "Disponible"),
                ("shortfall", "Faltante"),
            ),
            material_needs,
            extra=(PRODUCT,),
        ),
        Report(
            "inventory_by_location",
            1,
            "Inventario por ubicación",
            "Saldos actuales por ubicación y lote (al corte de la generación).",
            (
                ("plant", "Planta"),
                ("location", "Ubicación"),
                ("location_name", "Nombre de la ubicación"),
                ("kind", "Tipo"),
                ("line", "Línea"),
                ("item", "Material o producto"),
                ("item_name", "Nombre"),
                ("lot", "Lote"),
                ("lot_status", "Estado del lote"),
                ("quantity", "Cantidad"),
                ("uom", "Unidad"),
                ("expiry_date", "Vencimiento"),
                ("updated_at", "Actualizado"),
            ),
            inventory_by_location,
            snapshot=True,
        ),
        Report(
            "downtime",
            1,
            "Paros",
            "Paros vigentes que se cruzan con el periodo, con motivo, equipo y turno.",
            (
                ("plant", "Planta"),
                ("line", "Línea"),
                ("equipment", "Equipo"),
                ("reason", "Motivo"),
                ("category", "Categoría"),
                ("source", "Fuente"),
                ("shift", "Turno"),
                ("started_at", "Inicio"),
                ("ended_at", "Fin"),
                ("minutes", "Minutos en el periodo"),
                ("open", "Abierto"),
                ("comment", "Comentario"),
            ),
            downtime,
        ),
        Report(
            "oee",
            1,
            "OEE por día y línea",
            "Disponibilidad, rendimiento, calidad y OEE por día local y línea (oee-v1).",
            (
                ("date", "Fecha"),
                ("plant", "Planta"),
                ("line", "Línea"),
                ("planned_minutes", "Minutos planificados"),
                ("run_minutes", "Minutos en marcha"),
                ("good", "Bueno"),
                ("total", "Total"),
                ("availability", "Disponibilidad"),
                ("performance", "Rendimiento"),
                ("quality", "Calidad"),
                ("oee", "OEE"),
                ("provisional", "Provisional"),
            ),
            oee,
        ),
        Report(
            "nonconformances",
            1,
            "No conformidades",
            "No conformidades abiertas en el periodo, con severidad, estado y días abiertas.",
            (
                ("code", "Código"),
                ("plant", "Planta"),
                ("batch", "Lote"),
                ("severity", "Severidad"),
                ("status", "Estado"),
                ("disposition", "Disposición"),
                ("description", "Descripción"),
                ("opened_at", "Abierta"),
                ("opened_by", "Abierta por"),
                ("closed_at", "Cerrada"),
                ("days_open", "Días abierta"),
            ),
            nonconformances,
            extra=(
                Param("severity", "choice", "Severidad", choices=tuple(Severity.values)),
                Param("status", "choice", "Estado", choices=tuple(NonConformanceStatus.values)),
            ),
        ),
        Report(
            "plan_compliance",
            1,
            "Cumplimiento del plan",
            "Órdenes con fin planeado o terminadas en el periodo: cantidad y fecha.",
            (
                ("plant", "Planta"),
                ("line", "Línea"),
                ("order_no", "Orden"),
                ("external_no", "Orden ERP"),
                ("product", "Producto"),
                ("status", "Estado"),
                ("planned", "Planeado"),
                ("produced", "Producido"),
                ("uom", "Unidad"),
                ("quantity_share", "Cumplimiento de cantidad"),
                ("planned_end", "Fin planeado"),
                ("completed_at", "Terminada"),
                ("on_time", "A tiempo"),
            ),
            plan_compliance,
            extra=(PRODUCT,),
        ),
    )
}
