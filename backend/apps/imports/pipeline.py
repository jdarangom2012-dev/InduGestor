"""Análisis de un lote: leer, normalizar, validar, resolver equivalencias y comparar.

Escribe solo el staging del lote (``StagedOrder``, ``StagedOrderLine``, ``ImportMessage``) y sus
conteos: nunca una orden. Los campos que el perfil no mapea quedan en los datos crudos de cada
línea de staging y no pasan a la orden.
"""

import hashlib
import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any

from django.db.models import Q
from django.utils import timezone

from apps.catalog.models import AlternateCode, Material, Product, UnitOfMeasure
from apps.orders.models import ProductionOrder
from apps.organization.models import Plant, ProductionLine
from apps.recipes.scaling import q, to_unit

from . import transforms
from .definition import DETAIL_TARGETS, HEADER_TARGETS
from .models import (
    BatchStatus,
    CodeMapping,
    Comparison,
    ImportBatch,
    ImportFile,
    ImportMessage,
    Severity,
    StagedOrder,
    StagedOrderLine,
    StagedStatus,
)
from .readers import Deadline, FileError, Record, read

LOT_CODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_./-]{0,59}")

QTY_MAX = Decimal("1e17")


def canonical_hash(data: Any) -> str:
    text = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()


@dataclass
class Issue:
    severity: str
    code: str
    message: str
    field: str = ""
    row: int | None = None
    file: ImportFile | None = None


@dataclass
class Evaluated:
    values: dict[str, Any] = field(default_factory=dict)
    texts: dict[str, str | None] = field(default_factory=dict)
    issues: list[Issue] = field(default_factory=list)

    @property
    def has_errors(self) -> bool:
        return any(i.severity == Severity.ERROR for i in self.issues)


@dataclass
class OrderDraft:
    external_no: str
    header: Record
    file: ImportFile
    evaluated: Evaluated
    lines: list[tuple[Record, ImportFile, Evaluated]] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)


class Resolver:
    """Equivalencias con caché por lote. La importación nunca crea maestros."""

    def __init__(self, batch: ImportBatch) -> None:
        self.company_id = batch.company_id
        self.system = batch.source_system
        self.plant = batch.plant
        self.cache: dict[tuple[str, str, str], Any] = {}

    def resolve(self, kind: str, method: str, code: str) -> Any:
        key = (kind, method, code)
        if key not in self.cache:
            self.cache[key] = self._resolve(kind, method, code)
        return self.cache[key]

    def _mapping(self, kind: str, code: str) -> CodeMapping | None:
        return CodeMapping.objects.filter(
            company_id=self.company_id,
            system__iexact=self.system,
            kind=kind,
            external_code=code,
            is_active=True,
        ).first()

    def _resolve(self, kind: str, method: str, code: str) -> Any:
        if kind in ("product", "material"):
            model = Product if kind == "product" else Material
            if method == "alternate_code":
                now = timezone.now()
                found = list(
                    AlternateCode.objects.filter(
                        company_id=self.company_id,
                        catalog_type=kind,
                        system__iexact=self.system,
                        code__iexact=code,
                        is_active=True,
                    )
                    .filter(Q(valid_from__isnull=True) | Q(valid_from__lte=now))
                    .filter(Q(valid_until__isnull=True) | Q(valid_until__gt=now))
                    .values_list(f"{kind}_id", flat=True)[:2]
                )
                if len(set(found)) != 1:
                    return "ambiguous" if len(set(found)) > 1 else None
                owner_id = found[0]
                return model.objects.select_related("base_uom").filter(pk=owner_id).first()
            return (
                model.objects.select_related("base_uom")
                .filter(company_id=self.company_id, code__iexact=code)
                .first()
            )
        if kind == "unit":
            if method == "mapping":
                mapping = self._mapping("unit", code)
                return (
                    UnitOfMeasure.objects.filter(pk=mapping.internal_id).first()
                    if mapping
                    else None
                )
            return UnitOfMeasure.objects.filter(code__iexact=code).first()
        if kind == "plant":
            if method == "mapping":
                mapping = self._mapping("plant", code)
                if mapping is None:
                    return None
                return Plant.objects.filter(
                    pk=mapping.internal_id, company_id=self.company_id
                ).first()
            return Plant.objects.filter(company_id=self.company_id, code__iexact=code).first()
        if kind == "line":
            if method == "mapping":
                mapping = self._mapping("line", code)
                if mapping is None:
                    return None
                return ProductionLine.objects.filter(pk=mapping.internal_id).first()
            return ProductionLine.objects.filter(plant=self.plant, code__iexact=code).first()
        if kind == "order_type":
            mapping = self._mapping("order_type", code)
            return mapping.internal_value if mapping else None
        if kind == "recipe":
            from apps.recipes.models import Recipe

            recipes = Recipe.objects.select_related("product").filter(company_id=self.company_id)
            if method == "mapping":
                mapping = self._mapping("recipe", code)
                return recipes.filter(pk=mapping.internal_id).first() if mapping else None
            return recipes.filter(code__iexact=code).first()
        if kind == "storage_location":
            from apps.inventory.models import StorageLocation

            locations = StorageLocation.objects.filter(plant=self.plant, is_active=True)
            if method == "mapping":
                mapping = self._mapping("storage_location", code)
                return locations.filter(pk=mapping.internal_id).first() if mapping else None
            return locations.filter(code__iexact=code).first()
        return None


