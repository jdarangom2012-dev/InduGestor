"""Validación de filas contra las reglas y la base de datos (solo lectura de maestros).

Produce un plan por fila: válida o inválida, operación (crear/actualizar), registro existente
y su versión, datos normalizados (solo campos permitidos) y todos los errores detectables.
La misma función se usa al validar y, dentro de la transacción, al ejecutar.
"""

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models.functions import Lower
from django.utils import timezone

from ..conversion import ConversionError, parse_quantity
from ..dependencies import protected_dependencies
from ..models import (
    SHELF_LIFE_MAX,
    AlternateCode,
    Material,
    MaterialCategory,
    MaterialType,
    Product,
    ProductCategory,
    UnitOfMeasure,
)
from ..validators import clean_code, clean_single_line, clean_text
from .parser import ParsedFile

MATERIAL_REQUIRED = ("code", "name", "base_uom", "material_type", "lot_control", "expiry_control")
MATERIAL_OPTIONAL = (
    "description",
    "category_code",
    "shelf_life_days",
    "alternate_system",
    "alternate_code",
)
PRODUCT_REQUIRED = ("code", "name", "base_uom", "lot_control", "expiry_control")
PRODUCT_OPTIONAL = (
    "description",
    "category_code",
    "shelf_life_days",
    "presentation_description",
    "presentation_quantity",
    "presentation_uom",
    "alternate_system",
    "alternate_code",
)
COLUMNS = {
    "materials": (MATERIAL_REQUIRED, MATERIAL_OPTIONAL),
    "products": (PRODUCT_REQUIRED, PRODUCT_OPTIONAL),
}
BOOLEANS = {"true": True, "1": True, "false": False, "0": False}


@dataclass
class RowPlan:
    number: int
    identifier: str = ""
    data: dict[str, Any] = field(default_factory=dict)
    errors: list[dict[str, str]] = field(default_factory=list)
    operation: str = ""
    target_id: UUID | None = None
    target_updated_at: datetime | None = None

    @property
    def valid(self) -> bool:
        return not self.errors

    def error(self, field_name: str, code: str, message: str) -> None:
        self.errors.append({"field": field_name, "code": code, "message": message})


@dataclass
class Context:
    """Datos de referencia de la empresa, leídos una sola vez (sin N+1)."""

    company_id: UUID
    kind: str
    items: dict[str, Any]  # código en minúsculas → registro existente
    categories: dict[str, Any]
    units: dict[str, UnitOfMeasure]
    alternates: dict[tuple[str, str], list[AlternateCode]]


def model_for(kind: str) -> type[Material | Product]:
    return Material if kind == "materials" else Product


def load_context(company_id: UUID, kind: str, codes: set[str], lock: bool = False) -> Context:
    model = model_for(kind)
    category_model = MaterialCategory if kind == "materials" else ProductCategory
    queryset = model.objects.filter(company_id=company_id).annotate(code_lower=Lower("code"))
    queryset = queryset.filter(code_lower__in=codes)
    if lock:
        queryset = queryset.select_for_update(of=("self",))
    items = {item.code_lower: item for item in queryset}
    categories = {
        category.code.lower(): category
        for category in category_model.objects.filter(company_id=company_id)
    }
    units = {unit.code.lower(): unit for unit in UnitOfMeasure.objects.select_related("dimension")}
    owner_kind = "material" if kind == "materials" else "product"
    alternates: dict[tuple[str, str], list[AlternateCode]] = {}
    for code in AlternateCode.objects.filter(
        company_id=company_id, catalog_type=owner_kind, is_active=True
    ):
        alternates.setdefault((code.system.lower(), code.code.lower()), []).append(code)
    return Context(company_id, kind, items, categories, units, alternates)


def _bool(plan: RowPlan, values: dict[str, str], name: str) -> bool | None:
    raw = values.get(name, "").strip().lower()
    if raw not in BOOLEANS:
        plan.error(name, "invalid_boolean", "Usa true/false o 1/0.")
        return None
    return BOOLEANS[raw]


def _text(
    plan: RowPlan,
    values: dict[str, str],
    name: str,
    max_length: int,
    *,
    required: bool,
    multiline: bool = False,
) -> str | None:
    raw = values.get(name, "")
    try:
        if not required and not raw.strip():
            return ""
        if multiline:
            return clean_text(raw, max_length, required=required, label="El campo")
        return clean_single_line(raw, max_length, label="El campo")
    except DjangoValidationError as error:
        plan.error(name, error.code or "invalid", error.messages[0])
        return None


