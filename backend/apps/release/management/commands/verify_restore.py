"""Restaura un respaldo en el servidor alterno y verifica migraciones, conteos y huella."""

import uuid
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from apps.audit.models import AuditEvent
from apps.audit.services import record
from apps.operations.heartbeat import beat
from apps.release import backup
from apps.release.models import BackupRecord, BackupStatus, RestoreStatus


class Command(BaseCommand):
    help = "Verifica un respaldo restaurándolo en un servidor alterno (RESTORE_POSTGRES_*)."

    def add_arguments(self, parser: Any) -> None:
        group = parser.add_mutually_exclusive_group(required=True)
        group.add_argument("--latest", action="store_true", help="El último respaldo completado.")
        group.add_argument("--backup", help="Identificador del respaldo.")

    def handle(self, *args: Any, **options: Any) -> None:
        available = BackupRecord.objects.filter(
            status=BackupStatus.SUCCEEDED, pruned_at__isnull=True
        )
        if options["latest"]:
            item = available.order_by("-started_at").first()
        else:
            try:
                item = available.filter(pk=uuid.UUID(options["backup"])).first()
            except ValueError:
                item = None
        if item is None:
            raise CommandError("No hay un respaldo disponible para verificar.")
        with beat("verify_restore") as summary:
            test = backup.verify_restore(item)
            ok = test.status == RestoreStatus.PASSED
            record(
                None,
                AuditEvent.Action.RESTORE_VERIFIED if ok else AuditEvent.Action.RESTORE_FAILED,
                username="system",
                entity_type="restore_test",
                entity_id=str(test.id),
                outcome=AuditEvent.Outcome.SUCCESS if ok else AuditEvent.Outcome.FAILURE,
                backup=str(item.id),
                target=test.target_label,
                checks=test.checks,
            )
            summary.update(ok=ok, duration_ms=test.duration_ms)
            if not ok:
                raise CommandError(f"La restauración no se verificó: {test.error}")
        self.stdout.write(
            f"Restauración verificada en {test.target_label}: {test.checks.get('tables')} tablas,"
            f" {test.checks.get('rows')} filas, {test.duration_ms} ms."
        )
