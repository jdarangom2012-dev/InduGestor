"""Servicios de paros: causas, eventos, estados automáticos y calendario productivo.

Cada operación bloquea lo que cambia (causa, paro o calendario) y comprueba dentro de la
transacción. Una regla violada en la base se traduce a 409 con un código estable. Ningún servicio
lee ni escribe PLC, OPC UA, Modbus o SCADA: los estados automáticos entran por
``record_state``/``close_state``, el contrato que usará HMI Lite.
"""

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import Model, Q
from django.http import HttpRequest
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.assets.models import Equipment, EquipmentType
from apps.audit.models import AuditEvent
from apps.catalog.validators import clean_reason
from apps.common.errors import MESSAGES, Conflict
from apps.execution.models import ExecutionReason, ProductionRun, ReasonCategory
from apps.organization.models import Company, Plant, ProductionLine, Shift

from . import access as perms
from .access import DowntimeAccess
from .audit import audit
from .calendar import shift_bounds, windows
from .models import (
    MAX_LEVEL,
    STOP_STATES,
    CalendarException,
    DowntimeEvent,
    DowntimeReason,
    DowntimeSource,
    EquipmentStateEvent,
    ExceptionKind,
    PauseReasonLink,
    ProductionCalendar,
    ShiftBreak,
    StateSource,
)

Action = AuditEvent.Action
NOT_VISIBLE = "No existe o no tienes acceso."
CLOCK_SKEW = timedelta(minutes=5)

CONSTRAINTS: dict[str, tuple[str, str]] = {
    "dtm_reason_code_uniq": ("duplicate_code", "Ya existe una causa con ese código en la empresa."),
    "dtm_reason_depth": ("max_depth", "El catálogo tiene como máximo 3 niveles."),
    "dtm_reason_immutable": ("reason_immutable", "La causa padre y el código no cambian."),
    "dtm_event_overlap": (
        "downtime_overlap",
        "Ya hay un paro manual de la línea en ese intervalo.",
    ),
    "dtm_event_classified": (
        "already_classified",
        "El paro ya está clasificado: corrígelo si la causa no es la correcta.",
    ),
    "dtm_event_ended": (
        "already_ended",
        "El paro ya terminó: corrígelo si la duración no es correcta.",
    ),
    "dtm_event_immutable": ("downtime_immutable", "El paro ya fue corregido y no cambia."),
    "dtm_line_plant": ("invalid_reference", NOT_VISIBLE),
    "dtm_equipment_line": ("invalid_reference", NOT_VISIBLE),
    "dtm_event_run_line": ("invalid_reference", NOT_VISIBLE),
    "dtm_cal_shift": ("invalid_reference", NOT_VISIBLE),
    "dtm_cal_row_immutable": ("calendar_row_removed", "Esa fila del calendario ya fue retirada."),
}


class DowntimeDenied(PermissionDenied):
    """403 con los datos que se auditan como ``downtime.denied``."""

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


def _plant_ref(obj: Any) -> tuple[UUID, UUID]:
    return (obj.plant_id, obj.company_id)


def require(
    access: DowntimeAccess, perm: str, plant: Any, entity: str, op: str, obj: Any = None
) -> None:
    if not access.can(perm, plant):
        plant_id, company_id = (
            (plant.pk, plant.company_id) if isinstance(plant, Plant) else (plant[0], plant[1])
        )
        raise DowntimeDenied(entity, op, obj, company_id=company_id, plant_id=plant_id)


def _require_company(
    access: DowntimeAccess, perm: str, company_id: UUID, entity: str, op: str, obj: Any = None
) -> None:
    if not access.can_company(perm, company_id):
        raise DowntimeDenied(entity, op, obj, company_id=company_id)


def seconds(start: datetime, end: datetime | None) -> int | None:
    return None if end is None else int((end - start).total_seconds())


def _not_future(value: datetime, field_name: str) -> None:
    if value > timezone.now() + CLOCK_SKEW:
        raise ValidationError({field_name: ["La hora no puede ser futura."]})


def _range(started_at: datetime, ended_at: datetime | None) -> None:
    _not_future(started_at, "started_at")
    if ended_at is not None:
        _not_future(ended_at, "ended_at")
        if ended_at < started_at:
            raise ValidationError({"ended_at": ["El fin no puede ser anterior al inicio."]})


