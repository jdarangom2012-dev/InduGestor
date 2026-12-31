"""Crea la base de InduGestor en SQL Server y el usuario con el que entra la aplicación.

Se usa una vez, antes de ``migrate``. Entra con un administrador del servidor (``DB_ADMIN_USER`` y
``DB_ADMIN_PASSWORD``), que después no se necesita. Se puede repetir: no borra nada ni cambia la
contraseña de un usuario que ya existe.
"""

import os
import re

import mssql_python
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.common.db.sqlserver.creation import COLLATION, configure_sql

NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,99}")


class Command(BaseCommand):
    help = "Crea la base de InduGestor y su usuario en SQL Server (no borra nada)."
    requires_system_checks = []

    def handle(self, *args: object, **options: object) -> None:
        config = settings.DATABASES["default"]
        name, user, password = config["NAME"], config["USER"], config["PASSWORD"]
        admin = os.environ.get("DB_ADMIN_USER", "")
        admin_password = os.environ.get("DB_ADMIN_PASSWORD", "")
        if not admin or not admin_password:
            raise CommandError("Define DB_ADMIN_USER y DB_ADMIN_PASSWORD para crear la base.")
        for value in (name, user):
            if not NAME.fullmatch(value):
                raise CommandError(f"Nombre no válido (letras, números y guion bajo): {value}")

        connection = mssql_python.connect(
            self._string(config, admin, admin_password), autocommit=True, timeout=30
        )
        try:
            self._database(connection.cursor(), name)
            if user.lower() != admin.lower():
                self._user(connection.cursor(), name, user, password)
        finally:
            connection.close()

    @staticmethod
    def _string(config: dict, user: str, password: str) -> str:  # type: ignore[type-arg]
        escape = "{" + password.replace("}", "}}") + "}"
        return (
            f"SERVER={config['HOST']},{config['PORT']};DATABASE=master;UID={user};PWD={escape};"
            f"{config['OPTIONS']['extra_params']}"
        )

    def _database(self, cursor, name: str) -> None:  # type: ignore[no-untyped-def]
        cursor.execute(
            "SELECT collation_name, is_read_committed_snapshot_on FROM sys.databases"
            " WHERE name = ?",
            (name,),
        )
        row = cursor.fetchone()
        if row is None:
            cursor.execute(f"CREATE DATABASE [{name}] COLLATE {COLLATION}")
            cursor.execute(configure_sql(f"[{name}]"))
            self.stdout.write(self.style.SUCCESS(f"Base {name} creada."))
            return
        if row[0] != COLLATION:
            raise CommandError(
                f"La base {name} ya existe con la intercalación {row[0]}; debe ser {COLLATION}. "
                "No se cambió nada: usa otro nombre de base."
            )
        if not row[1]:
            cursor.execute(configure_sql(f"[{name}]"))
        self.stdout.write(f"La base {name} ya existía.")

    def _user(self, cursor, name: str, user: str, password: str) -> None:  # type: ignore[no-untyped-def]
        cursor.execute("SELECT 1 FROM sys.server_principals WHERE name = ?", (user,))
        if cursor.fetchone() is None:
            quoted = password.replace("'", "''")
            cursor.execute(
                f"CREATE LOGIN [{user}] WITH PASSWORD = N'{quoted}', DEFAULT_DATABASE = [{name}]"
            )
            self.stdout.write(self.style.SUCCESS(f"Usuario {user} creado."))
        # Dueño de su base y de ninguna otra.
        cursor.execute(
            f"USE [{name}];"
            f" IF DATABASE_PRINCIPAL_ID(N'{user}') IS NULL CREATE USER [{user}] FOR LOGIN [{user}];"
            f" ALTER ROLE db_owner ADD MEMBER [{user}];"
        )
