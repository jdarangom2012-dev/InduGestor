"""Auditoría de la estructura organizacional: actor, entidad, organización, cambios y resultado."""

from datetime import date, datetime, time
from decimal import Decimal
from typing import Any
from uuid import UUID

from django.db.models import Model
from django.http import HttpRequest

from apps.audit.models import AuditEvent
from apps.audit.services import record

from .models import Area, Company, Plant, ProductionLine, Shift, Site

# Campos que no se copian en los cambios (los registra el propio evento).
_SKIP = {"created_at", "updated_at", "created_by", "updated_by", "deactivated_by"}


def organization_of(obj: Model) -> tuple[UUID | None, UUID | None]:
    """(empresa, planta) responsables del objeto."""
    if isinstance(obj, Company):
        return obj.id, None
    if isinstance(obj, Site):
        return obj.company_id, None
    if isinstance(obj, Plant):
        return obj.site.company_id, obj.id
    if isinstance(obj, Area | ProductionLine | Shift):
        return obj.plant.site.company_id, obj.plant_id
    return None, None


def _plain(value: Any) -> Any:
    if isinstance(value, UUID | Decimal):
        return str(value)
    if isinstance(value, datetime | date | time):
        return value.isoformat()
    if isinstance(value, list):
        return [_plain(item) for item in value]
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    return value


def snapshot(obj: Model) -> dict[str, Any]:
    data: dict[str, Any] = {}
    for field in obj._meta.concrete_fields:
        if field.name in _SKIP or field.primary_key:
            continue
        data[field.name] = _plain(getattr(obj, field.attname))
    if isinstance(obj, Shift) and obj.pk:
        data["breaks"] = [
            {"name": b.name, "start_time": _plain(b.start_time), "end_time": _plain(b.end_time)}
            for b in obj.breaks.all()
        ]
    return data


def diff(before: dict[str, Any], after: dict[str, Any]) -> dict[str, list[Any]]:
    return {
        key: [before.get(key), value] for key, value in after.items() if before.get(key) != value
    }


def audit(
    request: HttpRequest,
    action: str,
    obj: Model,
    *,
    result: str = "success",
    **details: Any,
) -> AuditEvent:
    company_id, plant_id = organization_of(obj)
    return record(
        request,
        action,
        actor=getattr(request, "user", None),
        entity_type=getattr(obj, "entity_type", obj._meta.model_name or ""),
        entity_id=str(obj.pk),
        company_id=company_id,
        plant_id=plant_id,
        outcome=AuditEvent.Outcome.SUCCESS if result == "success" else AuditEvent.Outcome.DENIED,
        code=getattr(obj, "code", ""),
        result=result,
        **{key: _plain(value) for key, value in details.items()},
    )


def audit_denied(request: HttpRequest, entity_type: str, operation: str, **details: Any) -> None:
    record(
        request,
        AuditEvent.Action.ORG_DENIED,
        actor=getattr(request, "user", None),
        entity_type=entity_type,
        entity_id=str(details.pop("entity_id", "") or ""),
        company_id=details.pop("company_id", None),
        plant_id=details.pop("plant_id", None),
        outcome=AuditEvent.Outcome.DENIED,
        operation=operation,
        result="denied",
        **{key: _plain(value) for key, value in details.items()},
    )
