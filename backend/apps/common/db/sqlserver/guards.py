"""Reglas de integridad en disparadores de SQL Server.

Un disparador que rechaza un cambio llama a ``dbo.ig_reject`` y termina::

    BEGIN EXEC dbo.ig_reject N'nombre_de_la_regla', N'Mensaje para la persona.'; RETURN; END

``ig_reject`` tiene dos comportamientos:

- Para cualquier programa, ``THROW``: SQL Server deshace la transacción completa.
- Para la aplicación dentro de una transacción, ``RAISERROR``: el cambio se deshace al volver al
  punto de guardado, y la transacción externa sigue viva, como con cualquier restricción. La
  conexión de Django se marca para deshacerse y no permite confirmar el cambio rechazado.

Los disparadores empiezan siempre con ``GUARD_HEAD``.
"""

import re

SESSION_KEY = "ig_app"
GUARD_HEAD = "SET NOCOUNT ON; SET XACT_ABORT OFF;"
_PREFIX = "[regla:"

# @@OPTIONS & 2: transacciones implícitas, que es como el controlador ODBC abre las de Django.
CREATE_REJECT = f"""
CREATE OR ALTER PROCEDURE dbo.ig_reject @rule sysname, @message nvarchar(1000)
AS
BEGIN
    SET NOCOUNT ON;
    DECLARE @text nvarchar(1200) = N'{_PREFIX}' + @rule + N'] ' + @message;
    IF SESSION_CONTEXT(N'{SESSION_KEY}') = 1 AND (@@OPTIONS & 2) = 2 AND XACT_STATE() = 1
        RAISERROR(N'%s', 16, 1, @text);
    ELSE
        THROW 51000, @text, 1;
END
"""
DROP_REJECT = "DROP PROCEDURE IF EXISTS dbo.ig_reject"

_RULE = re.compile(r"\[regla:(\w+)\] ?(.*)", re.DOTALL)
# Con ``SET LANGUAGE us_english`` el texto es estable aunque el servidor esté en español.
_CONSTRAINT = re.compile(r"(?:constraint|unique index) [\"'](\w+)[\"']", re.IGNORECASE)


def rejected_rule(message: str) -> tuple[str, str] | None:
    """Nombre y mensaje de la regla que rechazó el cambio, o ``None`` si fue otro error."""
    match = _RULE.search(message)
    return (match[1], match[2].strip()) if match else None


def violated_constraint(message: str) -> str:
    match = _CONSTRAINT.search(message)
    return match[1] if match else ""
