"""Auditoría de inventario: actor, empresa, planta, entidad, cambios redactados, motivo y correlación."""

from typing import Any
from uuid import UUID

from django.db.models import Model
from django.http import HttpRequest

from apps.audit.models import AuditEvent
from apps.audit.services import record
from apps.catalog.audit import plain as _plain


def plain(value: Any) -> Any:
    """Valores JSON: un registro se audita por su id; listas y diccionarios, recursivamente."""
    if isinstance(value, Model):
        return str(value.pk)
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set):
        return [plain(v) for v in value]
    return _plain(value)


def audit(
    request: HttpRequest | None,
    action: str,
    obj: Model,
    *,
    code: str = "",
    changes: dict[str, Any] | None = None,
    reason: str = "",
    **details: Any,
) -> AuditEvent:
    extra = {key: plain(value) for key, value in details.items()}
    if reason:
        extra["reason"] = reason
    return record(
        request,
        action,
        actor=getattr(request, "user", None) if request else None,
        entity_type=getattr(obj, "entity_type", obj._meta.model_name or ""),
        entity_id=str(obj.pk),
        company_id=getattr(obj, "company_id", None),
        plant_id=getattr(obj, "plant_id", None),
        changes=plain(changes) if changes is not None else None,
        code=code or str(getattr(obj, "code", "") or ""),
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
        AuditEvent.Action.INVENTORY_DENIED,
        actor=getattr(request, "user", None),
        entity_type=entity_type,
        entity_id=entity_id,
        company_id=company_id,
        plant_id=plant_id,
        outcome=AuditEvent.Outcome.DENIED,
        operation=operation,
        reason_code="no_permission",
    )
