"""Retención de la sincronización edge (decisión 10 del Sprint 14): borra los eventos recibidos
y los conflictos resueltos con más de 90 días. Los conflictos abiertos y sus eventos se quedan."""

from typing import Any

from django.core.management.base import BaseCommand, CommandParser

from apps.edge.services import RETENTION_DAYS, purge
from apps.operations.heartbeat import beat


class Command(BaseCommand):
    help = "Borra eventos edge y conflictos resueltos con más de 90 días."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--days", type=int, default=RETENTION_DAYS)

    def handle(self, *args: Any, **options: Any) -> None:
        days = max(1, options["days"])
        with beat("purge_edge_events") as summary:
            result = purge(days=days)
            summary.update(result)
        self.stdout.write(
            f"Eventos borrados: {result['events']}; conflictos resueltos borrados: "
            f"{result['conflicts']}."
        )
