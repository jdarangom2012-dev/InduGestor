"""Acceso de solo lectura al SQL Server de un cliente (ADR-0013).

Es lo único que habla con el servidor externo. Nunca recibe SQL: arma ``SELECT TOP (n)`` con el
nombre de una **vista** autorizada y de sus columnas, validados y entre corchetes. La conexión va
cifrada, declara intención de solo lectura y tiene límites de tiempo, filas y tamaño de celda.

Los errores del servidor se traducen a un texto propio: nunca se muestran ni se guardan el
mensaje original, la contraseña ni los datos de la consulta.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pymssql
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from apps.imports.storage import _key, key_id

from .models import SqlServerConnection

LOGIN_TIMEOUT = 8
QUERY_TIMEOUT = 30
TEST_TIMEOUT = 5
CELL_MAX = 4000
APP_NAME = "InduGestor MES"
# Corchetes, comillas, punto y coma y controles no hacen falta en ningún nombre de contrato.
IDENTIFIER = re.compile(r"^[^\[\]'\";.\x00-\x1f\x7f]{1,128}$")


class SqlError(Exception):
    """Falla con un mensaje apto para el usuario."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


# Contraseña ----------------------------------------------------------------------------------


def _associated(connection: SqlServerConnection) -> bytes:
    # Atada a la conexión, el servidor y el usuario: copiarla a otra fila u otro destino no sirve.
    return "\x1f".join(
        (
            "sqlserver",
            str(connection.pk),
            str(connection.company_id),
            connection.host.lower(),
            str(connection.port),
            connection.username,
        )
    ).encode("utf-8")


def set_password(connection: SqlServerConnection, password: str) -> None:
    key = _key()
    nonce = os.urandom(12)
    connection.password_nonce = nonce
    connection.password_key_id = key_id(key)
    connection.password_cipher = AESGCM(key).encrypt(
        nonce, password.encode("utf-8"), _associated(connection)
    )


def _password(connection: SqlServerConnection) -> str:
    key = _key()
    problem = SqlError(
        "password_unreadable",
        "La contraseña guardada no se puede descifrar en este servidor; escríbela otra vez.",
    )
    if key_id(key) != connection.password_key_id:
        raise problem
    try:
        return (
            AESGCM(key)
            .decrypt(
                bytes(connection.password_nonce),
                bytes(connection.password_cipher),
                _associated(connection),
            )
            .decode("utf-8")
        )
    except InvalidTag:
        raise problem from None


# Nombres -------------------------------------------------------------------------------------


def split_view(name: str) -> tuple[str, str]:
    """``esquema.vista`` (o solo ``vista``, en ``dbo``). Nunca otra base ni otro servidor."""
    parts = [part.strip() for part in name.replace("[", "").replace("]", "").split(".")]
    if len(parts) == 1:
        parts.insert(0, "dbo")
    if len(parts) != 2 or not all(IDENTIFIER.match(part) for part in parts):
        raise SqlError(
            "invalid_name", f"«{name[:80]}» no es un nombre de vista: usa esquema.vista."
        )
    return parts[0], parts[1]


def quote(name: str) -> str:
    if not IDENTIFIER.match(name):
        raise SqlError("invalid_name", f"«{name[:80]}» no es un nombre de columna válido.")
    return f"[{name}]"


def quote_view(name: str) -> str:
    schema, view = split_view(name)
    return f"{quote(schema)}.{quote(view)}"


# Errores -------------------------------------------------------------------------------------


def _number(exc: BaseException) -> int:
    value: Any = exc.args[0] if exc.args else 0
    if isinstance(value, tuple):
        value = value[0] if value else 0
    return value if isinstance(value, int) else 0


MESSAGES = {
    18456: ("login_failed", "SQL Server rechazó el usuario, la contraseña o la base de datos."),
    4060: ("database", "La base de datos no existe o el usuario no tiene acceso a ella."),
    229: ("permission", "El usuario no tiene permiso de lectura."),
    230: ("permission", "El usuario no tiene permiso de lectura en alguna columna."),
    207: ("column", "La vista no tiene alguna de las columnas configuradas."),
    208: ("view", "La vista no existe o el usuario no tiene permiso sobre ella."),
    20003: ("timeout", "SQL Server tardó demasiado en responder."),
    20047: ("timeout", "SQL Server tardó demasiado en responder o cerró la conexión."),
    20009: (
        "unreachable",
        (
            "No hay respuesta del servidor. Revisa el nombre, el puerto, el firewall y que SQL Server "
            "tenga TCP/IP habilitado."
        ),
    ),
}


