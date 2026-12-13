from typing import Any

from django.http import HttpRequest

from apps.common.correlation import get_correlation_id
from apps.common.network import client_ip as network_client_ip

from .models import AuditEvent


def client_ip(request: HttpRequest) -> str | None:
    # IP real del cliente; detrás de un proxy, solo si está en TRUSTED_PROXIES.
    return network_client_ip(request)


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
