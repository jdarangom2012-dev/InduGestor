from typing import Any

from django.http import HttpRequest

from apps.common.correlation import get_correlation_id

from .models import AuditEvent


def client_ip(request: HttpRequest) -> str | None:
    # Detrás de un proxy inverso confiable, configurar el proxy para enviar REMOTE_ADDR real.
    return request.META.get("REMOTE_ADDR") or None


def record(
    request: HttpRequest | None,
    action: str,
    *,
    actor: Any = None,
    username: str = "",
    **details: Any,
) -> AuditEvent:
    user = actor if actor is not None and getattr(actor, "is_authenticated", False) else None
    return AuditEvent.objects.create(
        action=action,
        actor=user,
        username=(username or (user.get_username() if user else ""))[:254],
        ip_address=client_ip(request) if request else None,
        user_agent=(request.META.get("HTTP_USER_AGENT", "") if request else "")[:300],
        details={**details, "correlation_id": get_correlation_id(request) if request else None},
    )