# --- Causas ---------------------------------------------------------------------------------------


def _types(company: Company, ids: list[Any] | None) -> list[EquipmentType] | None:
    if ids is None:
        return None
    found = list(EquipmentType.objects.filter(company=company, pk__in=ids))
    if len(found) != len(set(ids)):
        raise _neutral("equipment_types")
    return found


def create_reason(
    request: HttpRequest,
    access: DowntimeAccess,
    *,
    company: Company,
    parent: DowntimeReason | None,
    code: str,
    name: str,
    planned: bool,
    category: str,
    equipment_types: list[Any] | None = None,
) -> DowntimeReason:
    _require_company(access, perms.MANAGE_REASONS, company.pk, "downtime_reason", "create")
    if parent is not None:
        if parent.company_id != company.pk:
            raise _neutral("parent")
        if not parent.is_active:
            raise Conflict("La causa padre está inactiva.", code="parent_inactive")
        if parent.level >= MAX_LEVEL:
            raise Conflict("El catálogo tiene como máximo 3 niveles.", code="max_depth")
    types = _types(company, equipment_types)
    with transaction.atomic():
        reason = _create(
            DowntimeReason,
            company=company,
            parent=parent,
            code=code.strip(),
            name=name.strip(),
            planned=planned,
            category=category,
            created_by=request.user,
        )
        if types:
            reason.equipment_types.set(types)
        reason.refresh_from_db()
        audit(
            request,
            Action.DOWNTIME_REASON_CREATED,
            reason,
            changes={
                "parent": str(parent.pk) if parent else None,
                "planned": planned,
                "category": category,
                "level": reason.level,
            },
        )
    return reason


def update_reason(
    request: HttpRequest, access: DowntimeAccess, reason: DowntimeReason, data: dict[str, Any]
) -> DowntimeReason:
    _require_company(
        access, perms.MANAGE_REASONS, reason.company_id, "downtime_reason", "update", reason
    )
    company = Company.objects.get(pk=reason.company_id)
    types = _types(company, data.pop("equipment_types", None))
    with transaction.atomic():
        reason = DowntimeReason.objects.select_for_update().get(pk=reason.pk)
        changes: dict[str, Any] = {}
        for name in ("name", "planned", "category", "is_active"):
            if name in data and getattr(reason, name) != data[name]:
                value = data[name].strip() if isinstance(data[name], str) else data[name]
                changes[name] = [getattr(reason, name), value]
                setattr(reason, name, value)
        if (
            changes.get("is_active") == [True, False]
            and reason.children.filter(is_active=True).exists()
        ):
            raise Conflict(
                "Desactiva primero las causas que dependen de esta.", code="has_active_children"
            )
        if (
            changes.get("is_active") == [False, True]
            and reason.parent
            and not reason.parent.is_active
        ):
            raise Conflict("La causa padre está inactiva.", code="parent_inactive")
        _save(reason)
        if types is not None:
            before = sorted(str(t) for t in reason.equipment_types.values_list("pk", flat=True))
            after = sorted(str(t.pk) for t in types)
            if before != after:
                reason.equipment_types.set(types)
                changes["equipment_types"] = [before, after]
        if changes:
            audit(request, Action.DOWNTIME_REASON_UPDATED, reason, changes=changes)
    return reason


def is_leaf(reason: DowntimeReason) -> bool:
    return not reason.children.filter(is_active=True).exists()


def check_classifiable(reason: DowntimeReason, company_id: UUID, equipment_id: Any = None) -> None:
    """Se clasifica con una causa activa, sin subcausas activas, aplicable al equipo."""
    if reason.company_id != company_id:
        raise _neutral("reason")
    if not reason.is_active:
        raise ValidationError({"reason": ["La causa está inactiva."]})
    if not is_leaf(reason):
        raise ValidationError({"reason": ["Elige la causa más específica (sin subcausas)."]})
    if equipment_id is not None:
        allowed = set(reason.equipment_types.values_list("pk", flat=True))
        if allowed:
            equipment_type = (
                Equipment.objects.filter(pk=equipment_id)
                .values_list("equipment_type_id", flat=True)
                .first()
            )
            if equipment_type not in allowed:
                raise ValidationError({"reason": ["La causa no aplica a este tipo de equipo."]})


