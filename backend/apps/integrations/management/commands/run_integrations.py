"""Ronda de integraciones: genera y entrega la salida, lee los SQL Server que tocan y purga.

Programarlo cada minuto (cron, tarea programada o el supervisor del contenedor). Es seguro
correrlo en paralelo: cada mensaje se bloquea con ``SKIP LOCKED``.
"""

import time
from typing import Any

from django.core.management.base import BaseCommand

from apps.integrations import services, sqlsync
from apps.operations.heartbeat import beat


class Command(BaseCommand):
    help = "Genera y entrega mensajes de integración; purga lo vencido (90 días)."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--loop", type=int, default=0, help="Repetir cada N segundos.")
        parser.add_argument("--no-purge", action="store_true")

    def handle(self, *args: Any, **options: Any) -> None:
        while True:
            with beat("run_integrations") as summary:
                created = services.generate()
                counts = services.deliver_due()
                # Al final: un SQL Server lento o caído no atrasa las entregas de esta vuelta.
                sql = sqlsync.run_due()
                purged = {} if options["no_purge"] else services.purge()
                if not options["no_purge"]:
                    sqlsync.purge()
                summary.update(generated=created, **counts, **sql, purged=purged.get("messages", 0))
            self.stdout.write(
                f"generados={created} entregados={counts.get('delivered', 0)} "
                f"reintentando={counts.get('retrying', 0)} dead_letter={counts.get('dead_letter', 0)} "
                f"en_espera={counts.get('waiting', 0)} "
                f"lecturas_sql={sql['sql_runs']} errores_sql={sql['sql_errors']} purgados={purged.get('messages', 0)}"
            )
            if not options["loop"]:
                return
            time.sleep(options["loop"])
