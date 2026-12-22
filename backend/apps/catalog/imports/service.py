"""Importación CSV: validación previa (sin escribir maestros) y ejecución atómica e idempotente.

Validar
    Analiza el archivo fuera de toda transacción, lee los datos de referencia una sola vez y
    guarda la importación con un resultado por fila. Nunca escribe materiales, productos,
    categorías ni códigos alternos.

Ejecutar
    1. Bloquea la importación (``select_for_update``): una segunda solicitud espera y encuentra
       la importación ya completada (respuesta idempotente, sin duplicar nada).
    2. Verifica el SHA-256 del archivo guardado y lo vuelve a analizar.
    3. Bloquea los registros existentes afectados y repite la validación: si algo cambió desde
       la validación (versión, existencia, estado, referencias), aborta todo con 409.
    4. Crea y actualiza todo en una sola transacción, con auditoría por registro.
    Cualquier fallo revierte todo y deja la importación como ``failed``.

La lógica no depende de HTTP: un worker podrá ejecutarla más adelante.
"""

import hashlib
import json
from datetime import timedelta
from typing import Any
from uuid import UUID

from django.conf import settings
from django.db import IntegrityError, transaction
from django.http import HttpRequest
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.common.correlation import get_correlation_id
from apps.organization.models import Company

from ..audit import audit, build_event, changes_between, snapshot
from ..models import AlternateCode, CatalogImport, ImportRowResult
from .parser import FileRejected, ParsedFile, parse
from .validator import COLUMNS, Context, RowPlan, load_context, model_for, plan_rows

Status = CatalogImport.Status
RowStatus = ImportRowResult.Status
Action = AuditEvent.Action
ITEM_ACTIONS = {
    "materials": (Action.MATERIAL_CREATED, Action.MATERIAL_UPDATED),
    "products": (Action.PRODUCT_CREATED, Action.PRODUCT_UPDATED),
}
UPDATABLE = {
    "materials": (
        "name",
        "description",
        "category",
        "base_uom",
        "material_type",
        "lot_control",
        "expiry_control",
        "shelf_life_days",
    ),
    "products": (
        "name",
        "description",
        "category",
        "base_uom",
        "lot_control",
        "expiry_control",
        "shelf_life_days",
        "presentation_description",
        "presentation_quantity",
        "presentation_uom",
    ),
}


def ttl() -> timedelta:
    return timedelta(hours=getattr(settings, "CATALOG_IMPORT_TTL_HOURS", 24))


def parse_file(kind: str, content: bytes) -> ParsedFile:
    required, optional = COLUMNS[kind]
    return parse(content, required, optional)


def build_plans(
    company_id: UUID, kind: str, parsed: ParsedFile, lock: bool = False
) -> tuple[list[RowPlan], Context]:
    codes = {row.values.get("code", "").strip().lower() for row in parsed.rows if row.values}
    ctx = load_context(company_id, kind, codes, lock=lock)
    return plan_rows(parsed, ctx), ctx


def _normalized(plan: RowPlan) -> str:
    return json.dumps(plan.data, sort_keys=True, default=str)


# --- Validación ---------------------------------------------------------------------------------


def validate_upload(
    request: HttpRequest,
    company: Company,
    kind: str,
    content: bytes,
    original_name: str,
    content_type: str,
) -> CatalogImport:
    """Analiza y valida. ``FileRejected`` si el archivo completo no es aceptable."""
    parsed = parse_file(kind, content)  # sin transacción
    plans, _ = build_plans(company.pk, kind, parsed)
    now = timezone.now()
    invalid = sum(1 for plan in plans if not plan.valid)
    with transaction.atomic():
        imported = CatalogImport.objects.create(
            company=company,
            catalog_type=kind,
            original_name=original_name,
            content_type=content_type[:100],
            size=len(content),
            sha256=hashlib.sha256(content).hexdigest(),
            content=content,
            status=Status.INVALID if invalid else Status.VALIDATED,
            total_rows=len(plans),
            valid_rows=len(plans) - invalid,
            invalid_rows=invalid,
            validated_at=now,
            expires_at=now + ttl(),
            created_by=request.user,
            correlation_id=get_correlation_id(request),
        )
        ImportRowResult.objects.bulk_create(
            [
                ImportRowResult(
                    catalog_import=imported,
                    row_number=plan.number,
                    identifier=plan.identifier[:50],
                    data=plan.data if plan.valid else {},
                    status=RowStatus.VALID if plan.valid else RowStatus.INVALID,
                    operation=plan.operation if plan.valid else "",
                    target_id=plan.target_id if plan.valid else None,
                    target_updated_at=plan.target_updated_at if plan.valid else None,
                    errors=plan.errors,
                )
                for plan in plans
            ],
            batch_size=1000,
        )
        audit(
            request,
            Action.IMPORT_VALIDATED,
            imported,
            catalog_type=kind,
            file_name=original_name,
            sha256=imported.sha256,
            total_rows=imported.total_rows,
            valid_rows=imported.valid_rows,
            invalid_rows=imported.invalid_rows,
            status=imported.status,
        )
    return imported