def link_pause_reason(
    request: HttpRequest,
    access: DowntimeAccess,
    execution_reason: ExecutionReason,
    reason: DowntimeReason | None,
) -> PauseReasonLink | None:
    _require_company(
        access, perms.MANAGE_REASONS, execution_reason.company_id, "pause_reason_link", "update"
    )
    if execution_reason.category != ReasonCategory.PAUSE:
        raise _neutral("execution_reason")
    if reason is not None:
        check_classifiable(reason, execution_reason.company_id)
    with transaction.atomic():
        link = (
            PauseReasonLink.objects.select_for_update()
            .filter(execution_reason=execution_reason)
            .first()
        )
        before = str(link.reason_id) if link else None
        if reason is None:
            if link is not None:
                link.delete()
            result = None
        else:
            if link is None:
                link = PauseReasonLink(
                    company_id=execution_reason.company_id, execution_reason=execution_reason
                )
            link.reason = reason
            link.updated_by = request.user  # type: ignore[assignment]
            _save(link)
            result = link
        audit(
            request,
            Action.DOWNTIME_PAUSE_LINKED,
            execution_reason,
            code=execution_reason.code,
            changes={"reason": [before, str(reason.pk) if reason else None]},
        )
    return result


# --- Paros ----------------------------------------------------------------------------------------


def _run_at(line: ProductionLine, at: datetime) -> ProductionRun | None:
    return (
        ProductionRun.objects.filter(line=line, started_at__lte=at)
        .filter(Q(ended_at__isnull=True) | Q(ended_at__gt=at))
        .order_by("-started_at")
        .first()
    )


def record_manual(
    request: HttpRequest,
    access: DowntimeAccess,
    *,
    line: ProductionLine,
    equipment: Equipment | None,
    started_at: datetime,
    ended_at: datetime | None,
    reason: DowntimeReason | None,
    comment: str = "",
) -> DowntimeEvent:
    plant = Plant.objects.get(pk=line.plant_id)
    require(access, perms.CLASSIFY, plant, "downtime_event", "create")
    if equipment is not None and equipment.line_id != line.pk:
        raise _neutral("equipment")
    _range(started_at, ended_at)
    if reason is not None:
        check_classifiable(reason, plant.company_id, equipment.pk if equipment else None)
    now = timezone.now()
    with transaction.atomic():
        event = _create(
            DowntimeEvent,
            company_id=plant.company_id,
            plant=plant,
            line=line,
            equipment=equipment,
            run=_run_at(line, started_at),
            source=DowntimeSource.MANUAL,
            reason=reason,
            started_at=started_at,
            ended_at=ended_at,
            comment=comment.strip(),
            classified_by=request.user if reason else None,
            classified_at=now if reason else None,
            created_by=request.user,
        )
        audit(
            request,
            Action.DOWNTIME_RECORDED,
            event,
            code=line.code,
            changes={
                "started_at": started_at,
                "ended_at": ended_at,
                "reason": str(reason.pk) if reason else None,
            },
        )
    return event


def _locked(event: DowntimeEvent) -> DowntimeEvent:
    event = DowntimeEvent.objects.select_for_update().get(pk=event.pk)
    if event.superseded_by_id is not None:
        raise Conflict("El paro ya fue corregido y no cambia.", code="downtime_immutable")
    return event


def end_event(
    request: HttpRequest, access: DowntimeAccess, event: DowntimeEvent, ended_at: datetime
) -> DowntimeEvent:
    require(access, perms.CLASSIFY, _plant_ref(event), "downtime_event", "end", event)
    if event.source != DowntimeSource.MANUAL:
        raise Conflict(
            "Este paro lo termina su origen (reanudar la ejecución o el estado automático).",
            code="ended_by_source",
        )
    _range(event.started_at, ended_at)
    with transaction.atomic():
        event = _locked(event)
        if event.ended_at is not None:
            raise Conflict(CONSTRAINTS["dtm_event_ended"][1], code="already_ended")
        event.ended_at = ended_at
        _save(event)
        audit(request, Action.DOWNTIME_ENDED, event, changes={"ended_at": [None, ended_at]})
    return event


