"""Candados con nombre que duran hasta el final de la transacción (``sp_getapplock``)."""

from django.db import connection
from django.db.utils import OperationalError


def _acquire(name: str, timeout_ms: int) -> int:
    if not connection.in_atomic_block:
        raise RuntimeError("Un candado con nombre necesita una transacción abierta.")
    with connection.cursor() as cursor:
        cursor.execute(
            "DECLARE @result int;"
            " EXEC @result = sys.sp_getapplock @Resource = %s, @LockMode = N'Exclusive',"
            " @LockOwner = N'Transaction', @LockTimeout = %s;"
            " SELECT @result",
            [name, timeout_ms],
        )
        return int(cursor.fetchone()[0])


def lock(name: str) -> None:
    """Espera el candado ``name`` (hasta 255 caracteres; distingue mayúsculas)."""
    result = _acquire(name, -1)
    if result < 0:
        raise OperationalError(f"No se obtuvo el candado {name} (código {result}).")


def try_lock(name: str) -> bool:
    """Toma el candado ``name`` si está libre; nunca espera."""
    return _acquire(name, 0) >= 0
