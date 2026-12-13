"""Crea el usuario de demostración del entorno local (nunca en producción).

La contraseña no se guarda en Git: se toma de ``DEMO_USER_PASSWORD`` o se genera y se
muestra una sola vez en la consola.
"""

import os
import secrets
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser

from apps.accounts.models import User

USERNAME = "demo"
EMAIL = "demo@indugestor.test"


class Command(BaseCommand):
    help = "Crea (o restablece con --reset) el usuario de demostración 'demo'."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--reset", action="store_true", help="Asigna una contraseña nueva si ya existe."
        )

    def handle(self, *args: Any, **options: Any) -> None:
        if settings.APP_ENV == "production":
            raise CommandError("El usuario de demostración no se crea en producción.")

        user = User.objects.filter(username=USERNAME).first()
        if user and not options["reset"]:
            self.stdout.write("El usuario 'demo' ya existe. Usa --reset para cambiar su clave.")
            return

        password = os.environ.get("DEMO_USER_PASSWORD") or secrets.token_urlsafe(12)
        if user is None:
            user = User(username=USERNAME, email=EMAIL, full_name="Usuario Demostración")
        user.is_staff = False
        user.is_superuser = False
        user.must_change_password = False
        user.set_password(password)
        user.save()

        self.stdout.write(self.style.SUCCESS("Usuario de demostración listo."))
        self.stdout.write(f"  usuario: {USERNAME}")
        if not os.environ.get("DEMO_USER_PASSWORD"):
            self.stdout.write(f"  contraseña (solo se muestra ahora): {password}")
