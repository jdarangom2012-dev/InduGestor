"""Validación de textos de recursos industriales y búsqueda de contenido sensible.

El Sprint 04 no guarda direcciones, credenciales ni contenido ejecutable. Los textos libres
(nombre, descripción, ficha técnica...) se revisan al recibirlos y el snapshot se revisa de
nuevo antes de publicarlo.
"""

import re
from collections.abc import Iterator, Mapping
from functools import lru_cache
from typing import Any

from django.core.exceptions import ValidationError

from apps.audit.redaction import is_sensitive_key
from apps.catalog.validators import clean_single_line, clean_text

from .models import PROFILE_REF_MAX, PROFILE_REF_REGEX

_MARKUP = re.compile(r"<\s*[/!?a-zA-Z]|javascript\s*:|\{\{|\$\{|<%", re.IGNORECASE)
_SENSITIVE: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "una dirección IP",
        re.compile(
            r"(?<![\d.])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![\d.])"
        ),
    ),
    ("una URL o punto de conexión", re.compile(r"[a-z][a-z0-9+.-]*://", re.IGNORECASE)),
    ("un NodeId de OPC UA", re.compile(r"\bns\s*=\s*\d+\s*;\s*[isgb]\s*=", re.IGNORECASE)),
    ("un certificado o una clave", re.compile(r"-----BEGIN [A-Z ]+-----")),
    (
        "una credencial",
        re.compile(
            r"\b(password|passwd|pwd|contraseña|secret|token|api[_-]?key)\s*[:=]\s*\S+"
            r"|\b(bearer|basic)\s+[A-Za-z0-9+/_.=-]{12,}",
            re.IGNORECASE,
        ),
    ),
)
# Sin ninguno de estos caracteres o palabras, ningún patrón anterior coincide: evita revisar a
# fondo cada identificador del snapshot.
_SUSPICIOUS = re.compile(r"[<{:=.]|bearer|basic|-----", re.IGNORECASE)
# Claves que nunca pueden aparecer en un snapshot (además de las de ``audit.redaction``).
FORBIDDEN_KEYS = frozenset(
    {
        "address",
        "host",
        "hostname",
        "ip",
        "port",
        "endpoint",
        "url",
        "username",
        "certificate",
        "register",
        "offset",
        "nodeid",
        "namespace",
        "browsepath",
        "tagpath",
        "connectionprofileref",
        "currentvalue",
        "publishedby",
    }
)
_PROFILE_RE = re.compile(PROFILE_REF_REGEX)


def sensitive_content(text: str) -> str | None:
    """Qué contenido prohibido tiene el texto, o ``None``."""
    return next((label for label, pattern in _SENSITIVE if pattern.search(text)), None)


def check_safe(text: str) -> str:
    if _MARKUP.search(text):
        raise ValidationError("No se permite HTML, scripts ni expresiones.", code="markup")
    found = sensitive_content(text)
    if found:
        raise ValidationError(
            f"El texto parece contener {found}. Aquí no se guardan direcciones ni credenciales.",
            code="sensitive_content",
        )
    return text


def clean_line(value: object, max_length: int) -> str:
    return check_safe(clean_single_line(value, max_length, label="El campo"))


def clean_paragraph(value: object, max_length: int, *, required: bool = False) -> str:
    return check_safe(clean_text(value, max_length, required=required, label="El campo"))


def clean_profile_ref(value: object) -> str:
    """Referencia opaca. El mensaje de error nunca repite el valor recibido."""
    text = str(value if value is not None else "").strip()
    if not text:
        return ""
    if (
        len(text) > PROFILE_REF_MAX
        or not _PROFILE_RE.fullmatch(text)
        or ".." in text
        or sensitive_content(text)
    ):
        raise ValidationError(
            "Usa solo letras, números, punto, guion, guion bajo y barra (máximo "
            f"{PROFILE_REF_MAX}), sin barra inicial ni puntos seguidos. No escribas "
            "direcciones, usuarios ni claves.",
            code="invalid_profile_ref",
        )
    return text


def redacted_profile(value: str) -> str:
    """Presentación fija: no revela longitud ni parte del valor."""
    return "••••••" if value else ""


_INTEGER = re.compile(r"-?[0-9]{1,18}")


def canonical_raw_value(value: object, data_type: str) -> str:
    """Texto canónico del valor de una señal de estado según su tipo de dato."""
    if data_type == "boolean":
        text = str(value).strip().lower()
        if text in ("true", "1"):
            return "true"
        if text in ("false", "0"):
            return "false"
        raise ValidationError("Usa true o false.", code="invalid")
    if data_type == "integer":
        text = str(value).strip()
        if isinstance(value, bool) or not _INTEGER.fullmatch(text):
            raise ValidationError("Escribe un número entero.", code="invalid")
        return str(int(text))
    return clean_line(value, 100)


@lru_cache(maxsize=512)
def _forbidden_key(key: str) -> bool:
    normalized = re.sub(r"[\s_\-.]+", "", key).casefold()
    return normalized in FORBIDDEN_KEYS or is_sensitive_key(key)


def inspect_snapshot(value: Any, path: str = "") -> Iterator[tuple[str, str]]:
    """Recorre el snapshot y entrega (ruta, motivo) de cada clave o texto prohibido."""
    if isinstance(value, Mapping):
        for key, item in value.items():
            where = f"{path}.{key}" if path else str(key)
            if _forbidden_key(str(key)):
                yield where, "clave no permitida"
                continue
            yield from inspect_snapshot(item, where)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from inspect_snapshot(item, f"{path}[{index}]")
    elif isinstance(value, str) and _SUSPICIOUS.search(value):
        found = sensitive_content(value)
        if found or _MARKUP.search(value):
            yield path, found or "contenido ejecutable"