def audit_rejected_file(
    request: HttpRequest, company: Company, kind: str, error: FileRejected, name: str
) -> None:
    from apps.audit.services import record

    record(
        request,
        Action.IMPORT_FAILED,
        actor=request.user,
        entity_type="catalog_import",
        company_id=company.pk,
        outcome=AuditEvent.Outcome.FAILURE,
        catalog_type=kind,
        file_name=name,
        failure_code=error.code,
        phase="validate",
    )


# --- Ejecución ----------------------------------------------------------------------------------


class ExecutionAborted(Exception):
    def __init__(self, code: str, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def expire_if_needed(imported: CatalogImport) -> CatalogImport:
    if (
        imported.status in (Status.VALIDATED, Status.INVALID)
        and imported.expires_at is not None
        and imported.expires_at <= timezone.now()
    ):
        CatalogImport.objects.filter(pk=imported.pk, status=imported.status).update(
            status=Status.EXPIRED
        )
        imported.refresh_from_db()
    return imported


def execute(request: HttpRequest, import_id: UUID) -> tuple[CatalogImport, bool]:
    """Ejecuta una importación validada. Devuelve (importación, ya estaba completada)."""
    imported = expire_if_needed(CatalogImport.objects.get(pk=import_id))
    try:
        with transaction.atomic():
            imported = CatalogImport.objects.select_for_update().get(pk=import_id)
            if imported.status == Status.COMPLETED:
                return imported, True
            check_executable(imported)
            content = bytes(imported.content)
            if hashlib.sha256(content).hexdigest() != imported.sha256:
                raise ExecutionAborted(
                    "checksum_mismatch", "El archivo guardado no coincide con el validado."
                )
            apply(request, imported, content)
    except ExecutionAborted as error:
        fail(request, imported, error.code, error.message)
        raise
    except IntegrityError:
        fail(
            request,
            imported,
            "integrity_error",
            "Otro cambio impidió ejecutar la importación. Valida el archivo de nuevo.",
        )
        raise ExecutionAborted(
            "integrity_error",
            "Otro cambio impidió ejecutar la importación. Valida el archivo de nuevo.",
        ) from None
    except Exception:
        # Error inesperado: todo se revirtió; queda registrado y la API responde 500.
        fail(request, imported, "execution_failed", "La importación no se pudo completar.")
        raise
    return imported, False


def check_executable(imported: CatalogImport) -> None:
    messages = {
        Status.INVALID: (
            "import_invalid",
            "La importación tiene filas con errores: corrige el archivo y valídalo de nuevo.",
        ),
        Status.EXPIRED: ("import_expired", "La validación venció: valida el archivo de nuevo."),
        Status.FAILED: ("import_failed", "La importación falló: valida el archivo de nuevo."),
        Status.EXECUTING: ("import_executing", "La importación ya se está ejecutando."),
    }
    if imported.status != Status.VALIDATED:
        code, message = messages.get(
            imported.status, ("import_not_validated", "La importación no está validada.")
        )
        raise ExecutionAborted(code, message)


def fail(request: HttpRequest, imported: CatalogImport, code: str, message: str) -> None:
    """Registra el fallo en una transacción propia (la ejecución ya se revirtió)."""
    if code in ("import_invalid", "import_expired", "import_executing", "import_not_validated"):
        status = None  # el estado actual se conserva
    else:
        status = Status.FAILED
    with transaction.atomic():
        if status is not None:
            CatalogImport.objects.filter(pk=imported.pk).exclude(status=Status.COMPLETED).update(
                status=status, failure_code=code, failure_message=message[:500]
            )
        audit(
            request,
            Action.IMPORT_FAILED,
            imported,
            outcome=AuditEvent.Outcome.FAILURE,
            catalog_type=imported.catalog_type,
            failure_code=code,
            phase="execute",
        )


def apply(request: HttpRequest, imported: CatalogImport, content: bytes) -> None:
    kind = imported.catalog_type
    parsed = parse_file(kind, content)
    plans, ctx = build_plans(imported.company_id, kind, parsed, lock=True)
    stored = {row.row_number: row for row in imported.rows.all()}
    if len(stored) != len(plans):
        raise ExecutionAborted("stale_validation", "El archivo cambió desde la validación.")
    for plan in plans:
        row = stored.get(plan.number)
        if (
            row is None
            or not plan.valid
            or row.status != RowStatus.VALID
            or row.operation != plan.operation
            or row.target_id != plan.target_id
            or row.target_updated_at != plan.target_updated_at
            or json.dumps(row.data, sort_keys=True, default=str) != _normalized(plan)
        ):
            raise ExecutionAborted(
                "stale_validation",
                f"Los datos cambiaron después de validar (fila {plan.number}). Valida el archivo "
                "de nuevo.",
            )
    actor = request.user
    model = model_for(kind)
    now = timezone.now()
    events: list[AuditEvent] = []
    created_actions = ITEM_ACTIONS[kind]
    new_items: list[Any] = []
    updates: list[tuple[Any, dict[str, Any]]] = []
    row_status: dict[int, str] = {}
    owners: dict[int, Any] = {}
    for plan in plans:
        values = resolve(plan.data, ctx)
        if plan.operation == "create":
            item = model(
                company_id=imported.company_id,
                code=plan.data["code"],
                created_by=actor,
                updated_by=actor,
                **values,
            )
            new_items.append(item)
            owners[plan.number] = item
            row_status[plan.number] = RowStatus.CREATED
        else:
            item = ctx.items[plan.data["code"].lower()]
            before = snapshot(item)
            for name, value in values.items():
                setattr(item, name, value)
            changes = changes_between(before, snapshot(item))
            owners[plan.number] = item
            if changes:
                item.updated_by = actor
                item.updated_at = now
                updates.append((item, changes))
                row_status[plan.number] = RowStatus.UPDATED
            else:
                row_status[plan.number] = RowStatus.SKIPPED
    model.objects.bulk_create(new_items, batch_size=1000)
    if updates:
        model.objects.bulk_update(
            [item for item, _ in updates],
            [*UPDATABLE[kind], "updated_by", "updated_at"],
            batch_size=1000,
        )
    for item in new_items:
        events.append(
            build_event(
                request,
                created_actions[0],
                item,
                actor=actor,
                changes=changes_between({}, snapshot(item)),
                import_id=str(imported.pk),
            )
        )
    for item, changes in updates:
        events.append(
            build_event(
                request,
                created_actions[1],
                item,
                actor=actor,
                changes=changes,
                import_id=str(imported.pk),
            )
        )
    # Códigos alternos nuevos.
    codes: list[AlternateCode] = []
    owner_kind = "material" if kind == "materials" else "product"
    for plan in plans:
        data = plan.data
        if data.get("alternate_system") and not data.get("alternate_existing"):
            owner = owners[plan.number]
            code = AlternateCode(
                company_id=imported.company_id,
                catalog_type=owner_kind,
                material=owner if owner_kind == "material" else None,
                product=owner if owner_kind == "product" else None,
                system=data["alternate_system"],
                code=data["alternate_code"],
                created_by=actor,
                updated_by=actor,
            )
            codes.append(code)
            if row_status[plan.number] == RowStatus.SKIPPED:
                row_status[plan.number] = RowStatus.UPDATED
    AlternateCode.objects.bulk_create(codes, batch_size=1000)
    for code in codes:
        events.append(
            build_event(
                request,
                Action.ALTERNATE_CODE_CREATED,
                code,
                actor=actor,
                changes=changes_between({}, snapshot(code)),
                import_id=str(imported.pk),
            )
        )
    AuditEvent.objects.bulk_create(events, batch_size=1000)
    rows = list(stored.values())
    for row in rows:
        row.status = row_status[row.row_number]
    ImportRowResult.objects.bulk_update(rows, ["status"], batch_size=1000)
    imported.status = Status.COMPLETED
    imported.executed_at = now
    imported.executed_by = actor
    imported.created_rows = sum(1 for s in row_status.values() if s == RowStatus.CREATED)
    imported.updated_rows = sum(1 for s in row_status.values() if s == RowStatus.UPDATED)
    imported.failure_code = ""
    imported.failure_message = ""
    imported.save()
    audit(
        request,
        Action.IMPORT_EXECUTED,
        imported,
        catalog_type=kind,
        sha256=imported.sha256,
        created_rows=imported.created_rows,
        updated_rows=imported.updated_rows,
        skipped_rows=sum(1 for s in row_status.values() if s == RowStatus.SKIPPED),
        alternate_codes_created=len(codes),
    )


def resolve(data: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Datos normalizados → valores de modelo (referencias ya validadas en ``ctx``)."""
    from decimal import Decimal

    values: dict[str, Any] = {}
    for name in (
        "name",
        "description",
        "material_type",
        "lot_control",
        "expiry_control",
        "shelf_life_days",
        "presentation_description",
    ):
        if name in data:
            values[name] = data[name]
    if "base_uom" in data:
        values["base_uom"] = ctx.units[data["base_uom"].lower()]
    if "category_code" in data:
        code = data["category_code"]
        values["category"] = ctx.categories[code.lower()] if code else None
    if "presentation_quantity" in data:
        quantity = data["presentation_quantity"]
        values["presentation_quantity"] = Decimal(quantity) if quantity is not None else None
    if "presentation_uom" in data:
        unit = data["presentation_uom"]
        values["presentation_uom"] = ctx.units[unit.lower()] if unit else None
    return values


__all__ = [
    "ExecutionAborted",
    "FileRejected",
    "audit_rejected_file",
    "execute",
    "expire_if_needed",
    "validate_upload",
]