def classify(
    request: HttpRequest,
    access: DowntimeAccess,
    event: DowntimeEvent,
    reason: DowntimeReason,
    comment: str = "",
) -> DowntimeEvent:
    require(access, perms.CLASSIFY, _plant_ref(event), "downtime_event", "classify", event)
    check_classifiable(reason, event.company_id, event.equipment_id)
    with transaction.atomic():
        event = _locked(event)
        if event.reason_id is not None:
            raise Conflict(CONSTRAINTS["dtm_event_classified"][1], code="already_classified")
        event.reason = reason
        event.classified_by = request.user  # type: ignore[assignment]
        event.classified_at = timezone.now()
        if comment.strip():
            event.comment = comment.strip()
        _save(event)
        audit(
            request,
            Action.DOWNTIME_CLASSIFIED,
            event,
            changes={"reason": [None, str(reason.pk)], "planned": reason.planned},
        )
    return event


def correct(
    request: HttpRequest,
    access: DowntimeAccess,
    event: DowntimeEvent,
    *,
    reason: DowntimeReason | None,
    started_at: datetime | None,
    ended_at: datetime | None,
    correction_reason: str,
) -> DowntimeEvent:
    """Crea un paro nuevo que reemplaza al anterior (decisión 8): nunca reescribe la fuente."""
    require(access, perms.CORRECT, _plant_ref(event), "downtime_event", "correct", event)
    correction_reason = clean_reason_text(correction_reason, "correction_reason")
    with transaction.atomic():
        event = _locked(event)
        if event.ended_at is None:
            raise Conflict("Termina el paro antes de corregirlo.", code="downtime_open")
        new_reason = reason or (
            DowntimeReason.objects.get(pk=event.reason_id) if event.reason_id else None
        )
        if new_reason is None:
            raise ValidationError({"reason": ["Indica la causa."]})
        if reason is not None:
            check_classifiable(reason, event.company_id, event.equipment_id)
        new_start = started_at or event.started_at
        new_end = ended_at or event.ended_at
        _range(new_start, new_end)
        same = (
            new_reason.pk == event.reason_id
            and new_start == event.started_at
            and new_end == event.ended_at
        )
        if same:
            raise ValidationError({"non_field_errors": ["La corrección no cambia nada."]})
        now = timezone.now()
        replacement = _create(
            DowntimeEvent,
            company_id=event.company_id,
            plant_id=event.plant_id,
            line_id=event.line_id,
            equipment_id=event.equipment_id,
            run_id=event.run_id,
            source=event.source,
            reason=new_reason,
            started_at=new_start,
            ended_at=new_end,
            comment=event.comment,
            corrects=event,
            correction_reason=correction_reason,
            classified_by=request.user,
            classified_at=now,
            created_by=request.user,
        )
        event.superseded_by = replacement
        _save(event)
        audit(
            request,
            Action.DOWNTIME_CORRECTED,
            replacement,
            changes={
                "reason": [str(event.reason_id) if event.reason_id else None, str(new_reason.pk)],
                "started_at": [event.started_at, new_start],
                "ended_at": [event.ended_at, new_end],
            },
            reason=correction_reason,
            corrects=str(event.pk),
        )
    return replacement


def history(event: DowntimeEvent) -> list[DowntimeEvent]:
    """Cadena completa del paro: el original y sus correcciones, del más antiguo al vigente."""
    chain = [event]
    current = event
    while current.corrects_id is not None:
        current = DowntimeEvent.objects.get(pk=current.corrects_id)
        chain.insert(0, current)
    current = event
    while current.superseded_by_id is not None:
        current = DowntimeEvent.objects.get(pk=current.superseded_by_id)
        chain.append(current)
    return chain


# --- Estados automáticos (contrato HMI Lite; sin adaptador en este sprint) -----------------------