def translate(exc: BaseException) -> SqlError:
    number = _number(exc)
    code, message = MESSAGES.get(
        number, ("sql_error", f"SQL Server devolvió un error (número {number}).")
    )
    return SqlError(code, message)


# Consultas -----------------------------------------------------------------------------------


class Reader:
    def __init__(self, raw: Any) -> None:
        self._raw = raw

    def _all(self, sql: str, params: tuple[Any, ...] | None = None) -> list[tuple[Any, ...]]:
        try:
            with self._raw.cursor() as cursor:
                cursor.execute(sql, params)
                return list(cursor.fetchall())
        except pymssql.Error as exc:
            raise translate(exc) from None

    def can_write(self) -> bool:
        """¿El usuario podría modificar la base? Solo se aceptan usuarios de lectura."""
        checks = " + ".join(
            f"ISNULL(HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', '{perm}'), 0)"
            for perm in ("INSERT", "UPDATE", "DELETE", "ALTER", "EXECUTE")
        )
        row = self._all(f"SELECT ISNULL(IS_SRVROLEMEMBER('sysadmin'), 0) + {checks}")[0]
        return bool(row[0])

    def can_write_view(self, view: str) -> bool:
        checks = " + ".join(
            f"ISNULL(HAS_PERMS_BY_NAME(%s, 'OBJECT', '{perm}'), 0)"
            for perm in ("INSERT", "UPDATE", "DELETE")
        )
        return bool(self._all(f"SELECT {checks}", (quote_view(view),) * 3)[0][0])

    def columns(self, view: str) -> list[str]:
        """Columnas de una vista visible para el usuario. Una tabla no se acepta."""
        name = quote_view(view)
        kind = self._all(
            "SELECT OBJECTPROPERTY(OBJECT_ID(%s), 'IsView'), OBJECT_ID(%s)", (name, name)
        )[0]
        if kind[1] is None:
            raise SqlError(
                "view", f"La vista «{view}» no existe o el usuario no tiene permiso sobre ella."
            )
        if not kind[0]:
            raise SqlError("not_a_view", f"«{view}» no es una vista. Solo se leen vistas.")
        rows = self._all(
            "SELECT name FROM sys.columns WHERE object_id = OBJECT_ID(%s) ORDER BY column_id",
            (name,),
        )
        return [str(row[0]) for row in rows]

    def rows(self, view: str, columns: list[str], limit: int) -> list[dict[str, Any]]:
        """Hasta ``limit`` filas. Si la vista tiene más, falla: nunca se procesa un pedazo."""
        available = {name.lower() for name in self.columns(view)}
        missing = [name for name in columns if name.lower() not in available]
        if missing:
            raise SqlError(
                "column", f"La vista «{view}» no tiene la columna «{'», «'.join(missing)}»."
            )
        names = list(dict.fromkeys(columns))
        selected = ", ".join(quote(name) for name in names)
        try:
            found = self._all(f"SELECT TOP ({int(limit) + 1}) {selected} FROM {quote_view(view)}")
        except SqlError as exc:
            raise SqlError(exc.code, f"Vista «{view}»: {exc.message}") from None
        if len(found) > limit:
            raise SqlError(
                "too_many_rows",
                f"La vista «{view}» devuelve más de {limit} filas. Fíltrala en SQL Server (por "
                "ejemplo, solo órdenes abiertas) o sube el máximo.",
            )
        return [dict(zip(names, row, strict=True)) for row in found]

    def rows_probe(self, view: str, columns: list[str]) -> None:
        """Lee una fila y la descarta: confirma que la vista responde de verdad."""
        self._all(f"SELECT TOP (1) {', '.join(map(quote, columns))} FROM {quote_view(view)}")


@contextmanager
def connect(connection: SqlServerConnection, timeout: int = QUERY_TIMEOUT) -> Iterator[Reader]:
    try:
        raw = pymssql.connect(
            server=connection.host,
            port=str(connection.port),
            user=connection.username,
            password=_password(connection),
            database=connection.database,
            appname=APP_NAME,
            login_timeout=min(LOGIN_TIMEOUT, timeout),
            timeout=timeout,
            encryption="require",
            read_only=True,
            autocommit=True,
        )
    except pymssql.Error as exc:
        raise translate(exc) from None
    try:
        reader = Reader(raw)
        with raw.cursor() as cursor:
            cursor.execute(f"SET TEXTSIZE {CELL_MAX}")
        yield reader
    except pymssql.Error as exc:
        raise translate(exc) from None
    finally:
        raw.close()
