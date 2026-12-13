"""IP del cliente con soporte explícito de proxies inversos confiables.

Solo se lee ``X-Forwarded-For`` cuando la conexión llega desde una dirección incluida en
``TRUSTED_PROXIES``. En ese caso se recorre la cabecera de derecha a izquierda y se toma la
primera dirección que no sea un proxy confiable: los valores a la izquierda los escribe el
cliente y pueden ser falsos. Sin proxies configurados se usa siempre ``REMOTE_ADDR``.
"""

import ipaddress
from collections.abc import Iterable

from django.conf import settings
from django.http import HttpRequest

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address


def _parse_ip(value: str) -> IPAddress | None:
    try:
        return ipaddress.ip_address(value.strip())
    except ValueError:
        return None


def ip_in_networks(address: str | None, networks: Iterable[str]) -> bool:
    ip = _parse_ip(address) if address else None
    if ip is None:
        return False
    return any(ip in ipaddress.ip_network(net, strict=False) for net in networks)


def client_ip(request: HttpRequest) -> str | None:
    remote = request.META.get("REMOTE_ADDR") or None
    proxies = settings.TRUSTED_PROXIES
    if not remote or not proxies or not ip_in_networks(remote, proxies):
        return remote
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    hops = [hop.strip() for hop in forwarded.split(",") if hop.strip()]
    for hop in reversed(hops):
        if _parse_ip(hop) is None:
            # Cabecera mal formada: no se puede determinar el origen con seguridad.
            return None
        if not ip_in_networks(hop, proxies):
            return hop
    # Todas las direcciones son proxies confiables (o no hay cabecera): el origen es el proxy.
    return hops[0] if hops else remote