def record_state(
    *,
    line: ProductionLine,
    equipment: Equipment | None,
    state: str,
    source: str,
    external_id: str,
    started_at: datetime,
    ended_at: datetime | None = None,
    confidence: Decimal = Decimal(1),
) -> EquipmentStateEvent:
    """Idempotente por (fuente, línea, identificador externo). Un estado de paro abre un paro
    automático sin clasificar, que aparece en la bandeja."""
    if source not in StateSource.values:
        raise ValidationError({"source": ["Fuente no válida."]})
    plant = Plant.objects.get(pk=line.plant_id)
    existing = EquipmentStateEvent.objects.filter(
        source=source, line=line, external_id=external_id
    ).first()
    if existing is not None:
        return existing
    with transaction.atomic():
        event = _create(
            EquipmentStateEvent,
            company_id=plant.company_id,
            plant=plant,
            line=line,
            equipment=equipment,
            state=state,
            source=source,
            external_id=external_id,
            started_at=started_at,
            ended_at=ended_at,
            confidence=confidence,
        )
        if state in STOP_STATES:
            _create(
                DowntimeEvent,
                company_id=plant.company_id,
                plant=plant,
                line=line,
                equipment=equipment,
                run=_run_at(line, started_at),
                state_event=event,
                source=DowntimeSource.AUTOMATIC,
                started_at=started_at,
                ended_at=ended_at,
            )
        audit(
            None,
            Action.STATE_EVENT_RECEIVED,
            event,
            code=line.code,
            changes={"state": state, "source": source, "conflict": event.conflict},
        )
    return event


def close_state(*, source: str, line: ProductionLine, external_id: str, ended_at: datetime) -> None:
    with transaction.atomic():
        event = (
            EquipmentStateEvent.objects.select_for_update()
            .filter(source=source, line=line, external_id=external_id)
            .first()
        )
        if event is None or event.ended_at is not None:
            return
        event.ended_at = ended_at
        _save(event)
        DowntimeEvent.objects.filter(
            state_event=event, ended_at__isnull=True, superseded_by__isnull=True
        ).update(ended_at=ended_at)


# --- Calendario -----------------------------------------------------------------------------------


def calendar_for(plant: Plant, *, lock: bool = False) -> ProductionCalendar:
    calendar, _ = ProductionCalendar.objects.get_or_create(
        plant=plant, defaults={"company_id": plant.company_id}
    )
    if lock:
        calendar = ProductionCalendar.objects.select_for_update().get(pk=calendar.pk)
    return calendar


def _bump(request: HttpRequest, calendar: ProductionCalendar) -> int:
    """La primera modificación usa la versión 1; las siguientes suben la versión."""
    touched = (
        ShiftBreak.objects.filter(calendar=calendar).exists()
        or CalendarException.objects.filter(calendar=calendar).exists()
    )
    if touched:
        calendar.version += 1
    calendar.updated_by = request.user  # type: ignore[assignment]
    _save(calendar)
    return calendar.version


def _shift_of(plant: Plant, shift: Shift | None, field_name: str = "shift") -> Shift | None:
    if shift is not None and shift.plant_id != plant.pk:
        raise _neutral(field_name)
    return shift


def add_break(
    request: HttpRequest,
    access: DowntimeAccess,
    plant: Plant,
    *,
    shift: Shift,
    name: str,
    start_time: time,
    minutes: int,
) -> ShiftBreak:
    require(access, perms.MANAGE_CALENDAR, plant, "production_calendar", "add_break")
    _shift_of(plant, shift)
    reference = shift.effective_from
    zone = ZoneInfo(plant.timezone)
    s_start, s_end = shift_bounds(shift, plant, reference)

    def local_break(start: time, length: int) -> tuple[datetime, datetime]:
        day = reference if start >= shift.start_time else reference + timedelta(days=1)
        local = datetime.combine(day, start).replace(tzinfo=zone)
        return local.astimezone(UTC), (local + timedelta(minutes=length)).astimezone(UTC)

    b_start, b_end = local_break(start_time, minutes)
    if b_start < s_start or b_end > s_end:
        raise ValidationError({"start_time": ["El descanso debe quedar dentro del turno."]})
    with transaction.atomic():
        calendar = calendar_for(plant, lock=True)
        current = [
            brk
            for brk in ShiftBreak.objects.filter(
                calendar=calendar, shift=shift, removed_in__isnull=True
            )
        ]
        for brk in current:
            o_start, o_end = local_break(brk.start_time, brk.minutes)
            if o_start < b_end and b_start < o_end:
                raise Conflict("Se cruza con otro descanso del turno.", code="break_overlap")
        version = _bump(request, calendar)
        brk = _create(
            ShiftBreak,
            company_id=plant.company_id,
            calendar=calendar,
            shift=shift,
            name=name.strip(),
            start_time=start_time,
            minutes=minutes,
            added_in=version,
            created_by=request.user,
        )
        audit(
            request,
            Action.CALENDAR_CHANGED,
            calendar,
            code=plant.code,
            changes={
                "break_added": {
                    "shift": shift.code,
                    "start": start_time.strftime("%H:%M"),
                    "minutes": minutes,
                }
            },
            version=version,
        )
    return brk