NOT_FOUND = {
    "product": ("unknown_product", "No hay un producto con el código «{code}»."),
    "material": ("unknown_material", "No hay un material con el código «{code}»."),
    "unit": ("unknown_unit", "No hay una unidad equivalente a «{code}»."),
    "plant": ("unknown_plant", "No hay una planta equivalente a «{code}»."),
    "line": ("unknown_line", "No hay una línea equivalente a «{code}»."),
    "order_type": ("unknown_order_type", "No hay un tipo de orden equivalente a «{code}»."),
    "recipe": ("unknown_recipe", "No hay una receta equivalente a «{code}»."),
    "storage_location": (
        "unknown_location",
        "No hay una ubicación activa de la planta equivalente a «{code}».",
    ),
}


class Analyzer:
    def __init__(self, batch: ImportBatch, definition: dict[str, Any]) -> None:
        self.batch = batch
        self.definition = definition
        self.limits = definition["limits"]
        self.resolver = Resolver(batch)
        self.issues: list[Issue] = []
        self.orphans: list[tuple[Record, ImportFile, Evaluated]] = []
        self.erp_codes: set[str] = set()

    # --- Campos -------------------------------------------------------------------------------

    def evaluate(self, record: Record, accessor: Any, role: str, file: ImportFile) -> Evaluated:
        result = Evaluated()
        specs = self.definition["fields"][role]
        targets = HEADER_TARGETS if role == "header" else DETAIL_TARGETS
        for target, spec in specs.items():
            kind = targets[target]
            name = f"{role}.{target}"
            try:
                raw = accessor.get(record, spec["source"]) if "source" in spec else None
                value = transforms.apply(
                    raw,
                    spec.get("transforms", []),
                    lambda source: accessor.get(record, source),
                    self.definition,
                )
                if value is not None:
                    transforms.check_text(value, self.limits["max_field_length"])
                typed = self.convert(kind, value)
            except transforms.FieldError as error:
                result.issues.append(
                    Issue(error.severity, error.code, error.message, name, record.row, file)
                )
                continue
            result.texts[target] = value
            for problem in transforms.validate(typed, spec.get("validations", []), value):
                result.issues.append(
                    Issue(problem.severity, problem.code, problem.message, name, record.row, file)
                )
            if kind in NOT_FOUND or target == "external_type" and "lookup" in spec:
                if value in (None, ""):
                    result.values[target] = None
                    continue
                method = spec.get("lookup") or _default_lookup(kind, target)
                lookup_kind = "order_type" if target == "external_type" else kind
                found = self.resolver.resolve(lookup_kind, method, value)
                if found is None or found == "ambiguous":
                    code, message = NOT_FOUND[lookup_kind]
                    if found == "ambiguous":
                        code, message = (
                            "ambiguous_code",
                            "El código «{code}» tiene varias equivalencias.",
                        )
                    result.issues.append(
                        Issue(
                            "error", code, message.format(code=value[:60]), name, record.row, file
                        )
                    )
                    continue
                result.values[target] = found
            else:
                result.values[target] = typed
        return result

    def convert(self, kind: str, value: str | None) -> Any:
        if value is None or value == "":
            return None if kind != "text" else value
        if kind == "decimal":
            number = transforms.to_decimal(value, self.definition["numbers"])
            if abs(number) >= QTY_MAX or number != q(number):
                raise transforms.FieldError(
                    "invalid_decimal", "La cantidad admite hasta 6 decimales y 17 enteros."
                )
            return number
        if kind == "integer":
            text = value.strip()
            if text.isdigit():
                return int(text)
            # Sprint 08: un ERP puede enviar enteros con decimales en cero («2.000»).
            try:
                number = transforms.to_decimal(text, self.definition["numbers"])
            except transforms.FieldError:
                number = None
            if number is None or number < 0 or number != number.to_integral_value():
                raise transforms.FieldError("invalid_integer", f"«{value[:20]}» no es un entero.")
            return int(number)
        if kind == "datetime":
            try:
                parsed = datetime.fromisoformat(value)
                if parsed.tzinfo is not None:
                    return parsed
            except ValueError:
                pass
            dates = self.definition["dates"]
            return transforms.to_datetime(value, dates["format"], dates["timezone"])
        return value

    # --- Lectura y agrupación ------------------------------------------------------------------

    def classify(self, records: list[Record], accessor: Any, file: ImportFile) -> None:
        spec = self.definition.get("records")
        fmt = self.definition["format"]
        for record in records:
            if record.kind:
                continue
            if fmt in ("json", "xml"):
                continue
            if spec and "type_field" in spec:
                value = (accessor.get(record, spec["type_field"]) or "").strip()
                expected = {role: spec[role] for role in ("header", "detail") if role in spec}
                if file.role == "header":
                    expected = {k: v for k, v in expected.items() if k == "header"}
                elif file.role == "detail":
                    expected = {k: v for k, v in expected.items() if k == "detail"}
                kind = next((k for k, v in expected.items() if v == value), None)
                if kind is None:
                    if not expected:
                        record.kind = file.role
                        continue
                    self.issues.append(
                        Issue(
                            "error",
                            "unknown_record_type",
                            f"Tipo de registro «{value[:30]}» no esperado.",
                            "records.type_field",
                            record.row,
                            file,
                        )
                    )
                    record.kind = "skip"
                    continue
                record.kind = kind
            elif file.role in ("header", "detail"):
                record.kind = file.role
            else:
                record.kind = "flat"

    def run(self, files: list[tuple[ImportFile, bytes]]) -> None:
        deadline = Deadline(self.limits["max_seconds"])
        loaded: list[tuple[ImportFile, list[Record], Any]] = []
        for file, content in files:
            try:
                records, accessor = read(content, file.role, self.definition, deadline)
            except FileError as error:
                self.issues.append(Issue("error", error.code, error.message, "", error.row, file))
                self.finish([], blocking=True)
                return
            self.classify(records, accessor, file)
            loaded.append((file, records, accessor))
        try:
            orders = self.group(loaded, deadline)
        except FileError as error:
            self.issues.append(Issue("error", error.code, error.message, "", error.row))
            self.finish([], blocking=True)
            return
        self.finish(orders, blocking=False)

    def group(
        self, loaded: list[tuple[ImportFile, list[Record], Any]], deadline: Deadline
    ) -> list[OrderDraft]:
        orders: dict[str, OrderDraft] = {}
        by_record: dict[int, OrderDraft] = {}
        pending_details: list[tuple[Record, ImportFile, Evaluated]] = []
        for file, records, accessor in loaded:
            for record in records:
                deadline.check()
                if record.kind == "header":
                    evaluated = self.evaluate(record, accessor, "header", file)
                    self._add_header(orders, by_record, record, file, evaluated)
                elif record.kind == "flat":
                    header = self.evaluate(record, accessor, "header", file)
                    detail = self.evaluate(record, accessor, "detail", file)
                    number = header.texts.get("external_no") or ""
                    if number in orders:
                        draft = orders[number]
                        if _header_key(draft.evaluated) != _header_key(header):
                            detail.issues.append(
                                Issue(
                                    "error",
                                    "header_mismatch",
                                    "Los datos de cabecera no coinciden con las filas "
                                    "anteriores de la misma orden.",
                                    "header",
                                    record.row,
                                    file,
                                )
                            )
                        detail.issues.extend(i for i in header.issues if i.severity == "error")
                    else:
                        self._add_header(orders, by_record, record, file, header)
                    if number in orders:
                        detail.texts["external_no"] = number
                        orders[number].lines.append((record, file, detail))
                    else:
                        pending_details.append((record, file, detail))
                elif record.kind == "detail":
                    evaluated = self.evaluate(record, accessor, "detail", file)
                    if record.parent is not None:
                        parent = by_record.get(id(record.parent))
                        if parent is not None:
                            evaluated.texts["external_no"] = parent.external_no
                            parent.lines.append((record, file, evaluated))
                            continue
                    pending_details.append((record, file, evaluated))
        for record, file, evaluated in pending_details:
            number = evaluated.texts.get("external_no") or ""
            draft = orders.get(number)
            if draft is None:
                if record.kind == "flat":
                    continue  # la cabecera inválida ya se informó
                self.issues.append(
                    Issue(
                        "error",
                        "orphan_detail",
                        f"El componente no tiene cabecera (orden «{number[:40]}»).",
                        "detail.external_no",
                        record.row,
                        file,
                    )
                )
                evaluated.issues.append(Issue("error", "orphan_detail", "Sin cabecera."))
                self.orphans.append((record, file, evaluated))
                continue
            draft.lines.append((record, file, evaluated))
        return list(orders.values())

    def _add_header(
        self,
        orders: dict[str, OrderDraft],
        by_record: dict[int, OrderDraft],
        record: Record,
        file: ImportFile,
        evaluated: Evaluated,
    ) -> None:
        number = evaluated.texts.get("external_no") or ""
        if not number:
            self.issues.append(
                Issue(
                    "error",
                    "missing_external_no",
                    "La cabecera no tiene número externo.",
                    "header.external_no",
                    record.row,
                    file,
                )
            )
            return
        if len(number) > 60:
            self.issues.append(
                Issue(
                    "error",
                    "too_long",
                    "El número externo supera 60 caracteres.",
                    "header.external_no",
                    record.row,
                    file,
                )
            )
            return
        if number in orders:
            orders[number].issues.append(
                Issue(
                    "error",
                    "duplicate_external_no",
                    f"La orden «{number[:40]}» aparece más de una vez en el archivo.",
                    "header.external_no",
                    record.row,
                    file,
                )
            )
            return
        draft = OrderDraft(number, record, file, evaluated)
        orders[number] = draft
        by_record[id(record)] = draft

    # --- Reglas de la orden ----------------------------------------------------------------------

    def check_order(self, draft: OrderDraft) -> dict[str, Any] | None:
        """Datos normalizados de la orden, o ``None`` si tiene errores."""
        values = draft.evaluated.values
        issues = draft.issues
        issues.extend(draft.evaluated.issues)
        row, file = draft.header.row, draft.file

        def error(code: str, message: str, name: str = "") -> None:
            issues.append(Issue("error", code, message, name, row, file))

        product: Product | None = values.get("product")
        uom: UnitOfMeasure | None = values.get("uom")
        quantity = values.get("quantity")
        if product is not None and not product.is_active:
            error(
                "inactive_product", f"El producto {product.code} está inactivo.", "header.product"
            )
        if quantity is not None and quantity <= 0:
            error("invalid_quantity", "La cantidad debe ser mayor que cero.", "header.quantity")
        if (
            product is not None
            and uom is not None
            and (not uom.is_active or uom.dimension_id != product.base_uom.dimension_id)
        ):
            error(
                "uom_not_convertible",
                f"La unidad {uom.code} no es convertible a la del producto.",
                "header.uom",
            )
        plant = values.get("plant")
        if plant is not None and plant.pk != self.batch.plant_id:
            error(
                "plant_mismatch", "La planta del archivo no es la planta elegida.", "header.plant"
            )
        line = values.get("line")
        if line is not None and (line.plant_id != self.batch.plant_id or not line.is_active):
            error(
                "line_not_in_plant",
                "La línea no pertenece a la planta o está inactiva.",
                "header.line",
            )
        start, end = values.get("planned_start"), values.get("planned_end")
        if start is not None and end is not None and end <= start:
            error(
                "invalid_dates",
                "El fin planeado debe ser posterior al inicio.",
                "header.planned_end",
            )
        priority = values.get("priority")
        if priority is not None and not 1 <= priority <= 9:
            error("invalid_priority", "La prioridad va de 1 a 9.", "header.priority")
        extra = self._optional_header(draft, values, product, quantity, uom, line, start, error)
        if not draft.lines:
            error("no_details", "La orden no tiene componentes.", "detail")
        lines_data: list[dict[str, Any]] = []
        seen: dict[str, int] = {}
        total = Decimal(0)
        sum_ok = uom is not None
        for record, line_file, evaluated in draft.lines:
            issues.extend(evaluated.issues)
            mat: Material | None = evaluated.values.get("material")
            line_uom: UnitOfMeasure | None = evaluated.values.get("uom")
            line_qty = evaluated.values.get("quantity")

            def line_error(
                code: str,
                message: str,
                name: str,
                record: Record = record,
                line_file: ImportFile = line_file,
                evaluated: Evaluated = evaluated,
            ) -> None:
                issue = Issue("error", code, message, name, record.row, line_file)
                issues.append(issue)
                evaluated.issues.append(issue)

            if mat is not None and not mat.is_active:
                line_error(
                    "inactive_material", f"El material {mat.code} está inactivo.", "detail.material"
                )
            if line_qty is not None and line_qty <= 0:
                line_error(
                    "invalid_quantity", "La cantidad debe ser mayor que cero.", "detail.quantity"
                )
            if (
                mat is not None
                and line_uom is not None
                and (not line_uom.is_active or line_uom.dimension_id != mat.base_uom.dimension_id)
            ):
                line_error(
                    "uom_not_convertible",
                    f"La unidad {line_uom.code} no es convertible a la del material.",
                    "detail.uom",
                )
            digest = canonical_hash(record.raw)
            if digest in seen:
                severity = self.definition["duplicate_line"]
                message = f"Línea idéntica a la fila {seen[digest]}."
                issues.append(
                    Issue(severity, "duplicate_line", message, "detail", record.row, line_file)
                )
                if severity == "error":
                    evaluated.issues.append(Issue("error", "duplicate_line", message))
            seen.setdefault(digest, record.row)
            if uom is not None and line_uom is not None and line_qty is not None:
                if line_uom.dimension_id == uom.dimension_id:
                    total += to_unit(line_qty, line_uom, uom)
                else:
                    sum_ok = False
            else:
                sum_ok = False
            line_data = {
                "position": evaluated.texts.get("position") or "",
                "material": _ref(mat),
                "external_code": evaluated.texts.get("material") or "",
                "description": (evaluated.texts.get("description") or "")[:200],
                "quantity": _text(line_qty),
                "uom": _ref(line_uom),
                "source_row": record.row,
                "hash": digest,
            }
            line_data.update(self._optional_detail(evaluated, line_error))
            lines_data.append(line_data)
        check = self.definition["sum_check"]
        if check["enabled"] and sum_ok and quantity is not None and draft.lines:
            tolerance = quantity * Decimal(str(check["tolerance_percent"])) / 100
            difference = q(total) - quantity
            if abs(difference) > tolerance:
                issues.append(
                    Issue(
                        check["severity"],
                        "sum_mismatch",
                        f"La suma de componentes ({_text(q(total))} {uom.code}) no coincide con "  # type: ignore[union-attr]
                        f"la cantidad ({_text(quantity)}).",
                        "header.quantity",
                        row,
                        file,
                    )
                )
        if any(i.severity == Severity.ERROR for i in issues):
            return None
        return {
            "external_no": draft.external_no,
            "external_type": values.get("external_type")
            or draft.evaluated.texts.get("external_type")
            or "",
            "product": _ref(product),
            "quantity": _text(quantity),
            "uom": _ref(uom),
            "line": _ref(line),
            "planned_start": start.isoformat() if start else None,
            "planned_end": end.isoformat() if end else None,
            "priority": priority,
            **extra,
            "lines": [{k: v for k, v in item.items() if k != "hash"} for item in lines_data],
        }

    # --- Destinos opcionales (Sprint 08) -------------------------------------------------------
    # Una clave solo aparece si el perfil asigna el destino: así el hash de contenido de los
    # perfiles del Sprint 06 no cambia y una reimportación sigue siendo «sin cambios».

    def _mapped(self, role: str, target: str) -> bool:
        return target in self.definition["fields"].get(role, {})

    def _optional_header(
        self,
        draft: OrderDraft,
        values: dict[str, Any],
        product: Product | None,
        quantity: Decimal | None,
        uom: UnitOfMeasure | None,
        line: ProductionLine | None,
        start: datetime | None,
        error: Any,
    ) -> dict[str, Any]:
        from apps.execution.models import Batch
        from apps.execution.services import expected_cycles
        from apps.recipes.services import eligible_versions

        extra: dict[str, Any] = {}
        if self._mapped("header", "erp_batch_code"):
            code = (draft.evaluated.texts.get("erp_batch_code") or "").strip()
            extra["erp_batch_code"] = code
            if code:
                if not LOT_CODE.fullmatch(code):
                    error(
                        "invalid_batch_code",
                        "El lote del ERP admite letras, dígitos, punto, guion, barra y guion "
                        "bajo (hasta 60).",
                        "header.erp_batch_code",
                    )
                elif code.lower() in self.erp_codes:
                    error(
                        "batch_code_taken",
                        f"El lote del ERP «{code}» se repite en el archivo.",
                        "header.erp_batch_code",
                    )
                elif (
                    Batch.objects.filter(plant=self.batch.plant, code__iexact=code).exists()
                    or ProductionOrder.objects.filter(
                        plant=self.batch.plant, erp_batch_code__iexact=code
                    )
                    .exclude(source_system=self.batch.source_system, external_no=draft.external_no)
                    .exists()
                ):
                    error(
                        "batch_code_taken",
                        f"El lote del ERP «{code}» ya existe en la planta.",
                        "header.erp_batch_code",
                    )
                self.erp_codes.add(code.lower())
        if self._mapped("header", "planned_cycles"):
            cycles = values.get("planned_cycles")
            extra["erp_planned_cycles"] = cycles
            if cycles is not None and cycles < 1:
                error("invalid_cycles", "Los baches deben ser 1 o más.", "header.planned_cycles")
            elif cycles is not None and line is not None and quantity and uom is not None:
                expected = expected_cycles(line, quantity, uom)
                if expected is not None and expected != cycles:
                    draft.issues.append(
                        Issue(
                            "warning",
                            "cycles_mismatch",
                            f"El ERP indica {cycles} baches; con la capacidad del equipo son "
                            f"{expected}.",
                            "header.planned_cycles",
                            draft.header.row,
                            draft.file,
                        )
                    )
        if self._mapped("header", "recipe"):
            recipe = values.get("recipe")
            extra["erp_recipe_code"] = draft.evaluated.texts.get("recipe") or ""
            extra["recipe_version"] = None
            if recipe is not None and product is not None:
                if recipe.product_id != product.pk:
                    error(
                        "recipe_product_mismatch",
                        f"La receta {recipe.code} no es del producto {product.code}.",
                        "header.recipe",
                    )
                else:
                    day = (start or timezone.now()).date()
                    version = eligible_versions(product.pk, day).filter(recipe=recipe).first()
                    if version is None:
                        error(
                            "no_eligible_recipe_version",
                            f"La receta {recipe.code} no tiene una versión aprobada y vigente.",
                            "header.recipe",
                        )
                    else:
                        extra["recipe_version"] = {
                            "id": str(version.pk),
                            "recipe_code": recipe.code,
                            "version_no": version.version_no,
                        }
        if self._mapped("header", "storage_location"):
            extra["destination_location"] = _ref(values.get("storage_location"))
        return extra

    def _optional_detail(self, evaluated: Evaluated, line_error: Any) -> dict[str, Any]:
        extra: dict[str, Any] = {}
        if self._mapped("detail", "lot"):
            lot = (evaluated.texts.get("lot") or "").strip()
            if len(lot) > 60:
                line_error(
                    "invalid_lot", "El lote previsto admite hasta 60 caracteres.", "detail.lot"
                )
            extra["planned_lot"] = lot
        if self._mapped("detail", "phase"):
            phase = (evaluated.texts.get("phase") or "").strip()
            if len(phase) > 40:
                line_error("invalid_phase", "La fase admite hasta 40 caracteres.", "detail.phase")
            extra["phase"] = phase
        if self._mapped("detail", "storage_location"):
            extra["location"] = _ref(evaluated.values.get("storage_location"))
        return extra

    # --- Escritura del staging ----------------------------------------------------------------------

    def finish(self, drafts: list[OrderDraft], *, blocking: bool) -> None:
        batch = self.batch
        staged_orders: list[StagedOrder] = []
        staged_lines: list[StagedOrderLine] = []
        messages: list[ImportMessage] = []
        counts: dict[str, int] = defaultdict(int)
        existing = {
            o.external_no: o
            for o in ProductionOrder.objects.filter(
                company_id=batch.company_id,
                source_system=batch.source_system,
                external_no__in=[d.external_no for d in drafts],
            )
        }
        for draft in drafts:
            data = self.check_order(draft)
            content_hash = order_hash(data) if data is not None else ""
            staged = StagedOrder(
                company_id=batch.company_id,
                batch=batch,
                external_no=draft.external_no,
                data=data or {},
                raw=draft.header.raw,
                content_hash=content_hash,
                status=StagedStatus.VALID if data is not None else StagedStatus.INVALID,
                source_file=draft.file,
                source_row=draft.header.row,
            )
            current = existing.get(draft.external_no)
            if data is not None:
                staged.comparison = compare(current, content_hash)
                if current is not None:
                    staged.target_order_id = current.pk
                    staged.target_updated_at = current.updated_at
                counts[staged.comparison] += 1
                if staged.comparison == Comparison.CONFLICT:
                    draft.issues.append(
                        Issue(
                            "error",
                            "order_conflict",
                            f"La orden ya existe como {current.order_no} en estado "  # type: ignore[union-attr]
                            f"«{current.get_status_display()}» y no se modifica por importación.",  # type: ignore[union-attr]
                            "header.external_no",
                            draft.header.row,
                            draft.file,
                        )
                    )
            counts["valid" if data is not None else "invalid"] += 1
            staged_orders.append(staged)
            for record, file, evaluated in draft.lines:
                staged_lines.append(_staged_line(batch, staged, record, file, evaluated))
            for issue in draft.issues:
                messages.append(_message(batch, issue, staged))
        for record, file, evaluated in self.orphans:
            staged_lines.append(_staged_line(batch, None, record, file, evaluated))
        for issue in self.issues:
            messages.append(_message(batch, issue, None))
        StagedOrder.objects.bulk_create(staged_orders, batch_size=500)
        StagedOrderLine.objects.bulk_create(staged_lines, batch_size=1000)
        ImportMessage.objects.bulk_create(_dedupe(messages), batch_size=1000)
        counts["orders"] = len(staged_orders)
        counts["lines"] = len(staged_lines)
        counts["errors"] = sum(1 for m in messages if m.severity == Severity.ERROR)
        counts["warnings"] = sum(1 for m in messages if m.severity == Severity.WARNING)
        importable = counts[Comparison.NEW] + counts[Comparison.CHANGED]
        atomic = batch.mode == "atomic"
        failed = (
            blocking
            or counts["valid"] == 0
            or (atomic and (counts["invalid"] or counts[Comparison.CONFLICT] or self.issues))
        )
        counts["importable"] = importable
        batch.counts = dict(counts)
        batch.status = BatchStatus.WITH_ERRORS if failed else BatchStatus.PREVIEW
        batch.analyzed_at = timezone.now()
        batch.save(update_fields=["counts", "status", "analyzed_at", "updated_at"])


