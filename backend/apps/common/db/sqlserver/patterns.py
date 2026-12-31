"""Traducción de las expresiones regulares de los modelos a condiciones de T-SQL.

SQL Server no tiene expresiones regulares hasta la versión 2025. Los modelos usan pocas formas y
todas se pueden escribir con ``LIKE``. Una expresión desconocida falla al migrar, nunca en
silencio: hay que agregar aquí su traducción.
"""

import re

from django.db import NotSupportedError

# Rangos por código: ``[a-z]`` no incluye mayúsculas ni tildes.
_BINARY = "Latin1_General_100_BIN2"
# Letras de cualquier alfabeto latino (``[:alnum:]`` acepta á, ñ, ³).
_LETTERS = "Latin1_General_100_CI_AI"
# Largo real: ``LEN`` no cuenta los espacios finales.
_LENGTH = "(DATALENGTH({c}) / 2)"
_BLANKS = "[' + NCHAR(9) + NCHAR(10) + NCHAR(11) + NCHAR(12) + NCHAR(13) + N' ]"

_CLASS = r"\[(?:\[:alnum:\]|[^\]\[])+\]"
_SIMPLE = re.compile(rf"\^({_CLASS})?({_CLASS})(?:\{{(\d+)(?:,(\d+))?\}}|(\*|\+))\$")
_TRIMMED = re.compile(r"\^(?:\[\^\\s\]|\\S)\(\.\{0,(\d+)\}(?:\[\^\\s\]|\\S)\)\?\$")

_WITHOUT_BLANKS = (
    "LTRIM(REPLACE(REPLACE(REPLACE({c}, NCHAR(9), N' '), NCHAR(10), N' '), NCHAR(13), N' '))"
)
_SPECIAL = {
    r"^.{10,}$": f"{_LENGTH} >= 10",
    r"^\s*\S.{8,}\S\s*$": f"LEN({_WITHOUT_BLANKS}) >= 10",
    r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$": (
        f"{{c}} COLLATE {_BINARY} LIKE N'[a-z]%.[a-z]%'"
        f" AND {{c}} COLLATE {_BINARY} NOT LIKE N'%[^a-z0-9_.]%'"
        f" AND {{c}} COLLATE {_BINARY} NOT LIKE N'%.[^a-z]%'"
        f" AND {{c}} COLLATE {_BINARY} NOT LIKE N'%.'"
    ),
    r"^env:[A-Z][A-Z0-9_]{2,63}$": (
        f"{{c}} COLLATE {_BINARY} LIKE N'env:[A-Z]%'"
        f" AND SUBSTRING({{c}}, 5, 4000) COLLATE {_BINARY} NOT LIKE N'%[^A-Z0-9_]%'"
        f" AND {_LENGTH} BETWEEN 7 AND 68"
    ),
    r"^[A-Za-z0-9]([A-Za-z0-9._-]{0,251}[A-Za-z0-9])?$": (
        f"{{c}} COLLATE {_BINARY} LIKE N'[A-Za-z0-9]%'"
        f" AND {{c}} COLLATE {_BINARY} LIKE N'%[A-Za-z0-9]'"
        f" AND {{c}} COLLATE {_BINARY} NOT LIKE N'%[^-A-Za-z0-9._]%'"
        f" AND {_LENGTH} <= 253"
    ),
    r"^http://(127\.0\.0\.1|localhost)(:[0-9]+)?/": " OR ".join(
        f"{{c}} COLLATE {_BINARY} LIKE N'http://{host}/%'"
        f" OR ({{c}} COLLATE {_BINARY} LIKE N'http://{host}:[0-9]%/%' AND SUBSTRING({{c}},"
        f" {start}, CHARINDEX(N'/', {{c}} + N'/', {start}) - {start}) NOT LIKE N'%[^0-9]%')"
        for host, start in (("127.0.0.1", 18), ("localhost", 18))
    ),
}


def _like_class(char_class: str) -> tuple[str, str]:
    """Contenido de una clase para ``LIKE`` y su intercalación. El guion va al principio."""
    body = char_class[1:-1].replace("\\", "")
    collation = _BINARY
    if "[:alnum:]" in body:
        body, collation = body.replace("[:alnum:]", "0-9a-z"), _LETTERS
    if body.endswith("-"):
        body = "-" + body[:-1]
    return body, collation


def predicate(pattern: str) -> str:
    """Condición de T-SQL equivalente a ``pattern``, con ``{c}`` en lugar de la columna."""
    if pattern in _SPECIAL:
        return f"({_SPECIAL[pattern]})"
    if match := _TRIMMED.fullmatch(pattern):
        longest = int(match[1]) + 2
        return (
            f"({_LENGTH} BETWEEN 1 AND {longest}"
            f" AND {{c}} NOT LIKE N'{_BLANKS}%' AND {{c}} NOT LIKE N'%{_BLANKS}')"
        )
    match = _SIMPLE.fullmatch(pattern)
    if match is None:
        raise NotSupportedError(
            f"La expresión {pattern!r} no tiene traducción a SQL Server: agrégala en "
            "apps/common/db/sqlserver/patterns.py."
        )
    first, rest, low, high, repeat = match.groups()
    body, collation = _like_class(rest)
    lead = 1 if first else 0
    minimum = lead + (int(low) if low else {"*": 0, "+": 1}[repeat])
    maximum = lead + int(high or low) if low else None
    parts = [f"{{c}} COLLATE {collation} NOT LIKE N'%[^{body}]%'"]
    if first:
        head, head_collation = _like_class(first)
        parts.append(f"{{c}} COLLATE {head_collation} LIKE N'[{head}]%'")
    parts.append(
        f"{_LENGTH} BETWEEN {minimum} AND {maximum}"
        if maximum is not None
        else f"{_LENGTH} >= {minimum}"
    )
    return "(" + " AND ".join(parts) + ")"


def regex_as_microsoft(self, compiler, connection):  # type: ignore[no-untyped-def]
    """``as_microsoft`` de la búsqueda ``__regex``."""
    lhs, lhs_params = self.process_lhs(compiler, connection)
    template = predicate(str(self.rhs)).replace("%", "%%")
    return template.replace("{c}", lhs), tuple(lhs_params) * template.count("{c}")