def _remove(request: HttpRequest, access: DowntimeAccess, row: Any, label: str) -> int:
    calendar = ProductionCalendar.objects.get(pk=row.calendar_id)
    plant = Plant.objects.get(pk=calendar.plant_id)
    require(access, perms.MANAGE_CALENDAR, plant, "production_calendar", f"remove_{label}")
    with transaction.atomic():
        calendar = calendar_for(plant, lock=True)
        row = type(row).objects.select_for_update().get(pk=row.pk)
        if row.removed_in is not None:
            raise Conflict(CONSTRAINTS["dtm_cal_row_immutable"][1], code="calendar_row_removed")
        version = _bump(request, calendar)
        row.removed_in = version
        _save(row)
        audit(
            request,
            Action.CALENDAR_CHANGED,
            calendar,
            code=plant.code,
            changes={f"{label}_removed": str(row.pk)},
            version=version,
        )
    return version


def remove_break(request: HttpRequest, access: DowntimeAccess, brk: ShiftBreak) -> int:
    return _remove(request, access, brk, "break")


def add_exception(
    request: HttpRequest,
    access: DowntimeAccess,
    plant: Plant,
    *,
    day: date,
    kind: str,
    shift: Shift | None,
    start_time: time | None,
    end_time: time | None,
    name: str,
) -> CalendarException:
    require(access, perms.MANAGE_CALENDAR, plant, "production_calendar", "add_exception")
    _shift_of(plant, shift)
    if kind == ExceptionKind.EXTRA_SHIFT:
        if start_time is None or end_time is None or start_time == end_time:
            raise ValidationError({"start_time": ["Indica el inicio y el fin del turno extra."]})
        shift = None
    else:
        start_time = end_time = None
        if kind == ExceptionKind.HOLIDAY:
            shift = None
    with transaction.atomic():
        calendar = calendar_for(plant, lock=True)
        duplicate = CalendarException.objects.filter(
            calendar=calendar, date=day, kind=kind, shift=shift, removed_in__isnull=True
        )
        if kind == ExceptionKind.EXTRA_SHIFT:
            duplicate = duplicate.filter(start_time=start_time)
        if duplicate.exists():
            raise Conflict("Esa excepción ya existe para la fecha.", code="duplicate_exception")
        if kind == ExceptionKind.EXTRA_SHIFT:
            zone = ZoneInfo(plant.timezone)
            e_start = (
                datetime.combine(day, start_time).replace(tzinfo=zone).astimezone(UTC)  # type: ignore[arg-type]
            )
            e_end_day = day + timedelta(days=1) if end_time <= start_time else day  # type: ignore[operator]
            e_end = (
                datetime.combine(e_end_day, end_time).replace(tzinfo=zone).astimezone(UTC)  # type: ignore[arg-type]
            )
            planned = windows(plant, e_start - timedelta(days=1), e_end + timedelta(days=1))
            if any(w.start < e_end and e_start < w.end for w in planned):
                raise Conflict(
                    "El turno extra se cruza con un turno planificado.", code="extra_shift_overlap"
                )
        version = _bump(request, calendar)
        exception = _create(
            CalendarException,
            company_id=plant.company_id,
            calendar=calendar,
            date=day,
            kind=kind,
            shift=shift,
            start_time=start_time,
            end_time=end_time,
            name=name.strip(),
            added_in=version,
            created_by=request.user,
        )
        audit(
            request,
            Action.CALENDAR_CHANGED,
            calendar,
            code=plant.code,
            changes={
                "exception_added": {
                    "date": day.isoformat(),
                    "kind": kind,
                    "shift": shift.code if shift else None,
                }
            },
            version=version,
        )
    return exception


def remove_exception(request: HttpRequest, access: DowntimeAccess, exc: CalendarException) -> int:
    return _remove(request, access, exc, "exception")
