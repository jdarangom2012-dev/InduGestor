"""Elimina el contenido de los originales de importación cuya retención venció.

Conserva el registro, el nombre, el tamaño y el SHA-256; cada eliminación se audita como
``imports.file_purged``. También marca como vencidos los lotes cuya vista previa expiró.
Pensado para ejecutarse a diario (cron o tarea programada).
"""

from typing import Any

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.imports.models import BatchStatus, ImportBatch
from apps.imports.services import expire_if_due, purge_expired_files


class Command(BaseCommand):
    help = "Elimina originales de importación vencidos y vence vistas previas expiradas."

    def handle(self, *args: Any, **options: Any) -> None:
        expired = 0
        due = ImportBatch.objects.filter(
            status__in=(BatchStatus.PREVIEW, BatchStatus.WITH_ERRORS),
            expires_at__lte=timezone.now(),
        )
        for batch in due[:1000]:
            if expire_if_due(None, batch).status == BatchStatus.EXPIRED:
                expired += 1
        purged = purge_expired_files()
        self.stdout.write(f"Lotes vencidos: {expired}. Originales eliminados: {purged}.")
