"""Ronda de integraciones: genera mensajes de salida, entrega los que tocan y purga.

Programarlo cada minuto (cron, tarea programada o el supervisor del contenedor). Es seguro
correrlo en paralelo: cada mensaje se bloquea con ``SKIP LOCKED``.
"""

import time
from typing import Any

from django.core.management.base import BaseCommand

from apps.integrations import services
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
                purged = {} if options["no_purge"] else services.purge()
                summary.update(generated=created, **counts, purged=purged.get("messages", 0))
            self.stdout.write(
                f"generados={created} entregados={counts.get('delivered', 0)} "
                f"reintentando={counts.get('retrying', 0)} dead_letter={counts.get('dead_letter', 0)} "
                f"en_espera={counts.get('waiting', 0)} purgados={purged.get('messages', 0)}"
            )
            if not options["loop"]:
                return
            time.sleep(options["loop"])
