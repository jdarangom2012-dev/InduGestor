"""Redacción central de datos sensibles antes de guardarlos en la auditoría o en registros.

Se reemplaza por ``REDACTED`` el valor de toda clave cuyo nombre, sin distinguir mayúsculas y
sin separadores (``-``, ``_``, espacios, puntos), contenga alguno de ``SENSITIVE_PARTS``. Se
recorre en profundidad: diccionarios, listas, tuplas y conjuntos anidados. Además, cualquier
texto con forma de credencial HTTP (``Bearer ...``, ``Basic ...``) o de cookie de sesión se
redacta aunque su clave no sea sensible.
"""

import re
from collections.abc import Mapping
from typing import Any

REDACTED = "[REDACTADO]"
SENSITIVE_PARTS = (
    "password",
    "passwd",
    "contrasena",
    "contraseña",
    "clave",
    "secret",
    "token",
    "cookie",
    "authorization",
    "sessionid",
    "sessionkey",
    "csrf",
    "apikey",
    "privatekey",
    # Sprint 04: referencia opaca al perfil de conexión de HMI Lite.
    "connectionprofileref",
)
_SEPARATORS = re.compile(r"[\s_\-.]+")
_CREDENTIAL_VALUE = re.compile(
    r"^\s*(bearer|basic|token)\s+\S+|(sessionid|csrftoken)=\S+", re.IGNORECASE
)
_MAX_DEPTH = 20


def is_sensitive_key(key: Any) -> bool:
    normalized = _SEPARATORS.sub("", str(key)).casefold()
    return any(part in normalized for part in SENSITIVE_PARTS)


def redact(value: Any, _depth: int = 0) -> Any:
    """Copia de ``value`` sin secretos. Nunca modifica el original."""
    if _depth > _MAX_DEPTH:
        return REDACTED
    if isinstance(value, Mapping):
        return {
            str(key): REDACTED if is_sensitive_key(key) else redact(item, _depth + 1)
            for key, item in value.items()
        }
    if isinstance(value, list | tuple | set | frozenset):
        return [redact(item, _depth + 1) for item in value]
    if isinstance(value, str) and _CREDENTIAL_VALUE.search(value):
        return REDACTED
    return value
