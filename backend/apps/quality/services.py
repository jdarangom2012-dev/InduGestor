"""Servicios de calidad: planes, inspecciones, decisiones, no conformidades y reglas de secuencia.

Cada operación bloquea lo que cambia (plan, versión, inspección o lote producido) y comprueba
dentro de la transacción. Una regla violada en la base se traduce a 409 con un código estable.

Ningún servicio lee ni escribe PLC, OPC UA, Modbus o SCADA.
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import Max, Model, Q
from django.http import HttpRequest
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.audit.models import AuditEvent
from apps.catalog.models import Material, Product, UnitOfMeasure
from apps.catalog.validators import clean_reason
from apps.common.errors import MESSAGES, Conflict
from apps.execution.models import (
    OPEN_RUN,
    Batch,
    LineMode,
    ProductionDeclaration,
    ProductionRun,
    QualityStatus,
    RunStatus,
)
from apps.execution.services import StartContext
from apps.execution.shifts import local_now
from apps.organization.models import Company, Plant, ProductionLine
from apps.recipes.models import Recipe

from . import access as perms
from .access import QualityAccess
from .audit import audit
from .models import (
    EVIDENCE_MAX_BYTES,
    MAX_EVIDENCES,
    MAX_OPTIONS,
    MAX_PARAMETERS,
    VALUE_PLACES,
    CleaningRecord,
    Conformity,
    DataType,
    DecisionStatus,
    Disposition,
    Frequency,
    Inspection,
    InspectionEvidence,
    InspectionResult,
    InspectionStatus,
    NonConformance,
    NonConformanceStatus,
    PlanStatus,
    QualityDecision,
    QualityParameter,
    QualityPlan,
    QualityPlanVersion,
    QualityPolicy,
    RuleAction,
    SequenceRule,
    Stage,
)

Action = AuditEvent.Action
NOT_VISIBLE = "No existe o no tienes acceso."
CLOCK_SKEW = timedelta(minutes=5)

CONSTRAINTS: dict[str, tuple[str, str]] = {
    "qlt_plan_code_uniq": ("duplicate_code", "Ya existe un plan con ese código en la empresa."),
    "qlt_plan_active_uniq": (
        "duplicate_plan",
        "El producto ya tiene un plan activo para esa etapa.",
    ),
    "qlt_plan_code_format": (
        "invalid_code",
        "El código usa letras, dígitos, punto, guion o guion bajo (hasta 40).",
    ),
    "qlt_ver_one_open": (
        "open_version_exists",
        "El plan ya tiene una versión en borrador o enviada.",
    ),
    "qlt_ver_frozen": ("version_not_draft", "La versión no está en borrador."),
    "qlt_ver_transition": ("invalid_transition", "Transición de estado no permitida."),
    "qlt_par_code_uniq": ("duplicate_parameter", "Hay parámetros con el mismo código."),
    "qlt_ins_plan": (
        "no_approved_plan",
        "No hay una versión aprobada del plan para este producto y etapa.",
    ),
    "qlt_ins_immutable": ("inspection_completed", "La inspección está completada."),
    "qlt_res_inspection_open": (
        "inspection_completed",
        "La inspección está completada: toma otra muestra.",
    ),
    "qlt_res_parameter_uniq": (
        "result_already_recorded",
        "Ese parámetro ya tiene resultado en esta muestra: toma otra muestra para corregirlo.",
    ),
    "qlt_evi_sha_uniq": ("duplicate_evidence", "Ese archivo ya está cargado en la inspección."),
    "qlt_dec_stale": (
        "quality_status_changed",
        "El estado de calidad del lote cambió; vuelve a consultarlo.",
    ),
    "qlt_dec_changes_status": ("same_status", "El lote ya tiene ese estado."),
    "qlt_nc_transition": ("invalid_transition", "Transición de estado no permitida."),
    "qlt_nc_immutable": ("nonconformance_closed", "La no conformidad está cerrada."),
    "qlt_nc_code_uniq": ("duplicate_code", "El código de la no conformidad ya existe."),
    "qlt_rule_active_uniq": ("duplicate_code", "Ya existe una regla activa con ese código."),
    "qlt_rule_immutable": ("rule_immutable", "Una regla no cambia: crea su versión siguiente."),
    "qlt_rule_line": ("invalid_reference", NOT_VISIBLE),
    "qlt_clean_line": ("invalid_reference", NOT_VISIBLE),
}


class QualityDenied(PermissionDenied):
    """403 con los datos que se auditan como ``quality.denied``."""

    def __init__(
        self,
        entity_type: str,
        operation: str,
        obj: Model | None = None,
        *,
        company_id: UUID | None = None,
        plant_id: UUID | None = None,
    ) -> None:
        super().__init__(MESSAGES["permission_denied"], code="permission_denied")
        self.entity_type = entity_type
        self.operation = operation
        self.company_id = getattr(obj, "company_id", None) or company_id
        self.plant_id = getattr(obj, "plant_id", None) or plant_id
        self.entity_id = str(getattr(obj, "pk", "") or "")


def _constraint(error: IntegrityError) -> str:
    diag = getattr(getattr(error, "__cause__", None), "diag", None)
    return getattr(diag, "constraint_name", "") or ""


def integrity(error: IntegrityError) -> Conflict:
    code, message = CONSTRAINTS.get(
        _constraint(error), ("integrity_error", "Los datos no cumplen las reglas de integridad.")
    )
    return Conflict(message, code=code)


def _save(obj: Model, **kwargs: Any) -> None:
    try:
        with transaction.atomic():
            obj.save(**kwargs)
    except IntegrityError as error:
        raise integrity(error) from None


def _create[T: Model](model: type[T], **values: Any) -> T:
    obj = model(**values)
    _save(obj)
    return obj


def _neutral(field_name: str) -> ValidationError:
    return ValidationError({field_name: [NOT_VISIBLE]})


def clean_reason_text(value: str, field_name: str = "reason") -> str:
    try:
        return clean_reason(value)
    except DjangoValidationError as error:
        raise ValidationError({field_name: list(error.messages)}) from None


def _require(
    access: QualityAccess, perm: str, plant: Any, entity: str, op: str, obj: Any = None
) -> None:
    if not access.can(perm, plant):
        plant_id, company_id = (
            (plant.pk, plant.company_id) if isinstance(plant, Plant) else (plant[0], plant[1])
        )
        raise QualityDenied(entity, op, obj, company_id=company_id, plant_id=plant_id)


def _require_company(
    access: QualityAccess, perm: str, company_id: UUID, entity: str, op: str, obj: Any = None
) -> None:
    if not access.can_company(perm, company_id):
        raise QualityDenied(entity, op, obj, company_id=company_id)


def _plant_ref(obj: Any) -> tuple[UUID, UUID]:
    return (obj.plant_id, obj.company_id)


def fixed(value: Decimal | None) -> str | None:
    return None if value is None else f"{value.quantize(Decimal(1).scaleb(-VALUE_PLACES)):f}"


def policy_for(plant: Plant) -> QualityPolicy:
    found = QualityPolicy.objects.filter(plant_id=plant.pk).first()
    return found if found is not None else QualityPolicy(plant=plant, company_id=plant.company_id)


def today(plant: Plant) -> date:
    return local_now(plant, timezone.now()).date()


def save_policy(
    request: HttpRequest, access: QualityAccess, plant: Plant, changes: dict[str, Any]
) -> QualityPolicy:
    _require(access, perms.MANAGE_POLICY, plant, "quality_policy", "update")
    with transaction.atomic():
        Plant.objects.select_for_update().get(pk=plant.pk)
        policy = QualityPolicy.objects.select_for_update().filter(plant_id=plant.pk).first()
        policy = policy or QualityPolicy(plant=plant, company_id=plant.company_id)
        before = (
            {}
            if policy._state.adding
            else {"allow_pending_consumption": str(policy.allow_pending_consumption)}
        )
        if "allow_pending_consumption" in changes:
            policy.allow_pending_consumption = changes["allow_pending_consumption"]
        policy.updated_by = request.user  # type: ignore[assignment]
        _save(policy)
        audit(
            request,
            Action.QUALITY_CONFIG_CHANGED,
            policy,
            changes={
                "before": before,
                "after": {"allow_pending_consumption": str(policy.allow_pending_consumption)},
            },
        )
    return policy


def lot_status_for_batch(batch: Batch) -> str:
    """Estado inicial del lote de inventario de un lote producido (decisión 3 del Sprint 09)."""
    if batch.quality_status == QualityStatus.BLOCKED:
        return "blocked"
    if batch.quality_status in (QualityStatus.RELEASED, QualityStatus.CONDITIONALLY_RELEASED):
        return "available"
    plant = Plant.objects.get(pk=batch.plant_id)
    return "available" if policy_for(plant).allow_pending_consumption else "quarantine"


# --- Planes ----------------------------------------------------------------------------------------


def parameter_data(p: QualityParameter) -> dict[str, Any]:
    return {
        "position": p.position,
        "code": p.code,
        "name": p.name,
        "method": p.method,
        "data_type": p.data_type,
        "uom": (
            {"id": str(p.uom_id), "code": p.uom.code, "symbol": p.uom.symbol} if p.uom_id else None
        ),
        "target": fixed(p.target),
        "min_value": fixed(p.min_value),
        "max_value": fixed(p.max_value),
        "min_inclusive": p.min_inclusive,
        "max_inclusive": p.max_inclusive,
        "expected_boolean": p.expected_boolean,
        "options": p.options,
        "required": p.required,
        "critical": p.critical,
    }


def version_content(version: QualityPlanVersion) -> dict[str, Any]:
    return {
        "frequency": version.frequency,
        "frequency_value": version.frequency_value,
        "effective_from": version.effective_from.isoformat(),
        "effective_to": version.effective_to.isoformat() if version.effective_to else None,
        "parameters": [
            parameter_data(p) for p in version.parameters.select_related("uom").order_by("position")
        ],
    }


def content_hash(version: QualityPlanVersion) -> str:
    body = json.dumps(version_content(version), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


@dataclass
class ParameterInput:
    code: str
    name: str
    data_type: str
    method: str = ""
    uom: UnitOfMeasure | None = None
    target: Decimal | None = None
    min_value: Decimal | None = None
    max_value: Decimal | None = None
    min_inclusive: bool = True
    max_inclusive: bool = True
    expected_boolean: bool | None = None
    options: list[dict[str, Any]] | None = None
    required: bool = True
    critical: bool = False


def _check_parameters(items: list[ParameterInput]) -> None:
    errors: dict[str, list[str]] = {}
    if len(items) > MAX_PARAMETERS:
        raise ValidationError({"parameters": [f"Máximo {MAX_PARAMETERS} parámetros."]})
    seen: set[str] = set()
    for index, item in enumerate(items):
        key = f"parameters[{index}]"
        problems: list[str] = []
        if item.code.lower() in seen:
            problems.append(f"El código {item.code} está repetido.")
        seen.add(item.code.lower())
        numeric = item.data_type == DataType.NUMERIC
        if not numeric and any(
            v is not None for v in (item.uom, item.target, item.min_value, item.max_value)
        ):
            problems.append("Unidad, objetivo y límites solo aplican a parámetros numéricos.")
        if numeric and item.min_value is not None and item.max_value is not None:
            if item.min_value > item.max_value:
                problems.append("El mínimo no puede ser mayor que el máximo.")
            elif item.min_value == item.max_value and not (
                item.min_inclusive and item.max_inclusive
            ):
                problems.append("Con mínimo igual al máximo ambos límites deben ser inclusivos.")
        if item.data_type != DataType.BOOLEAN and item.expected_boolean is not None:
            problems.append("El valor esperado solo aplica a parámetros sí o no.")
        options = item.options or []
        if item.data_type == DataType.OPTION:
            values = [str(o.get("value", "")).strip() for o in options]
            if len(options) < 2 or len(options) > MAX_OPTIONS:
                problems.append(f"Una lista necesita entre 2 y {MAX_OPTIONS} opciones.")
            elif any(not v for v in values) or len({v.lower() for v in values}) != len(values):
                problems.append("Las opciones deben tener valor y no repetirse.")
            elif not any(bool(o.get("conforming")) for o in options):
                problems.append("Al menos una opción debe ser conforme.")
        elif options:
            problems.append("Las opciones solo aplican a parámetros de lista.")
        if problems:
            errors[key] = problems
    if errors:
        raise ValidationError(errors)


def _draft(version: QualityPlanVersion) -> QualityPlanVersion:
    locked = QualityPlanVersion.objects.select_for_update().get(pk=version.pk)
    if locked.status != PlanStatus.DRAFT:
        raise Conflict("La versión no está en borrador.", code="version_not_draft")
    return locked


def _write_parameters(version: QualityPlanVersion, items: list[ParameterInput]) -> None:
    _check_parameters(items)
    version.parameters.all().delete()
    for position, item in enumerate(items, start=1):
        options = [
            {"value": str(o["value"]).strip(), "conforming": bool(o.get("conforming"))}
            for o in (item.options or [])
        ]
        _create(
            QualityParameter,
            company_id=version.company_id,
            version=version,
            position=position,
            code=item.code,
            name=item.name,
            method=item.method,
            data_type=item.data_type,
            uom=item.uom,
            target=item.target,
            min_value=item.min_value,
            max_value=item.max_value,
            min_inclusive=item.min_inclusive,
            max_inclusive=item.max_inclusive,
            expected_boolean=(
                item.expected_boolean
                if item.data_type != DataType.BOOLEAN or item.expected_boolean is not None
                else True
            ),
            options=options,
            required=item.required,
            critical=item.critical,
        )


def create_plan(
    request: HttpRequest,
    access: QualityAccess,
    *,
    company: Company,
    product: Product,
    stage: str,
    code: str,
    name: str,
) -> QualityPlan:
    _require_company(access, perms.DESIGN, company.pk, "quality_plan", "create")
    if product.company_id != company.pk:
        raise _neutral("product")
    with transaction.atomic():
        plan = _create(
            QualityPlan,
            company=company,
            product=product,
            stage=stage,
            code=code,
            name=name,
            created_by=request.user,
        )
        version = _create(
            QualityPlanVersion,
            company=company,
            plan=plan,
            version_no=1,
            effective_from=timezone.localdate(),
            created_by=request.user,
        )
        audit(
            request,
            Action.QUALITY_PLAN_CREATED,
            plan,
            changes={"product": product.code, "stage": stage, "name": name},
            version=str(version.pk),
        )
    return plan


def update_plan(
    request: HttpRequest, access: QualityAccess, plan: QualityPlan, changes: dict[str, Any]
) -> QualityPlan:
    _require_company(access, perms.DESIGN, plan.company_id, "quality_plan", "update", plan)
    with transaction.atomic():
        plan = QualityPlan.objects.select_for_update().get(pk=plan.pk)
        before = {name: getattr(plan, name) for name in changes}
        for name, value in changes.items():
            setattr(plan, name, value)
        _save(plan)
        audit(
            request, Action.QUALITY_PLAN_UPDATED, plan, changes={"before": before, "after": changes}
        )
    return plan


def save_version(
    request: HttpRequest,
    access: QualityAccess,
    version: QualityPlanVersion,
    changes: dict[str, Any],
    parameters: list[ParameterInput] | None,
) -> QualityPlanVersion:
    _require_company(access, perms.DESIGN, version.company_id, "quality_plan", "edit", version)
    with transaction.atomic():
        version = _draft(version)
        for name in (
            "frequency",
            "frequency_value",
            "effective_from",
            "effective_to",
            "change_summary",
        ):
            if name in changes:
                setattr(version, name, changes[name])
        if version.frequency in (Frequency.PER_BATCH, Frequency.MANUAL):
            version.frequency_value = None
        elif not version.frequency_value:
            raise ValidationError(
                {"frequency_value": ["Indica cada cuántos baches o minutos se toma la muestra."]}
            )
        if version.effective_to and version.effective_to < version.effective_from:
            raise ValidationError({"effective_to": ["Debe ser igual o posterior al inicio."]})
        _save(version)
        if parameters is not None:
            _write_parameters(version, parameters)
        audit(
            request,
            Action.QUALITY_VERSION_SAVED,
            version,
            code=version.plan.code,
            changes={k: str(v) for k, v in changes.items()}
            | ({"parameters": len(parameters)} if parameters is not None else {}),
        )
    return version


def new_version(
    request: HttpRequest, access: QualityAccess, plan: QualityPlan
) -> QualityPlanVersion:
    """Nueva versión en borrador copiada de la última."""
    _require_company(access, perms.DESIGN, plan.company_id, "quality_plan", "new_version", plan)
    with transaction.atomic():
        plan = QualityPlan.objects.select_for_update().get(pk=plan.pk)
        if not plan.is_active:
            raise Conflict("El plan está inactivo.", code="plan_inactive")
        source = plan.versions.order_by("-version_no").first()
        number = (source.version_no if source else 0) + 1
        version = _create(
            QualityPlanVersion,
            company_id=plan.company_id,
            plan=plan,
            version_no=number,
            frequency=source.frequency if source else Frequency.PER_BATCH,
            frequency_value=source.frequency_value if source else None,
            effective_from=max(timezone.localdate(), source.effective_from)
            if source
            else timezone.localdate(),
            created_by=request.user,
        )
        if source is not None:
            for p in source.parameters.order_by("position"):
                _create(
                    QualityParameter,
                    company_id=plan.company_id,
                    version=version,
                    position=p.position,
                    code=p.code,
                    name=p.name,
                    method=p.method,
                    data_type=p.data_type,
                    uom_id=p.uom_id,
                    target=p.target,
                    min_value=p.min_value,
                    max_value=p.max_value,
                    min_inclusive=p.min_inclusive,
                    max_inclusive=p.max_inclusive,
                    expected_boolean=p.expected_boolean,
                    options=p.options,
                    required=p.required,
                    critical=p.critical,
                )
        audit(
            request,
            Action.QUALITY_VERSION_SAVED,
            version,
            code=plan.code,
            changes={"created": True, "copied_from": source.version_no if source else None},
        )
    return version


def _transition(
    request: HttpRequest,
    version: QualityPlanVersion,
    target: str,
    action: str,
    comment: str = "",
) -> QualityPlanVersion:
    now = timezone.now()
    previous = version.status
    version.status = target
    if target == PlanStatus.SUBMITTED:
        version.content_hash = content_hash(version)
        version.submitted_by = request.user  # type: ignore[assignment]
        version.submitted_at = now
    elif target == PlanStatus.APPROVED:
        version.approved_by = request.user  # type: ignore[assignment]
        version.approved_at = now
    elif target == PlanStatus.OBSOLETE:
        version.obsoleted_by = request.user  # type: ignore[assignment]
        version.obsoleted_at = now
    elif target == PlanStatus.DRAFT:
        version.content_hash = ""
        version.submitted_by = None
        version.submitted_at = None
    _save(version)
    audit(
        request,
        action,
        version,
        code=version.plan.code,
        changes={"status": [previous, target]},
        reason=comment,
        version_no=version.version_no,
        content_hash=version.content_hash,
    )
    return version


def submit_version(
    request: HttpRequest, access: QualityAccess, version: QualityPlanVersion
) -> QualityPlanVersion:
    _require_company(access, perms.DESIGN, version.company_id, "quality_plan", "submit", version)
    with transaction.atomic():
        version = _draft(version)
        if not version.parameters.exists():
            raise Conflict(
                "El plan necesita al menos un parámetro.", code="plan_without_parameters"
            )
        return _transition(request, version, PlanStatus.SUBMITTED, Action.QUALITY_VERSION_SUBMITTED)


def _locked_status(version: QualityPlanVersion, status: str, message: str) -> QualityPlanVersion:
    locked = (
        QualityPlanVersion.objects.select_for_update().select_related("plan").get(pk=version.pk)
    )
    if locked.status != status:
        raise Conflict(message, code="invalid_transition")
    return locked


def approve_version(
    request: HttpRequest, access: QualityAccess, version: QualityPlanVersion, comment: str = ""
) -> QualityPlanVersion:
    _require_company(access, perms.APPROVE, version.company_id, "quality_plan", "approve", version)
    with transaction.atomic():
        QualityPlan.objects.select_for_update().get(pk=version.plan_id)
        version = _locked_status(
            version, PlanStatus.SUBMITTED, "Solo se aprueba una versión enviada."
        )
        for previous in QualityPlanVersion.objects.select_for_update().filter(
            plan_id=version.plan_id, status=PlanStatus.APPROVED
        ):
            _transition(
                request,
                previous,
                PlanStatus.OBSOLETE,
                Action.QUALITY_VERSION_OBSOLETED,
                f"Reemplazada por la versión {version.version_no}.",
            )
        return _transition(
            request, version, PlanStatus.APPROVED, Action.QUALITY_VERSION_APPROVED, comment
        )


def return_version(
    request: HttpRequest, access: QualityAccess, version: QualityPlanVersion, comment: str
) -> QualityPlanVersion:
    _require_company(access, perms.APPROVE, version.company_id, "quality_plan", "return", version)
    comment = clean_reason_text(comment, "comment")
    with transaction.atomic():
        version = _locked_status(
            version, PlanStatus.SUBMITTED, "Solo se devuelve una versión enviada."
        )
        return _transition(
            request, version, PlanStatus.DRAFT, Action.QUALITY_VERSION_RETURNED, comment
        )


def obsolete_version(
    request: HttpRequest, access: QualityAccess, version: QualityPlanVersion, reason: str
) -> QualityPlanVersion:
    _require_company(access, perms.APPROVE, version.company_id, "quality_plan", "obsolete", version)
    reason = clean_reason_text(reason)
    with transaction.atomic():
        version = _locked_status(
            version, PlanStatus.APPROVED, "Solo se declara obsoleta una versión aprobada."
        )
        return _transition(
            request, version, PlanStatus.OBSOLETE, Action.QUALITY_VERSION_OBSOLETED, reason
        )


def approved_version(product_id: UUID, stage: str, at: date) -> QualityPlanVersion | None:
    return (
        QualityPlanVersion.objects.select_related("plan")
        .filter(
            plan__product_id=product_id,
            plan__stage=stage,
            plan__is_active=True,
            status=PlanStatus.APPROVED,
            effective_from__lte=at,
        )
        .exclude(effective_to__lt=at)
        .order_by("-version_no")
        .first()
    )


def plan_snapshot(version: QualityPlanVersion) -> dict[str, Any]:
    plan = version.plan
    return {
        "schema_version": 1,
        "plan": {"id": str(plan.pk), "code": plan.code, "name": plan.name, "stage": plan.stage},
        "version": {
            "id": str(version.pk),
            "version_no": version.version_no,
            "content_hash": version.content_hash,
        },
    } | version_content(version)


# --- Inspecciones y resultados -----------------------------------------------------------------


def _run_of(batch: Batch) -> ProductionRun | None:
    return ProductionRun.objects.filter(batch=batch).first()


def create_inspection(
    request: HttpRequest,
    access: QualityAccess,
    batch: Batch,
    *,
    stage: str,
    sample_code: str = "",
    cycle_no: int | None = None,
    sampling_time: datetime | None = None,
    comment: str = "",
) -> Inspection:
    _require(access, perms.INSPECT, _plant_ref(batch), "inspection", "create", batch)
    now = timezone.now()
    at = sampling_time or now
    if at > now + CLOCK_SKEW:
        raise ValidationError({"sampling_time": ["La hora de muestreo no puede ser futura."]})
    plant = Plant.objects.get(pk=batch.plant_id)
    with transaction.atomic():
        batch = Batch.objects.select_for_update().get(pk=batch.pk)
        run = _run_of(batch)
        if cycle_no is not None:
            if run is None or run.line_mode != LineMode.CYCLES:
                raise ValidationError({"cycle_no": ["El lote no se produce por baches."]})
            if run.planned_cycles and cycle_no > run.planned_cycles:
                raise ValidationError(
                    {"cycle_no": [f"El lote tiene {run.planned_cycles} baches planeados."]}
                )
        version = approved_version(batch.product_id, stage, local_now(plant, at).date())
        if version is None:
            raise Conflict(
                "No hay una versión aprobada del plan para este producto y etapa.",
                code="no_approved_plan",
            )
        inspection = _create(
            Inspection,
            company_id=batch.company_id,
            plant_id=batch.plant_id,
            batch=batch,
            run=run,
            plan_version=version,
            stage=stage,
            plan_snapshot=plan_snapshot(version),
            sample_code=sample_code.strip(),
            cycle_no=cycle_no,
            sampling_time=at,
            inspector=request.user,
            comment=comment.strip(),
        )
        audit(
            request,
            Action.INSPECTION_CREATED,
            inspection,
            code=batch.code,
            changes={"stage": stage, "plan": version.plan.code, "version": version.version_no},
            batch=str(batch.pk),
            cycle_no=cycle_no,
        )
    return inspection


def evaluate(parameter: dict[str, Any], value: Any) -> tuple[dict[str, Any], str]:
    """Valida el valor según el tipo del parámetro (copia del plan) y calcula la conformidad.
    Devuelve los campos del resultado y la conformidad."""
    kind = parameter["data_type"]
    if kind == DataType.NUMERIC:
        try:
            number = Decimal(str(value).strip().replace(",", "."))
        except InvalidOperation, ValueError:
            raise ValidationError({"value": ["Debe ser un número."]}) from None
        if not number.is_finite():
            raise ValidationError({"value": ["Debe ser un número."]})
        exponent = number.as_tuple().exponent
        if isinstance(exponent, int) and exponent < -VALUE_PLACES:
            raise ValidationError({"value": [f"Máximo {VALUE_PLACES} decimales."]})
        if abs(number) >= Decimal(10) ** 18:
            raise ValidationError({"value": ["El número es demasiado grande."]})
        low = Decimal(parameter["min_value"]) if parameter.get("min_value") is not None else None
        high = Decimal(parameter["max_value"]) if parameter.get("max_value") is not None else None
        below = low is not None and (
            number < low if parameter.get("min_inclusive", True) else number <= low
        )
        above = high is not None and (
            number > high if parameter.get("max_inclusive", True) else number >= high
        )
        conformity = Conformity.NONCONFORM if below or above else Conformity.CONFORM
        return {"value_numeric": number}, conformity
    if kind == DataType.BOOLEAN:
        if isinstance(value, bool):
            flag = value
        elif str(value).strip().lower() in ("true", "si", "sí", "1"):
            flag = True
        elif str(value).strip().lower() in ("false", "no", "0"):
            flag = False
        else:
            raise ValidationError({"value": ["Debe ser sí o no."]})
        expected = parameter.get("expected_boolean")
        if expected is None:
            return {"value_boolean": flag}, Conformity.REVIEW
        return {"value_boolean": flag}, (
            Conformity.CONFORM if flag == expected else Conformity.NONCONFORM
        )
    if kind == DataType.OPTION:
        text = str(value).strip()
        for option in parameter.get("options", []):
            if option["value"].lower() == text.lower():
                return {"value_text": option["value"]}, (
                    Conformity.CONFORM if option.get("conforming") else Conformity.NONCONFORM
                )
        raise ValidationError({"value": ["No es una de las opciones del parámetro."]})
    text = str(value).strip()
    if not text or len(text) > 500:
        raise ValidationError({"value": ["Escribe un texto de 1 a 500 caracteres."]})
    return {"value_text": text}, Conformity.REVIEW


def _open_inspection(inspection: Inspection) -> Inspection:
    locked = Inspection.objects.select_for_update().get(pk=inspection.pk)
    if locked.status != InspectionStatus.OPEN:
        raise Conflict(
            "La inspección está completada: toma otra muestra.", code="inspection_completed"
        )
    return locked


def _decide(
    request: HttpRequest,
    batch: Batch,
    status: str,
    *,
    reason: str = "",
    override: bool = False,
    automatic: bool = False,
    inspection: Inspection | None = None,
) -> QualityDecision:
    """Inserta la decisión con el lote ya bloqueado; el disparador aplica el estado."""
    previous = batch.quality_status
    decision = _create(
        QualityDecision,
        company_id=batch.company_id,
        plant_id=batch.plant_id,
        batch=batch,
        status=status,
        previous_status=previous,
        reason=reason,
        override=override,
        automatic=automatic,
        inspection=inspection,
        actor=request.user,
    )
    batch.quality_status = status
    audit(
        request,
        Action.QUALITY_DECISION_RECORDED,
        batch,
        changes={"quality_status": [previous, status]},
        reason=reason,
        decision=str(decision.pk),
        override=override,
        automatic=automatic,
        inspection=str(inspection.pk) if inspection else None,
    )
    return decision


def record_results(
    request: HttpRequest,
    access: QualityAccess,
    inspection: Inspection,
    results: list[dict[str, Any]],
) -> Inspection:
    """Registra resultados (una vez por parámetro). Un parámetro crítico no conforme bloquea el
    lote de inmediato (decisión 4 del Sprint 09)."""
    _require(access, perms.INSPECT, _plant_ref(inspection), "inspection", "record", inspection)
    if not results:
        raise ValidationError({"results": ["Registra al menos un resultado."]})
    with transaction.atomic():
        batch = Batch.objects.select_for_update().get(pk=inspection.batch_id)
        inspection = _open_inspection(inspection)
        parameters = {p["code"].lower(): p for p in inspection.plan_snapshot["parameters"]}
        seen: set[str] = set()
        critical: list[str] = []
        recorded: list[dict[str, Any]] = []
        for index, item in enumerate(results):
            code = str(item.get("parameter", "")).strip().lower()
            parameter = parameters.get(code)
            if parameter is None:
                raise ValidationError({f"results[{index}]": ["El parámetro no es del plan."]})
            if code in seen:
                raise ValidationError({f"results[{index}]": ["El parámetro está repetido."]})
            seen.add(code)
            try:
                values, conformity = evaluate(parameter, item.get("value"))
            except ValidationError as error:
                raise ValidationError({f"results[{index}]": error.detail["value"]}) from None  # type: ignore[index,call-overload]
            _create(
                InspectionResult,
                company_id=inspection.company_id,
                inspection=inspection,
                parameter_code=parameter["code"],
                parameter=parameter,
                conformity=conformity,
                recorded_by=request.user,
                **values,
            )
            recorded.append({"parameter": parameter["code"], "conformity": conformity})
            if conformity == Conformity.NONCONFORM and parameter.get("critical"):
                critical.append(parameter["code"])
        audit(
            request,
            Action.INSPECTION_RESULTS_RECORDED,
            inspection,
            code=batch.code,
            changes={"results": recorded},
        )
        if critical and batch.quality_status != QualityStatus.BLOCKED:
            _decide(
                request,
                batch,
                DecisionStatus.BLOCKED,
                reason=f"Resultado crítico fuera de límites: {', '.join(critical)}.",
                automatic=True,
                inspection=inspection,
            )
    return inspection


ALLOWED_EVIDENCE: dict[str, tuple[str, bytes]] = {
    ".pdf": ("application/pdf", b"%PDF-"),
    ".png": ("image/png", b"\x89PNG\r\n\x1a\n"),
    ".jpg": ("image/jpeg", b"\xff\xd8\xff"),
    ".jpeg": ("image/jpeg", b"\xff\xd8\xff"),
}


def check_evidence(name: str, content: bytes) -> str:
    """Valida extensión, tamaño y firma real del contenido (decisión 6 del Sprint 09)."""
    lowered = name.lower()
    extension = lowered[lowered.rfind(".") :] if "." in lowered else ""
    if extension not in ALLOWED_EVIDENCE:
        raise ValidationError({"file": ["Tipo de archivo no permitido. Usa PDF, JPG o PNG."]})
    if not content:
        raise ValidationError({"file": ["El archivo está vacío."]})
    if len(content) > EVIDENCE_MAX_BYTES:
        raise ValidationError({"file": ["El archivo supera 10 MB."]})
    content_type, magic = ALLOWED_EVIDENCE[extension]
    if not content.startswith(magic):
        raise ValidationError({"file": ["El contenido no corresponde a la extensión."]})
    return content_type


def add_evidence(
    request: HttpRequest,
    access: QualityAccess,
    inspection: Inspection,
    *,
    file_name: str,
    content: bytes,
) -> InspectionEvidence:
    _require(access, perms.INSPECT, _plant_ref(inspection), "inspection", "evidence", inspection)
    content_type = check_evidence(file_name, content)
    with transaction.atomic():
        inspection = Inspection.objects.select_for_update().get(pk=inspection.pk)
        if inspection.evidences.count() >= MAX_EVIDENCES:
            raise Conflict(
                f"La inspección ya tiene {MAX_EVIDENCES} evidencias.", code="too_many_evidences"
            )
        item = _create(
            InspectionEvidence,
            company_id=inspection.company_id,
            inspection=inspection,
            file_name=file_name[:200],
            content_type=content_type,
            size=len(content),
            sha256=hashlib.sha256(content).hexdigest(),
            content=content,
            uploaded_by=request.user,
        )
        audit(
            request,
            Action.INSPECTION_EVIDENCE_ADDED,
            inspection,
            code=inspection.sample_code,
            changes={},
            evidence=str(item.pk),
            file_name=item.file_name,
            sha256=item.sha256,
        )
    return item


def complete_inspection(
    request: HttpRequest, access: QualityAccess, inspection: Inspection, comment: str = ""
) -> Inspection:
    _require(access, perms.INSPECT, _plant_ref(inspection), "inspection", "complete", inspection)
    with transaction.atomic():
        inspection = _open_inspection(inspection)
        results = {r.parameter_code.lower(): r.conformity for r in inspection.results.all()}
        missing = [
            p["code"]
            for p in inspection.plan_snapshot["parameters"]
            if p.get("required", True) and p["code"].lower() not in results
        ]
        if missing:
            raise Conflict(
                "Faltan resultados obligatorios.",
                code="results_incomplete",
                fields={"results": [f"Sin resultado: {', '.join(missing)}."]},
            )
        values = set(results.values())
        if Conformity.NONCONFORM in values:
            conformity = Conformity.NONCONFORM
        elif Conformity.REVIEW in values:
            conformity = Conformity.REVIEW
        else:
            conformity = Conformity.CONFORM
        inspection.status = InspectionStatus.COMPLETED
        inspection.conformity = conformity
        inspection.completed_by = request.user  # type: ignore[assignment]
        inspection.completed_at = timezone.now()
        if comment.strip():
            inspection.comment = comment.strip()[:500]
        _save(inspection)
        audit(
            request,
            Action.INSPECTION_COMPLETED,
            inspection,
            code=inspection.sample_code,
            changes={"status": ["open", "completed"], "conformity": conformity},
        )
    return inspection


# --- Decisiones --------------------------------------------------------------------------------


def release_problems(batch: Batch, at: date) -> list[str]:
    """Qué falta para liberar sin permiso especial: por cada etapa con plan aprobado, la última
    inspección completada del lote debe existir y no ser no conforme."""
    problems: list[str] = []
    for stage in (Stage.IN_PROCESS, Stage.FINISHED):
        if approved_version(batch.product_id, stage, at) is None:
            continue
        label = Stage(stage).label.lower()
        latest = (
            Inspection.objects.filter(batch=batch, stage=stage, status=InspectionStatus.COMPLETED)
            .order_by("-sampling_time", "-completed_at")
            .first()
        )
        if latest is None:
            problems.append(f"Falta una inspección completada de {label}.")
        elif latest.conformity == Conformity.NONCONFORM:
            problems.append(f"La última inspección de {label} no es conforme.")
    if Inspection.objects.filter(batch=batch, status=InspectionStatus.OPEN).exists():
        problems.append("Hay inspecciones abiertas.")
    return problems


def decide(
    request: HttpRequest,
    access: QualityAccess,
    batch: Batch,
    *,
    status: str,
    reason: str = "",
    expected_status: str | None = None,
    inspection: Inspection | None = None,
) -> QualityDecision:
    plant_ref = _plant_ref(batch)
    special = status == DecisionStatus.CONDITIONALLY_RELEASED
    _require(
        access, perms.OVERRIDE if special else perms.DECIDE, plant_ref, "batch", "decide", batch
    )
    if status != DecisionStatus.RELEASED or reason.strip():
        reason = clean_reason_text(reason)
    if inspection is not None and inspection.batch_id != batch.pk:
        raise _neutral("inspection")
    plant = Plant.objects.get(pk=batch.plant_id)
    with transaction.atomic():
        batch = Batch.objects.select_for_update().get(pk=batch.pk)
        if expected_status is not None and batch.quality_status != expected_status:
            raise Conflict(
                "El estado de calidad del lote cambió; vuelve a consultarlo.",
                code="quality_status_changed",
            )
        if batch.quality_status == status:
            raise Conflict("El lote ya tiene ese estado.", code="same_status")
        if status != DecisionStatus.BLOCKED:
            run = _run_of(batch)
            if run is not None and run.status in OPEN_RUN:
                raise Conflict("El lote se está produciendo: libéralo al cerrar.", code="run_open")
        if status == DecisionStatus.RELEASED:
            problems = release_problems(batch, today(plant))
            if problems:
                raise Conflict(
                    "El lote no cumple los requisitos de liberación.",
                    code="release_requirements_not_met",
                    fields={"status": problems},
                )
        return _decide(
            request, batch, status, reason=reason, override=special, inspection=inspection
        )


# --- Bandeja de pendientes -----------------------------------------------------------------------


def _expected_samples(version: QualityPlanVersion, run: ProductionRun | None, at: datetime) -> int:
    if version.frequency == Frequency.MANUAL:
        return 0
    if version.frequency == Frequency.PER_BATCH or run is None:
        return 1
    value = version.frequency_value or 1
    if version.frequency == Frequency.EVERY_N_CYCLES:
        cycles = (
            ProductionDeclaration.objects.filter(run=run, cycle_no__isnull=False)
            .values("cycle_no")
            .distinct()
            .count()
        )
        return cycles // value
    end = run.ended_at or at
    minutes = int((end - run.started_at).total_seconds() // 60)
    return minutes // value


def pending(plant: Plant, line: ProductionLine | None = None) -> list[dict[str, Any]]:
    """Muestras que tocan según la frecuencia del plan y lotes que esperan decisión. Se calcula
    al consultar: no hay proceso en segundo plano."""
    now = timezone.now()
    day = today(plant)
    runs = ProductionRun.objects.filter(plant=plant).select_related(
        "batch", "line", "product", "order"
    )
    if line is not None:
        runs = runs.filter(line=line)
    candidates = runs.filter(status__in=OPEN_RUN) | runs.filter(
        status=RunStatus.COMPLETED, batch__quality_status=QualityStatus.PENDING
    )
    items: list[dict[str, Any]] = []
    for run in candidates.order_by("started_at")[:200]:
        batch = run.batch
        open_run = run.status in OPEN_RUN
        stages = (Stage.IN_PROCESS,) if open_run else (Stage.IN_PROCESS, Stage.FINISHED)
        waiting = False
        for stage in stages:
            version = approved_version(batch.product_id, stage, day)
            if version is None:
                continue
            expected = _expected_samples(version, run, now)
            if stage == Stage.FINISHED:
                expected = 0 if version.frequency == Frequency.MANUAL else 1
            taken = Inspection.objects.filter(batch=batch, stage=stage).count()
            if expected > taken:
                waiting = True
                items.append(
                    {
                        "kind": "sample",
                        "stage": stage,
                        "due": expected - taken,
                        "plan": {"id": str(version.plan_id), "code": version.plan.code},
                        "run": run,
                        "batch": batch,
                    }
                )
        if not open_run and not waiting and batch.quality_status == QualityStatus.PENDING:
            items.append(
                {
                    "kind": "decision",
                    "stage": None,
                    "due": 0,
                    "plan": None,
                    "run": run,
                    "batch": batch,
                }
            )
    return items


# --- No conformidades -----------------------------------------------------------------------------


def open_nonconformance(
    request: HttpRequest,
    access: QualityAccess,
    plant: Plant,
    *,
    severity: str,
    description: str,
    batch: Batch | None = None,
    inspection: Inspection | None = None,
) -> NonConformance:
    _require(access, perms.INSPECT, plant, "non_conformance", "create")
    if batch is not None and batch.plant_id != plant.pk:
        raise _neutral("batch")
    if inspection is not None:
        if inspection.plant_id != plant.pk:
            raise _neutral("inspection")
        if batch is None:
            batch = inspection.batch
        elif inspection.batch_id != batch.pk:
            raise _neutral("inspection")
    text = description.strip()
    if len(text) < 10:
        raise ValidationError(
            {"description": ["Describe la no conformidad (10 caracteres o más)."]}
        )
    with transaction.atomic():
        Plant.objects.select_for_update().get(pk=plant.pk)
        codes = NonConformance.objects.filter(plant=plant).values_list("code", flat=True)
        number = max(
            (int(c[3:]) for c in codes if c.startswith("NC-") and c[3:].isdigit()), default=0
        )
        nc = _create(
            NonConformance,
            company_id=plant.company_id,
            plant=plant,
            code=f"NC-{number + 1:05d}",
            batch=batch,
            inspection=inspection,
            severity=severity,
            description=text,
            opened_by=request.user,
        )
        audit(
            request,
            Action.NONCONFORMANCE_OPENED,
            nc,
            changes={"severity": severity, "batch": batch.code if batch else None},
        )
    return nc


def _locked_nc(nc: NonConformance) -> NonConformance:
    locked = NonConformance.objects.select_for_update().get(pk=nc.pk)
    if locked.status == NonConformanceStatus.CLOSED:
        raise Conflict("La no conformidad está cerrada.", code="nonconformance_closed")
    return locked


def treat_nonconformance(
    request: HttpRequest,
    access: QualityAccess,
    nc: NonConformance,
    *,
    disposition: str,
    treatment: str,
) -> NonConformance:
    _require(access, perms.DECIDE, _plant_ref(nc), "non_conformance", "treat", nc)
    if disposition not in Disposition.values:
        raise ValidationError({"disposition": ["Elige una disposición."]})
    with transaction.atomic():
        nc = _locked_nc(nc)
        if nc.status != NonConformanceStatus.OPEN:
            raise Conflict("La no conformidad ya está en tratamiento.", code="invalid_transition")
        nc.status = NonConformanceStatus.IN_TREATMENT
        nc.disposition = disposition
        nc.treatment = treatment.strip()[:2000]
        nc.treated_by = request.user  # type: ignore[assignment]
        nc.treated_at = timezone.now()
        _save(nc)
        audit(
            request,
            Action.NONCONFORMANCE_TREATED,
            nc,
            changes={"status": ["open", "in_treatment"], "disposition": disposition},
        )
    return nc


def close_nonconformance(
    request: HttpRequest,
    access: QualityAccess,
    nc: NonConformance,
    *,
    comment: str,
    disposition: str | None = None,
) -> NonConformance:
    _require(access, perms.DECIDE, _plant_ref(nc), "non_conformance", "close", nc)
    comment = clean_reason_text(comment, "comment")
    with transaction.atomic():
        nc = _locked_nc(nc)
        if disposition:
            if disposition not in Disposition.values:
                raise ValidationError({"disposition": ["Elige una disposición."]})
            nc.disposition = disposition
        if not nc.disposition:
            raise ValidationError({"disposition": ["Indica la disposición antes de cerrar."]})
        previous = nc.status
        nc.status = NonConformanceStatus.CLOSED
        nc.closing_comment = comment
        nc.closed_by = request.user  # type: ignore[assignment]
        nc.closed_at = timezone.now()
        _save(nc)
        audit(
            request,
            Action.NONCONFORMANCE_CLOSED,
            nc,
            changes={"status": [previous, "closed"], "disposition": nc.disposition},
            reason=comment,
        )
    return nc


# --- Reglas de secuencia y limpiezas (ADR-0005) ------------------------------------------------------


def create_rule(
    request: HttpRequest,
    access: QualityAccess,
    *,
    company: Company,
    code: str,
    target_recipe: Recipe,
    action: str,
    line: ProductionLine | None = None,
    source_recipe: Recipe | None = None,
    source_material: Material | None = None,
    cleaning_valid_hours: int | None = None,
    description: str = "",
) -> SequenceRule:
    """Crea una regla o la versión siguiente de una regla con el mismo código (la anterior se
    desactiva en la misma transacción)."""
    _require_company(access, perms.MANAGE_RULES, company.pk, "sequence_rule", "create")
    if (source_recipe is None) == (source_material is None):
        raise ValidationError({"source": ["Indica una receta o un material anterior, no ambos."]})
    for name, obj in (
        ("target_recipe", target_recipe),
        ("source_recipe", source_recipe),
        ("source_material", source_material),
    ):
        if obj is not None and obj.company_id != company.pk:
            raise _neutral(name)
    if line is not None and line.plant.company_id != company.pk:
        raise _neutral("line")
    if action != RuleAction.REQUIRE_CLEANING:
        cleaning_valid_hours = None
    with transaction.atomic():
        Company.objects.select_for_update().get(pk=company.pk)
        same = SequenceRule.objects.filter(company=company, code__iexact=code)
        number = (same.aggregate(m=Max("version_no"))["m"] or 0) + 1
        now = timezone.now()
        for previous in same.select_for_update().filter(is_active=True):
            previous.is_active = False
            previous.deactivated_by = request.user  # type: ignore[assignment]
            previous.deactivated_at = now
            _save(previous)
        rule = _create(
            SequenceRule,
            company=company,
            line=line,
            code=code,
            version_no=number,
            source_recipe=source_recipe,
            source_material=source_material,
            target_recipe=target_recipe,
            action=action,
            cleaning_valid_hours=cleaning_valid_hours,
            description=description.strip(),
            created_by=request.user,
        )
        audit(
            request,
            Action.SEQUENCE_RULE_CREATED,
            rule,
            changes={
                "version_no": number,
                "line": line.code if line else None,
                "source_recipe": source_recipe.code if source_recipe else None,
                "source_material": source_material.code if source_material else None,
                "target_recipe": target_recipe.code,
                "action": action,
                "cleaning_valid_hours": cleaning_valid_hours,
            },
        )
    return rule


def deactivate_rule(
    request: HttpRequest, access: QualityAccess, rule: SequenceRule, reason: str
) -> SequenceRule:
    _require_company(
        access, perms.MANAGE_RULES, rule.company_id, "sequence_rule", "deactivate", rule
    )
    reason = clean_reason_text(reason)
    with transaction.atomic():
        rule = SequenceRule.objects.select_for_update().get(pk=rule.pk)
        if not rule.is_active:
            raise Conflict("La regla ya está inactiva.", code="rule_inactive")
        rule.is_active = False
        rule.deactivated_by = request.user  # type: ignore[assignment]
        rule.deactivated_at = timezone.now()
        _save(rule)
        audit(
            request,
            Action.SEQUENCE_RULE_DEACTIVATED,
            rule,
            changes={"is_active": [True, False]},
            reason=reason,
        )
    return rule


def record_cleaning(
    request: HttpRequest,
    access: QualityAccess,
    line: ProductionLine,
    *,
    cleaning_type: str,
    started_at: datetime,
    ended_at: datetime,
    responsible: Any = None,
    observation: str = "",
) -> CleaningRecord:
    plant_ref = (line.plant_id, line.plant.company_id)
    _require(access, perms.RECORD_CLEANING, plant_ref, "cleaning_record", "create")
    if ended_at < started_at:
        raise ValidationError({"ended_at": ["El fin no puede ser anterior al inicio."]})
    if ended_at > timezone.now() + CLOCK_SKEW:
        raise ValidationError({"ended_at": ["El fin no puede ser futuro."]})
    if not cleaning_type.strip():
        raise ValidationError({"cleaning_type": ["Indica el tipo de limpieza."]})
    person = responsible or request.user
    if not getattr(person, "is_active", False):
        raise _neutral("responsible")
    with transaction.atomic():
        record = _create(
            CleaningRecord,
            company_id=line.plant.company_id,
            plant_id=line.plant_id,
            line=line,
            cleaning_type=cleaning_type.strip()[:150],
            started_at=started_at,
            ended_at=ended_at,
            responsible=person,
            observation=observation.strip()[:500],
            recorded_by=request.user,
        )
        audit(
            request,
            Action.CLEANING_RECORDED,
            record,
            code=line.code,
            changes={
                "cleaning_type": record.cleaning_type,
                "started_at": started_at.isoformat(),
                "ended_at": ended_at.isoformat(),
                "responsible": str(getattr(person, "public_id", person.pk)),
            },
        )
    return record


@dataclass(frozen=True)
class RuleVerdict:
    rule: SequenceRule
    satisfied: bool
    cleaning: CleaningRecord | None


def last_run(line: ProductionLine) -> ProductionRun | None:
    return (
        ProductionRun.objects.filter(
            line=line, status__in=(RunStatus.COMPLETED, RunStatus.ABORTED), ended_at__isnull=False
        )
        .select_related("batch__recipe_version")
        .order_by("-ended_at")
        .first()
    )


def evaluate_sequence(
    line: ProductionLine, recipe_id: UUID, at: datetime
) -> tuple[ProductionRun | None, list[RuleVerdict]]:
    """Reglas que aplican al pasar de la última ejecución terminada o abortada de la línea a la
    receta indicada, y si cada una se cumple."""
    previous = last_run(line)
    if previous is None:
        return None, []
    source_recipe = previous.recipe_version.recipe_id
    materials = {
        UUID(r["material"]["id"]) for r in (previous.snapshot or {}).get("requirements", [])
    }
    company_id = line.plant.company_id
    rules = (
        SequenceRule.objects.filter(
            company_id=company_id, is_active=True, target_recipe_id=recipe_id
        )
        .filter(Q(line__isnull=True) | Q(line=line))
        .select_related("source_recipe", "source_material", "target_recipe", "line")
        .order_by("code")
    )
    verdicts: list[RuleVerdict] = []
    for rule in rules:
        matches = (rule.source_recipe_id == source_recipe) or (
            rule.source_material_id is not None and rule.source_material_id in materials
        )
        if not matches:
            continue
        if rule.action == RuleAction.BLOCK:
            verdicts.append(RuleVerdict(rule, False, None))
            continue
        cleanings = CleaningRecord.objects.filter(
            line=line, ended_at__gte=previous.ended_at, ended_at__lte=at
        )
        if rule.cleaning_valid_hours:
            cleanings = cleanings.filter(
                ended_at__gte=at - timedelta(hours=rule.cleaning_valid_hours)
            )
        cleaning = cleanings.order_by("-ended_at").first()
        verdicts.append(RuleVerdict(rule, cleaning is not None, cleaning))
    return previous, verdicts


def rule_summary(verdict: RuleVerdict) -> dict[str, Any]:
    rule = verdict.rule
    return {
        "rule": str(rule.pk),
        "code": rule.code,
        "version_no": rule.version_no,
        "action": rule.action,
        "source_recipe": rule.source_recipe.code if rule.source_recipe_id else None,
        "source_material": rule.source_material.code if rule.source_material_id else None,
        "target_recipe": rule.target_recipe.code,
        "satisfied": verdict.satisfied,
        "cleaning": str(verdict.cleaning.pk) if verdict.cleaning else None,
    }


def sequence_restriction(context: StartContext) -> dict[str, Any] | None:
    """Restricción de inicio del Sprint 07: aplica las reglas de secuencia (ADR-0005)."""
    version = context.order.recipe_version
    if version is None:
        return None
    previous, verdicts = evaluate_sequence(context.line, version.recipe_id, context.at)
    if not verdicts:
        return None
    summaries = [rule_summary(v) for v in verdicts]
    blocked = [v for v in verdicts if v.rule.action == RuleAction.BLOCK]
    if blocked:
        raise Conflict(
            "Una regla de secuencia impide producir esta receta después de la anterior.",
            code="sequence_restricted",
            fields={
                "rules": [f"{v.rule.code}: {v.rule.description or 'bloqueo'}" for v in blocked]
            },
        )
    missing = [v for v in verdicts if not v.satisfied]
    if missing:
        raise Conflict(
            "Registra la limpieza de la línea antes de iniciar.",
            code="cleaning_required",
            fields={
                "rules": [f"{v.rule.code}: {v.rule.description or 'limpieza'}" for v in missing]
            },
        )
    return {
        "sequence_rules": summaries,
        "previous_run": str(previous.pk) if previous else None,
    }


def sequence_warnings(line: ProductionLine, recipe_id: UUID | None) -> list[dict[str, Any]]:
    """Avisos para la cola de órdenes (Sprint 06): reglas que hoy impedirían iniciar."""
    if recipe_id is None:
        return []
    _previous, verdicts = evaluate_sequence(line, recipe_id, timezone.now())
    return [rule_summary(v) for v in verdicts if not v.satisfied]


def user_by_public_id(public_id: Any) -> Any:
    User = get_user_model()
    return User.objects.filter(public_id=public_id, is_active=True).first()
