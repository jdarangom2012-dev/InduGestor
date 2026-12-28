"""Genera el manifiesto de liberación (instalación o actualización, después de ``migrate``).

    docker compose ... exec -T caddy cat /srv/www/build-manifest.json \
      | docker compose ... run --rm -T backend python manage.py release_manifest --frontend -
"""

import json
import sys
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from apps.audit.models import AuditEvent
from apps.audit.services import record
from apps.release import manifest


class Command(BaseCommand):
    help = (
        "Registra el manifiesto de liberación (versiones, migraciones, interfaz y compatibilidad)."
    )

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument(
            "--frontend",
            default="",
            help="Ruta de build-manifest.json de la interfaz compilada, o «-» para leerlo de stdin.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        frontend = None
        source = options["frontend"]
        if source:
            try:
                raw = sys.stdin.read() if source == "-" else Path(source).read_text("utf-8")
                frontend = manifest.validate_frontend(json.loads(raw))
            except (OSError, ValueError) as error:
                raise CommandError(f"No se pudo leer la huella de la interfaz: {error}") from None
        item = manifest.create(frontend)
        pending = item.migrations.get("pending", [])
        record(
            None,
            AuditEvent.Action.RELEASE_MANIFEST_CREATED,
            username="system",
            entity_type="release_manifest",
            entity_id=str(item.id),
            version=item.version,
            build=item.build,
            pending_migrations=len(pending),
        )
        self.stdout.write(
            f"Manifiesto {item.version} ({item.sha256[:12]}): {item.migrations['count']} migraciones,"
            f" {len(pending)} pendientes, interfaz {'sí' if frontend else 'no'}."
        )
        if pending:
            self.stderr.write(
                "Hay migraciones pendientes: ejecuta «migrate» antes de abrir el MES."
            )
