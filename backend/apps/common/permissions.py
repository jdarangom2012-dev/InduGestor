import ipaddress

from django.conf import settings
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.views import APIView


def is_internal_address(address: str | None) -> bool:
    if not address:
        return False
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return any(ip in ipaddress.ip_network(net, strict=False) for net in settings.INTERNAL_NETWORKS)


class InternalNetworkInProduction(BasePermission):
    """Fuera de producción: abierto. En producción: solo direcciones de ``INTERNAL_NETWORKS``.

    Se usa ``REMOTE_ADDR``; detrás de un proxy inverso, ese proxy debe estar en la lista o
    entregar la IP real. No se confía en ``X-Forwarded-For`` sin una decisión explícita.
    """

    message = "Este recurso solo está disponible desde la red interna."

    def has_permission(self, request: Request, view: APIView) -> bool:
        if settings.APP_ENV != "production":
            return True
        return is_internal_address(request.META.get("REMOTE_ADDR"))
