"""Base de pruebas con las mismas opciones que la base real."""

from mssql.creation import DatabaseCreation as MssqlCreation

COLLATION = "Latin1_General_100_CI_AS_SC"


def configure_sql(quoted_name: str) -> str:
    """Lecturas que no bloquean a quien escribe, como en PostgreSQL."""
    return f"ALTER DATABASE {quoted_name} SET READ_COMMITTED_SNAPSHOT ON WITH ROLLBACK IMMEDIATE"


class DatabaseCreation(MssqlCreation):
    def sql_table_creation_suffix(self) -> str:
        return f"COLLATE {COLLATION}"

    def _create_test_schemas(self, test_database_name: str, verbosity: int) -> None:
        with self._nodb_cursor() as cursor:
            cursor.execute(configure_sql(self.connection.ops.quote_name(test_database_name)))

    def _nodb_cursor(self):  # type: ignore[no-untyped-def]
        return self.connection._nodb_cursor()
