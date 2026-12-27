"""Genera los reportes en cola y vence los de más de 7 días (programar cada minuto)."""

from typing import Any

from django.core.management.base import BaseCommand

from apps.operations.heartbeat import beat
from apps.reports.services import run_due


class Command(BaseCommand):
    help = "Genera los reportes en cola, falla los trabados y vence los archivos de 7 días."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--limit", type=int, default=10, help="Máximo de reportes por corrida.")

    def handle(self, *args: Any, **options: Any) -> None:
        with beat("run_report_jobs") as summary:
            result = run_due(limit=max(1, min(options["limit"], 100)))
            summary.update(result)
        self.stdout.write(", ".join(f"{k}={v}" for k, v in result.items()))
