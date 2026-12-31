"""Endpoints técnicos de la API v1: vida del proceso, disponibilidad y metadatos."""

import logging

from django.conf import settings
from django.db import DatabaseError, connections
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from .permissions import InternalNetworkInProduction
from .version import API_VERSION, SERVICE, app_version

logger = logging.getLogger("indugestor.health")


def database_is_ready() -> bool:
    """Abre (o reutiliza) la conexión y ejecuta ``SELECT 1``. Nunca propaga el error."""
    try:
        with connections["default"].cursor() as cursor:
            cursor.execute("SELECT 1")
            row = cursor.fetchone()
    except DatabaseError:
        logger.warning("Base de datos no disponible para readiness", exc_info=True)
        return False
    return row is not None and row[0] == 1


class _TechnicalView(APIView):
    # Sin sesión ni CSRF: son consultas de solo lectura para monitoreo y para el frontend.
    authentication_classes: list[type] = []


class HealthView(_TechnicalView):
    """El proceso Django responde. No consulta PostgreSQL ni otras dependencias."""

    permission_classes = [AllowAny]

    def get(self, request: Request) -> Response:
        return Response({"service": SERVICE, "status": "ok"})


class ReadyView(_TechnicalView):
    """El servicio puede atender: PostgreSQL acepta consultas."""

    permission_classes = [InternalNetworkInProduction]

    def get(self, request: Request) -> Response:
        database_ok = database_is_ready()
        body = {
            "service": SERVICE,
            "status": "ready" if database_ok else "unavailable",
            "checks": {"database": "ok" if database_ok else "error"},
        }
        code = status.HTTP_200_OK if database_ok else status.HTTP_503_SERVICE_UNAVAILABLE
        return Response(body, status=code, headers={"Cache-Control": "no-store"})


class MetaView(_TechnicalView):
    """Versión, entorno, zona horaria y compilación. Nunca devuelve secretos."""

    permission_classes = [InternalNetworkInProduction]

    def get(self, request: Request) -> Response:
        return Response(
            {
                "service": SERVICE,
                "version": app_version(),
                "api_version": API_VERSION,
                "environment": settings.APP_ENV,
                "time_zone": settings.TIME_ZONE,
                "build": settings.APP_BUILD_SHA,
            }
        )
