"""Formato de error común con el MES: ``code``, ``message``, ``fields`` y ``correlation_id``."""

from __future__ import annotations

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .services import Invalid, NotFound
from .store import Conflict

MESSAGES = {
    400: ("validation_error", "Revisa los datos enviados."),
    401: ("not_authenticated", "Inicia sesión para continuar."),
    403: ("permission_denied", "No tienes permiso para realizar esta acción."),
    404: ("not_found", "El recurso solicitado no existe."),
    405: ("method_not_allowed", "Método no permitido."),
    409: ("conflict", "La operación entra en conflicto con el estado actual."),
    429: ("too_many_attempts", "Demasiados intentos. Espera unos minutos."),
    500: ("server_error", "El servicio tuvo un problema. Inténtalo más tarde."),
}


class ApiError(Exception):
    def __init__(
        self, status: int, code: str, message: str, fields: dict[str, list[str]] | None = None
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.fields = fields or {}


def body(request: Request, code: str, message: str, fields=None) -> dict:
    return {
        "code": code,
        "message": message,
        "fields": fields or {},
        "correlation_id": getattr(request.state, "correlation_id", None),
    }


def respond(request: Request, status: int, code: str, message: str, fields=None) -> JSONResponse:
    return JSONResponse(body(request, code, message, fields), status_code=status)


def install(app) -> None:
    @app.exception_handler(ApiError)
    async def _api(request: Request, exc: ApiError):
        return respond(request, exc.status, exc.code, exc.message, exc.fields)

    @app.exception_handler(Invalid)
    async def _invalid(request: Request, exc: Invalid):
        return respond(request, 400, "validation_error", MESSAGES[400][1], exc.fields)

    @app.exception_handler(Conflict)
    async def _conflict(request: Request, exc: Conflict):
        return respond(request, 409, exc.code, exc.message)

    @app.exception_handler(NotFound)
    async def _not_found(request: Request, exc: NotFound):
        return respond(request, 404, *MESSAGES[404])

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):
        fields: dict[str, list[str]] = {}
        for error in exc.errors():
            location = [str(part) for part in error.get("loc", []) if part not in ("body",)]
            fields.setdefault(".".join(location) or "non_field_errors", []).append(
                str(error.get("msg", "Valor no válido."))
            )
        return respond(request, 400, "validation_error", MESSAGES[400][1], fields)

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException):
        code, message = MESSAGES.get(exc.status_code, ("error", "Error."))
        return respond(request, exc.status_code, code, message)

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception):
        import logging

        logging.getLogger("indugestor.hmi").exception(
            "Error no controlado (correlation_id=%s)", getattr(request.state, "correlation_id", "")
        )
        return respond(request, 500, *MESSAGES[500])
