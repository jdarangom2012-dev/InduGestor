"""Formato único de error de la API: ``code``, ``message``, ``fields`` y ``correlation_id``.

Nunca se devuelven trazas ni detalles internos; el ``correlation_id`` permite ubicar el
error en los registros del servidor.
"""

import logging
from typing import Any

from django.http import HttpRequest, HttpResponse, JsonResponse
from django.views import csrf, defaults
from rest_framework import exceptions
from rest_framework.response import Response
from rest_framework.views import exception_handler

from .correlation import get_correlation_id

logger = logging.getLogger("indugestor.api")

MESSAGES = {
    "not_found": "El recurso solicitado no existe.",
    "server_error": "El servidor tuvo un problema. Inténtalo más tarde.",
    "validation_error": "Revisa los datos enviados.",
    "permission_denied": "No tienes permiso para realizar esta acción.",
    "csrf_failed": "La sesión de seguridad venció. Recarga la página e inténtalo de nuevo.",
}


def error_body(
    request: HttpRequest | None,
    code: str,
    message: str,
    fields: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    return {
        "code": code,
        "message": message,
        "fields": fields or {},
        "correlation_id": get_correlation_id(request),
    }


def error_response(
    request: Any,
    status: int,
    code: str,
    message: str,
    fields: dict[str, list[str]] | None = None,
) -> Response:
    """Respuesta de error explícita de una vista, con el formato común de la API."""
    django_request = getattr(request, "_request", request)
    return Response(error_body(django_request, code, message, fields), status=status)


def _as_messages(value: Any) -> list[str]:
    """Mensajes en una lista plana, también los de listas u objetos anidados."""
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        return [message for item in value for message in _as_messages(item)]
    return [str(value)]


def api_exception_handler(exc: Exception, context: dict[str, Any]) -> Response | None:
    response = exception_handler(exc, context)
    if response is None:
        # Error no controlado: Django lo registra y responde con handler500.
        return None
    request = context.get("request")
    django_request = getattr(request, "_request", None)

    if isinstance(exc, exceptions.ValidationError):
        data = exc.detail if isinstance(exc.detail, dict) else {"non_field_errors": exc.detail}
        fields = {name: _as_messages(value) for name, value in data.items()}
        body = error_body(django_request, "validation_error", MESSAGES["validation_error"], fields)
    elif isinstance(exc, exceptions.APIException):
        detail = exc.detail
        message = str(detail) if not isinstance(detail, dict | list) else exc.default_detail
        code = exc.get_codes() if not isinstance(exc.detail, dict | list) else exc.default_code
        body = error_body(django_request, str(code), str(message), getattr(exc, "fields", None))
    else:
        # Http404 y PermissionDenied de Django ya convertidos por DRF.
        status = response.status_code
        code = "not_found" if status == 404 else "permission_denied"
        body = error_body(django_request, code, MESSAGES[code])

    response.data = body
    return response


def _is_api(request: HttpRequest) -> bool:
    return request.path.startswith("/api/")


def handler404(request: HttpRequest, exception: Exception) -> HttpResponse:
    if _is_api(request):
        return JsonResponse(
            error_body(request, "not_found", MESSAGES["not_found"]),
            status=404,
            json_dumps_params={"ensure_ascii": False},
        )
    return defaults.page_not_found(request, exception)


def handler500(request: HttpRequest) -> HttpResponse:
    if _is_api(request):
        correlation_id = get_correlation_id(request)
        logger.error("Error no controlado en la API (correlation_id=%s)", correlation_id)
        return JsonResponse(
            error_body(request, "server_error", MESSAGES["server_error"]),
            status=500,
            json_dumps_params={"ensure_ascii": False},
        )
    return defaults.server_error(request)


def csrf_failure(request: HttpRequest, reason: str = "") -> HttpResponse:
    """Rechazo CSRF del middleware o de ``csrf_protect``: JSON estándar en /api/."""
    if _is_api(request):
        return JsonResponse(
            error_body(request, "csrf_failed", MESSAGES["csrf_failed"]),
            status=403,
            json_dumps_params={"ensure_ascii": False},
        )
    return csrf.csrf_failure(request, reason)


class Conflict(exceptions.APIException):
    """La operación no es posible por el estado actual del recurso (HTTP 409)."""

    status_code = 409
    default_detail = "La operación no es posible en el estado actual del recurso."
    default_code = "conflict"

    def __init__(
        self,
        detail: Any = None,
        code: str | None = None,
        fields: dict[str, list[str]] | None = None,
    ) -> None:
        super().__init__(detail, code)
        self.fields = fields
