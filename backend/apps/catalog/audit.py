"""Auditoría del catálogo: actor, empresa, entidad, cambios redactados, motivo y correlación.

Los cambios usan el formato del Sprint 02: ``{"campo": {"before": x, "after": y}}``. El
historial de un registro es la consulta de estos eventos (inmutables, solo inserción).
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from django.db.models import Model
from django.http import HttpRequest

from apps.audit.models import AuditEvent
from apps.audit.redaction import redact
from apps.audit.services import client_ip, diff, record
from apps.common.correlation import get_correlation_id

_SKIP = {"created_at", "updated_at", "created_by", "updated_by", "content"}


def plain(value: Any) -> Any:
    if isinstance(value, UUID | Decimal):
        return str(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    return value


def snapshot(obj: Model) -> dict[str, Any]:
    data: dict[str, Any] = {}
    for field in obj._meta.concrete_fields:
        if field.name in _SKIP or field.primary_key:
            continue
        data[field.name] = plain(getattr(obj, field.attname))
    return data


def changes_between(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    return diff(before, after)


def _company(obj: Model) -> UUID | None:
    return getattr(obj, "company_id", None)


def audit(
    request: HttpRequest,
    action: str,
    obj: Model,
    *,
    changes: dict[str, Any] | None = None,
    reason: str = "",
    outcome: str = AuditEvent.Outcome.SUCCESS,
    **details: Any,
) -> AuditEvent:
    extra = {key: plain(value) for key, value in details.items()}
    if reason:
        extra["reason"] = reason
    return record(
        request,
        action,
        actor=getattr(request, "user", None),
        entity_type=getattr(obj, "entity_type", obj._meta.model_name or ""),
        entity_id=str(obj.pk),
        company_id=_company(obj),
        outcome=outcome,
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
    entity_id: str = "",
    reason_code: str = "no_permission",
) -> AuditEvent:
    return record(
        request,
        AuditEvent.Action.CATALOG_DENIED,
        actor=getattr(request, "user", None),
        entity_type=entity_type,
        entity_id=entity_id,
        company_id=company_id,
        outcome=AuditEvent.Outcome.DENIED,
        operation=operation,
        reason_code=reason_code,
    )


def build_event(
    request: HttpRequest | None,
    action: str,
    obj: Model,
    *,
    actor: Any,
    changes: dict[str, Any] | None = None,
    **details: Any,
) -> AuditEvent:
    """Evento sin guardar, para ``bulk_create`` en la ejecución de importaciones."""
    return AuditEvent(
        action=action,
        outcome=AuditEvent.Outcome.SUCCESS,
        actor=actor,
        username=actor.get_username()[:254],
        ip_address=client_ip(request) if request else None,
        user_agent=(request.META.get("HTTP_USER_AGENT", "") if request else "")[:300],
        correlation_id=get_correlation_id(request) if request else "",
        details=redact({"code": getattr(obj, "code", ""), **details}),
        changes=redact(changes or {}),
        entity_type=getattr(obj, "entity_type", ""),
        entity_id=str(obj.pk),
        company_id=_company(obj),
    )