def order_hash(data: dict[str, Any]) -> str:
    """Hash del contenido que pasa a la orden (sin filas de origen: reordenar no lo cambia)."""
    lines = [{k: v for k, v in line.items() if k != "source_row"} for line in data["lines"]]
    return canonical_hash({**data, "lines": lines})


def compare(current: ProductionOrder | None, content_hash: str) -> str:
    if current is None:
        return Comparison.NEW
    if current.content_hash == content_hash:
        return Comparison.UNCHANGED
    if current.status == "draft":
        return Comparison.CHANGED
    return Comparison.CONFLICT


def _default_lookup(kind: str, target: str) -> str:
    from .definition import DEFAULT_LOOKUP

    return "mapping" if target == "external_type" else DEFAULT_LOOKUP[kind]


def _header_key(evaluated: Evaluated) -> str:
    return canonical_hash({k: v for k, v in evaluated.texts.items()})


def _ref(obj: Any) -> dict[str, str] | None:
    if obj is None:
        return None
    return {"id": str(obj.pk), "code": obj.code}


def _text(value: Decimal | None) -> str | None:
    if value is None:
        return None
    text = format(value.normalize(), "f")
    return text


def _staged_line(
    batch: ImportBatch,
    staged: StagedOrder | None,
    record: Record,
    file: ImportFile,
    evaluated: Evaluated,
) -> StagedOrderLine:
    data = {
        key: (
            _ref(value)
            if hasattr(value, "pk")
            else _text(value)
            if isinstance(value, Decimal)
            else value
        )
        for key, value in evaluated.values.items()
    }
    return StagedOrderLine(
        company_id=batch.company_id,
        batch=batch,
        staged_order=staged,
        source_file=file,
        source_row=record.row,
        raw=record.raw,
        data=data,
        content_hash=canonical_hash(record.raw),
        status=StagedStatus.INVALID if evaluated.has_errors else StagedStatus.VALID,
    )


def _message(batch: ImportBatch, issue: Issue, staged: StagedOrder | None) -> ImportMessage:
    return ImportMessage(
        company_id=batch.company_id,
        batch=batch,
        file=issue.file,
        row=issue.row,
        staged_order=staged,
        severity=issue.severity,
        code=issue.code[:50],
        field=issue.field[:50],
        message=issue.message[:500],
    )


def _dedupe(messages: list[ImportMessage]) -> list[ImportMessage]:
    seen: set[tuple[Any, ...]] = set()
    result = []
    for item in messages:
        key = (item.file_id, item.row, item.code, item.field, item.message, item.staged_order_id)
        if key not in seen:
            seen.add(key)
            result.append(item)
    return result


def analyze(
    batch: ImportBatch, definition: dict[str, Any], files: list[tuple[ImportFile, bytes]]
) -> None:
    Analyzer(batch, definition).run(files)


__all__ = ["analyze", "canonical_hash", "compare", "order_hash"]
