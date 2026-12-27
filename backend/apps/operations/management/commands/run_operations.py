"""Notificaciones, correos, instantánea de salud y retenciones de operación (cada minuto)."""

from typing import Any

from django.core.management.base import BaseCommand

from apps.operations import health, notify
from apps.operations.heartbeat import beat


class Command(BaseCommand):
    help = "Genera notificaciones, envía correos suscritos y guarda la salud cada 5 minutos."

    def handle(self, *args: Any, **options: Any) -> None:
        with beat("run_operations") as summary:
            created = notify.scan()
            mail = notify.send_emails()
            snap = health.snapshot_if_due()
            purged = notify.purge() + health.purge_snapshots()
            summary.update(
                notifications=sum(created.values()),
                emails_sent=mail["sent"],
                emails_failed=mail["failed"],
                snapshot=snap is not None,
                purged=purged,
            )
        self.stdout.write(", ".join(f"{k}={v}" for k, v in summary.items()))
