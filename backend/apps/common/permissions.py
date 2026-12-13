from django.conf import settings
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.views import APIView

from .network import client_ip, ip_in_networks


def is_internal_address(address: str | None) -> bool:
    return ip_in_networks(address, settings.INTERNAL_NETWORKS)


class InternalNetworkInProduction(BasePermission):
    """Fuera de producción: abierto. En producción: solo clientes de ``INTERNAL_NETWORKS``.

    La IP del cliente es ``REMOTE_ADDR`` o, si la conexión viene de un proxy listado en
    ``TRUSTED_PROXIES``, la dirección original de ``X-Forwarded-For`` (ver ``network.py``).
    Defensa principal recomendada: que el proxy inverso no publique estas rutas.
    """

    message = "Este recurso solo está disponible desde la red interna."

    def has_permission(self, request: Request, view: APIView) -> bool:
        if settings.APP_ENV != "production":
            return True
        return is_internal_address(client_ip(request._request))
