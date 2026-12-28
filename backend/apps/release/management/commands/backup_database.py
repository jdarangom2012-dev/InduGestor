"""Respaldo de la base (pg_dump custom + SHA-256 + conteos) y retención 7 diarios / 4 semanales."""

from typing import Any

from django.core.management.base import BaseCommand, CommandError

from apps.audit.models import AuditEvent
from apps.audit.services import record
from apps.operations.heartbeat import beat
from apps.release import backup
from apps.release.models import BackupKind, BackupStatus


class Command(BaseCommand):
    help = "Respalda la base de datos en BACKUP_DIR y aplica la retención."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--kind", choices=BackupKind.values, default=None)
        parser.add_argument("--no-prune", action="store_true")

    def handle(self, *args: Any, **options: Any) -> None:
        with beat("backup_database") as summary:
            item = backup.create_backup(options["kind"])
            pruned = [] if options["no_prune"] else backup.prune()
            ok = item.status == BackupStatus.SUCCEEDED
            record(
                None,
                AuditEvent.Action.BACKUP_CREATED if ok else AuditEvent.Action.BACKUP_FAILED,
                username="system",
                entity_type="backup",
                entity_id=str(item.id),
                outcome=AuditEvent.Outcome.SUCCESS if ok else AuditEvent.Outcome.FAILURE,
                kind=item.kind,
                file_name=item.file_name,
                size_bytes=item.size_bytes,
                pruned=len(pruned),
            )
            summary.update(ok=ok, size_bytes=item.size_bytes, pruned=len(pruned))
            if not ok:
                raise CommandError(f"El respaldo falló: {item.error}")
        self.stdout.write(
            f"Respaldo {item.file_name} ({item.size_bytes} bytes, {item.sha256[:12]});"
            f" {len(pruned)} retirado(s)."
        )
