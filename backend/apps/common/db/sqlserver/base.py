from types import SimpleNamespace

from django.db.models.lookups import Regex
from mssql.base import CursorWrapper as MssqlCursorWrapper
from mssql.base import DatabaseWrapper as MssqlWrapper

from .creation import DatabaseCreation
from .features import DatabaseFeatures
from .guards import SESSION_KEY, rejected_rule, violated_constraint
from .operations import DatabaseOperations
from .patterns import regex_as_microsoft
from .schema import DatabaseSchemaEditor

Regex.as_microsoft = regex_as_microsoft


class CursorWrapper(MssqlCursorWrapper):
    """Da a los errores el nombre de la restricción o de la regla que rechazó el cambio."""

    def _explain(self, error):  # type: ignore[no-untyped-def]
        message = str(error)
        rule = rejected_rule(message)
        if rule is None:
            error.diag = SimpleNamespace(constraint_name=violated_constraint(message))
            return error
        name, text = rule
        rejected = self.connection.Database.IntegrityError(text, message)
        rejected.diag = SimpleNamespace(constraint_name=name)
        if self.connection.in_atomic_block:
            # La fila rechazada sigue en la transacción: solo se puede deshacer.
            self.connection.needs_rollback = True
        return rejected

    def execute(self, sql, params=None):  # type: ignore[no-untyped-def]
        try:
            return super().execute(sql, params)
        except self.connection.Database.Error as error:
            raise self._explain(error) from error

    def executemany(self, sql, params_list=()):  # type: ignore[no-untyped-def]
        try:
            return super().executemany(sql, params_list)
        except self.connection.Database.Error as error:
            raise self._explain(error) from error


class DatabaseWrapper(MssqlWrapper):
    data_types = {**MssqlWrapper.data_types, "UUIDField": "uniqueidentifier"}
    SchemaEditorClass = DatabaseSchemaEditor
    creation_class = DatabaseCreation
    features_class = DatabaseFeatures
    ops_class = DatabaseOperations

    def create_cursor(self, name=None):  # type: ignore[no-untyped-def]
        return CursorWrapper(self.connection.cursor(), self)

    def init_connection_state(self) -> None:
        super().init_connection_state()
        # Mensajes en inglés para leer el nombre de la restricción. SET LANGUAGE cambia el
        # formato de fecha y el primer día de la semana: se fijan otra vez.
        self.create_cursor().execute(
            "SET LANGUAGE us_english; SET DATEFORMAT ymd; SET DATEFIRST 7;"
            f" EXEC sys.sp_set_session_context N'{SESSION_KEY}', 1"
        )

    def _savepoint_rollback(self, sid: str) -> None:
        with self.cursor() as cursor:
            cursor.execute("SELECT @@TRANCOUNT")
            alive = cursor.fetchone()[0] > 0
            if alive:
                cursor.execute(self.ops.savepoint_rollback_sql(sid))
        if not alive:
            # SQL Server ya deshizo todo (interbloqueo, THROW): Django marca la transacción
            # externa y nada de lo que siga se confirma a medias.
            raise self.Database.OperationalError(
                "SQL Server deshizo la transacción completa.", "ROLLBACK"
            )
