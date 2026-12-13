"""Identificador de correlación por solicitud (cabecera ``X-Request-ID``).

Se acepta el valor que envía un proxy o cliente solo si es corto y seguro; si no, se genera
uno nuevo. Se devuelve siempre en la respuesta y se incluye en los errores de la API.
"""

import re
import uuid
from collections.abc import Callable

from django.http import HttpRequest, HttpResponse

HEADER = "X-Request-ID"
_META_KEY = "HTTP_X_REQUEST_ID"
_VALID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")


def new_correlation_id() -> str:
    return uuid.uuid4().hex


def get_correlation_id(request: HttpRequest | None) -> str:
    """Devuelve el id de la solicitud; si el middleware no corrió, genera uno."""
    if request is None:
        return new_correlation_id()
    value = getattr(request, "correlation_id", None)
    if not value:
        value = new_correlation_id()
        request.correlation_id = value  # type: ignore[attr-defined]
    return value


class CorrelationIdMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        incoming = request.META.get(_META_KEY, "")
        request.correlation_id = (  # type: ignore[attr-defined]
            incoming if _VALID.match(incoming) else new_correlation_id()
        )
        response = self.get_response(request)
        response[HEADER] = request.correlation_id  # type: ignore[attr-defined]
        return response
