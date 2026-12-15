from typing import Any

from django.http import HttpRequest

from apps.common.correlation import get_correlation_id
from apps.common.network import client_ip as network_client_ip

from .models import AuditEvent
from .redaction import redact

USER_AGENT_MAX = 300


def client_ip(request: HttpRequest) -> str | None:
    # IP real del cliente; detrás de un proxy, solo si está en TRUSTED_PROXIES.
    return network_client_ip(request)


def diff(before: dict[str, Any], after: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Campos que cambiaron: ``{"campo": {"before": x, "after": y}}``."""
    keys = sorted(set(before) | set(after))
    return {
        key: {"before": before.get(key), "after": after.get(key)}
        for key in keys
        if before.get(key) != after.get(key)
    }


def record(
    request: HttpRequest | None,
    action: str,
    *,
    actor: Any = None,
    username: str = "",
    entity_type: str = "",
    entity_id: str = "",
    company_id: Any = None,
    plant_id: Any = None,
    outcome: str = AuditEvent.Outcome.SUCCESS,
    changes: dict[str, Any] | None = None,
    **details: Any,
) -> AuditEvent:
    """Agrega un evento. Detalles y cambios pasan siempre por la redacción central."""
    user = actor if actor is not None and getattr(actor, "is_authenticated", False) else None
    return AuditEvent.objects.create(
        action=action,
        outcome=outcome,
        actor=user,
        username=(username or (user.get_username() if user else ""))[:254],
        ip_address=client_ip(request) if request else None,
        user_agent=(request.META.get("HTTP_USER_AGENT", "") if request else "")[:USER_AGENT_MAX],
        correlation_id=get_correlation_id(request) if request else "",
        details=redact(details),
        changes=redact(changes or {}),
        entity_type=entity_type,
        entity_id=str(entity_id or ""),
        company_id=company_id,
        plant_id=plant_id,
    )
