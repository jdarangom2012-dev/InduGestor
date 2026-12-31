import uuid

from mssql.operations import DatabaseOperations as MssqlOperations


class DatabaseOperations(MssqlOperations):
    def convert_uuidfield_value(self, value, expression, connection):  # type: ignore[no-untyped-def]
        if value is None or isinstance(value, uuid.UUID):
            return value
        return uuid.UUID(value)

    def sql_flush(self, style, tables, *, reset_sequences=False, allow_cascade=False):  # type: ignore[no-untyped-def]
        """Vacía las tablas (``flush`` y pruebas) en una sola orden, sin disparar las reglas."""
        if not tables:
            return []
        names = [self.quote_name(table) for table in sorted(set(tables))]
        sql = [
            f"DISABLE TRIGGER ALL ON {n}; ALTER TABLE {n} NOCHECK CONSTRAINT ALL;" for n in names
        ]
        sql += [f"DELETE FROM {n};" for n in names]
        if reset_sequences:
            sql += [
                f"IF EXISTS (SELECT 1 FROM sys.identity_columns WHERE object_id = OBJECT_ID(N'{n}')"
                f" AND last_value IS NOT NULL) DBCC CHECKIDENT (N'{n}', RESEED, 0)"
                " WITH NO_INFOMSGS;"
                for n in names
            ]
        sql += [
            f"ALTER TABLE {n} WITH CHECK CHECK CONSTRAINT ALL; ENABLE TRIGGER ALL ON {n};"
            for n in names
        ]
        return ["SET NOCOUNT ON; " + " ".join(sql)]