def _unit(
    plan: RowPlan, ctx: Context, values: dict[str, str], name: str, *, required: bool
) -> UnitOfMeasure | None:
    raw = values.get(name, "").strip()
    if not raw:
        if required:
            plan.error(name, "required", "La unidad es obligatoria.")
        return None
    unit = ctx.units.get(raw.lower())
    if unit is None:
        plan.error(name, "unknown_unit", f"La unidad «{raw}» no existe.")
        return None
    if not unit.is_active:
        plan.error(name, "inactive_unit", f"La unidad «{unit.code}» está inactiva.")
        return None
    return unit


def plan_rows(parsed: ParsedFile, ctx: Context) -> list[RowPlan]:
    header = set(parsed.header)
    plans: list[RowPlan] = []
    first_seen: dict[str, int] = {}
    alternate_seen: dict[tuple[str, str], int] = {}
    for row in parsed.rows:
        plan = RowPlan(number=row.number)
        plans.append(plan)
        if row.error:
            plan.error("row", "column_count", row.error)
            continue
        plan_row(plan, row.values, header, ctx)
        key = plan.identifier.lower()
        if key:
            if key in first_seen:
                plan.error(
                    "code",
                    "duplicate_in_file",
                    f"Código repetido (ya aparece en la fila {first_seen[key]}).",
                )
            else:
                first_seen[key] = plan.number
        pair = plan.data.get("alternate_system"), plan.data.get("alternate_code")
        if pair[0] and pair[1]:
            pair_key = (str(pair[0]).lower(), str(pair[1]).lower())
            if pair_key in alternate_seen:
                plan.error(
                    "alternate_code",
                    "duplicate_in_file",
                    f"Código alterno repetido (ya aparece en la fila {alternate_seen[pair_key]}).",
                )
            else:
                alternate_seen[pair_key] = plan.number
    return plans


def plan_row(plan: RowPlan, values: dict[str, str], header: set[str], ctx: Context) -> None:
    kind = ctx.kind
    data: dict[str, Any] = {}
    # Código y coincidencia existente.
    try:
        code = clean_code(values.get("code", ""))
        plan.identifier = code
        data["code"] = code
    except DjangoValidationError as error:
        plan.identifier = values.get("code", "").strip()[:50]
        plan.error("code", error.code or "invalid_code", error.messages[0])
        code = ""
    existing = ctx.items.get(code.lower()) if code else None
    if existing is not None and not existing.is_active:
        plan.error(
            "code", "inactive_record", "El registro existe pero está inactivo; actívalo primero."
        )
    name = _text(plan, values, "name", 200, required=True)
    if name is not None:
        data["name"] = name
    if "description" in header:
        description = _text(plan, values, "description", 2000, required=False, multiline=True)
        if description is not None:
            data["description"] = description
    unit = _unit(plan, ctx, values, "base_uom", required=True)
    if unit is not None:
        data["base_uom"] = unit.code
        if (
            existing is not None
            and existing.base_uom_id != unit.pk
            and protected_dependencies(existing)
        ):
            plan.error("base_uom", "base_uom_locked", "La unidad base ya no puede cambiar.")
    if kind == "materials":
        material_type = values.get("material_type", "").strip()
        if material_type not in MaterialType.values:
            plan.error(
                "material_type",
                "invalid_choice",
                "Tipo no válido: " + ", ".join(MaterialType.values) + ".",
            )
        else:
            data["material_type"] = material_type
    lot = _bool(plan, values, "lot_control")
    expiry = _bool(plan, values, "expiry_control")
    if lot is not None:
        data["lot_control"] = lot
    if expiry is not None:
        data["expiry_control"] = expiry
    shelf_raw = values.get("shelf_life_days", "").strip() if "shelf_life_days" in header else ""
    shelf: int | None = None
    if shelf_raw:
        if not shelf_raw.isdigit() or not 1 <= int(shelf_raw) <= SHELF_LIFE_MAX:
            plan.error("shelf_life_days", "out_of_range", f"Usa un entero de 1 a {SHELF_LIFE_MAX}.")
        else:
            shelf = int(shelf_raw)
    if (
        expiry is True
        and shelf is None
        and not any(e["field"] == "shelf_life_days" for e in plan.errors)
    ):
        plan.error(
            "shelf_life_days",
            "required",
            "Con control de vencimiento, la vida útil es obligatoria.",
        )
    if expiry is False and shelf is not None:
        plan.error(
            "shelf_life_days", "not_allowed", "Sin control de vencimiento, la vida útil va vacía."
        )
    if expiry is not None:
        data["shelf_life_days"] = shelf
    if "category_code" in header:
        raw = values.get("category_code", "").strip()
        if raw:
            category = ctx.categories.get(raw.lower())
            if category is None:
                plan.error("category_code", "unknown_category", f"La categoría «{raw}» no existe.")
            elif not category.is_active:
                plan.error(
                    "category_code",
                    "inactive_category",
                    f"La categoría «{category.code}» está inactiva.",
                )
            else:
                data["category_code"] = category.code
        else:
            data["category_code"] = None
    if kind == "products":
        plan_presentation(plan, values, header, ctx, data)
    plan_alternate(plan, values, header, ctx, data, existing)
    plan.data = data
    if existing is not None:
        plan.operation = "update"
        plan.target_id = existing.pk
        plan.target_updated_at = existing.updated_at
    else:
        plan.operation = "create"


