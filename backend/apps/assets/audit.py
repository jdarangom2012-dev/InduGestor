"""Auditoría de recursos: actor, empresa, planta, entidad, cambios redactados y correlación.

``connection_profile_ref`` nunca llega a la auditoría: se registra si está configurado y su
revisión. El historial de cada registro es la consulta de estos eventos inmutables.
"""

from typing import Any
from uuid import UUID

from django.db.models import Model
from django.http import HttpRequest

from apps.audit.models import AuditEvent
from apps.audit.services import diff, record
from apps.catalog.audit import plain

_SKIP = {"created_at", "updated_at", "created_by", "updated_by", "company"}


def snapshot(obj: Model) -> dict[str, Any]:
    data: dict[str, Any] = {}
    for field in obj._meta.concrete_fields:
        if field.name in _SKIP or field.primary_key:
            continue
        value = getattr(obj, field.attname)
        if field.name == "connection_profile_ref":
            data["profile_configured"] = bool(value)
            continue
        data[field.name] = plain(value)
    return data


def scope_of(obj: Model | None) -> tuple[UUID | None, UUID | None]:
    """(empresa, planta) responsables del registro."""
    if obj is None:
        return None, None
    if obj._meta.label == "organization.Plant":
        return obj.company_id, obj.pk  # type: ignore[attr-defined]
    for name in ("equipment_type", "logical_signal"):
        if not hasattr(obj, "company_id") and not hasattr(obj, "plant_id") and hasattr(obj, name):
            return scope_of(getattr(obj, name))
    plant = getattr(obj, "plant", None)
    if plant is not None:
        return plant.company_id, plant.pk
    return getattr(obj, "company_id", None), None


def audit(
    request: HttpRequest,
    action: str,
    obj: Model,
    *,
    before: dict[str, Any] | None = None,
    changes: dict[str, Any] | None = None,
    reason: str = "",
    **details: Any,
) -> AuditEvent | None:
    """Registra la acción. Con ``before`` calcula los cambios; sin cambios no registra nada."""
    if before is not None:
        changes = diff(before, snapshot(obj))
        if not changes:
            return None
    extra = {key: plain(value) for key, value in details.items()}
    if reason:
        extra["reason"] = reason
    company_id, plant_id = scope_of(obj)
    return record(
        request,
        action,
        actor=getattr(request, "user", None),
        entity_type=getattr(obj, "entity_type", obj._meta.model_name or ""),
        entity_id=str(obj.pk),
        company_id=company_id,
        plant_id=plant_id,
        changes=changes,
        code=getattr(obj, "code", ""),
        **extra,
    )


def audit_denied(
    request: HttpRequest,
    entity_type: str,
    operation: str,
    *,
    company_id: UUID | None = None,
    plant_id: UUID | None = None,
    entity_id: str = "",
) -> AuditEvent:
    return record(
        request,
        AuditEvent.Action.ASSETS_DENIED,
        actor=getattr(request, "user", None),
        entity_type=entity_type,
        entity_id=entity_id,
        company_id=company_id,
        plant_id=plant_id,
        outcome=AuditEvent.Outcome.DENIED,
        operation=operation,
        reason_code="no_permission",
    )
