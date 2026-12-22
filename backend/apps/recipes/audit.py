"""Auditoría de recetas: actor, empresa, entidad, cambios redactados, motivo y correlación."""

from typing import Any
from uuid import UUID

from django.db.models import Model
from django.http import HttpRequest

from apps.audit.models import AuditEvent
from apps.audit.services import diff, record
from apps.catalog.audit import plain

_SKIP = {"created_at", "updated_at", "created_by", "updated_by", "company", "editor_ids"}


def snapshot(obj: Model) -> dict[str, Any]:
    data: dict[str, Any] = {}
    for item in obj._meta.concrete_fields:
        if item.name in _SKIP or item.primary_key or item.name == "content":
            continue
        data[item.name] = plain(getattr(obj, item.attname))
    return data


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
    code = getattr(obj, "code", "")
    if not code and hasattr(obj, "recipe"):
        code = f"{obj.recipe.code} v{obj.version_no}"  # type: ignore[attr-defined]
    return record(
        request,
        action,
        actor=getattr(request, "user", None),
        entity_type=getattr(obj, "entity_type", obj._meta.model_name or ""),
        entity_id=str(obj.pk),
        company_id=getattr(obj, "company_id", None),
        changes=changes,
        code=code,
        **extra,
    )


def audit_denied(
    request: HttpRequest,
    entity_type: str,
    operation: str,
    *,
    company_id: UUID | None = None,
    entity_id: str = "",
) -> AuditEvent:
    return record(
        request,
        AuditEvent.Action.RECIPES_DENIED,
        actor=getattr(request, "user", None),
        entity_type=entity_type,
        entity_id=entity_id,
        company_id=company_id,
        outcome=AuditEvent.Outcome.DENIED,
        operation=operation,
        reason_code="no_permission",
    )


__all__ = ["audit", "audit_denied", "diff", "snapshot"]