def plan_presentation(
    plan: RowPlan, values: dict[str, str], header: set[str], ctx: Context, data: dict[str, Any]
) -> None:
    if "presentation_description" in header:
        description = _text(plan, values, "presentation_description", 200, required=False)
        if description is not None:
            data["presentation_description"] = description
    has_quantity = "presentation_quantity" in header
    has_unit = "presentation_uom" in header
    if not (has_quantity or has_unit):
        return
    raw_quantity = values.get("presentation_quantity", "").strip() if has_quantity else ""
    quantity: Decimal | None = None
    if raw_quantity:
        try:
            quantity = parse_quantity(raw_quantity, "presentation_quantity")
            if quantity <= 0:
                raise ConversionError("out_of_range", "La cantidad debe ser mayor que cero.")
        except ConversionError as error:
            plan.error("presentation_quantity", error.code, error.message)
            quantity = None
            raw_quantity = "error"
    unit = _unit(plan, ctx, values, "presentation_uom", required=False) if has_unit else None
    raw_unit = values.get("presentation_uom", "").strip() if has_unit else ""
    if bool(raw_quantity) != bool(raw_unit):
        plan.error(
            "presentation_quantity" if not raw_quantity else "presentation_uom",
            "presentation_incomplete",
            "La cantidad y la unidad de presentación van juntas.",
        )
    data["presentation_quantity"] = str(quantity) if quantity is not None else None
    data["presentation_uom"] = unit.code if unit is not None else None


def plan_alternate(
    plan: RowPlan,
    values: dict[str, str],
    header: set[str],
    ctx: Context,
    data: dict[str, Any],
    existing: Any,
) -> None:
    if "alternate_system" not in header and "alternate_code" not in header:
        return
    system = values.get("alternate_system", "").strip()
    code = values.get("alternate_code", "").strip()
    if not system and not code:
        return
    if not system or not code:
        plan.error(
            "alternate_code" if system else "alternate_system",
            "alternate_incomplete",
            "El sistema y el código alterno van juntos.",
        )
        return
    clean_system = _text(plan, values, "alternate_system", 50, required=True)
    clean_alt = _text(plan, values, "alternate_code", 100, required=True)
    if clean_system is None or clean_alt is None:
        return
    now = timezone.now()
    for current in ctx.alternates.get((clean_system.lower(), clean_alt.lower()), []):
        start = current.valid_from or current.created_at
        if current.valid_until is not None and current.valid_until <= now:
            continue
        owner_id = current.material_id or current.product_id
        if existing is None or owner_id != existing.pk or start > now:
            plan.error(
                "alternate_code",
                "alternate_code_overlap",
                "Ese sistema y código alterno ya están vigentes en otro registro.",
            )
            return
        data["alternate_existing"] = True  # ya existe en el mismo registro: no se duplica
    data["alternate_system"] = clean_system
    data["alternate_code"] = clean_alt
