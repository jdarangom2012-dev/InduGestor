"""Programador de los comandos periódicos (Sprint 17, ADR-0012).

Corre en su propio contenedor de la instalación de producción y reemplaza al cron del sistema:

- cada minuto: ``run_integrations``, ``run_report_jobs`` y ``run_operations``;
- una vez al día, a la hora local ``SCHEDULER_DAILY_HOUR`` (2 por defecto):
  ``purge_edge_events``, ``purge_import_files``, ``clearsessions`` y, si hay ``BACKUP_DIR``,
  ``backup_database`` con su retención;
- una vez por semana (``RESTORE_VERIFY_WEEKDAY``, 0 = lunes) y solo si hay un servidor alterno
  configurado (``RESTORE_POSTGRES_HOST``): ``verify_restore`` del último respaldo.

Cada comando se ejecuta en el mismo proceso y un fallo no detiene a los demás: queda en el
registro y en su latido. Si la base de datos no responde, el programador espera al minuto
siguiente. Los diarios no se repiten tras un reinicio: se consulta el latido del día.
"""

from __future__ import annotations

import logging
import os
import signal
import time
from datetime import datetime, timedelta
from typing import Any

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import close_old_connections, connections
from django.utils import timezone

from apps.operations.heartbeat import beat
from apps.operations.models import JobHeartbeat

logger = logging.getLogger("indugestor.scheduler")

EVERY_MINUTE = ["run_integrations", "run_report_jobs", "run_operations"]
# Estos comandos no traen su propio latido: el programador lo registra.
DAILY_WRAPPED = ["purge_import_files", "clearsessions"]


def _daily_jobs() -> list[str]:
    jobs = ["purge_edge_events", *DAILY_WRAPPED]
    if os.environ.get("BACKUP_DIR"):
        jobs.append("backup_database")
    return jobs


class Command(BaseCommand):
    help = "Ejecuta los comandos periódicos del MES (producción)."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--once", action="store_true", help="Una sola vuelta y termina.")

    def handle(self, *args: Any, **options: Any) -> None:
        self.stopping = False
        signal.signal(signal.SIGTERM, self._stop)
        signal.signal(signal.SIGINT, self._stop)
        daily_hour = int(os.environ.get("SCHEDULER_DAILY_HOUR", "2"))
        restore_day = int(os.environ.get("RESTORE_VERIFY_WEEKDAY", "6"))
        logger.info("Programador iniciado (diarios a las %02d:00).", daily_hour)
        while not self.stopping:
            started = time.monotonic()
            self.tick(daily_hour, restore_day)
            if options["once"]:
                return
            # Duerme hasta el siguiente minuto, despertando cada segundo para atender SIGTERM.
            while not self.stopping and time.monotonic() - started < 60:
                time.sleep(1)
        logger.info("Programador detenido.")

    def _stop(self, *_: Any) -> None:
        self.stopping = True

    def tick(self, daily_hour: int, restore_day: int) -> None:
        close_old_connections()
        try:
            connections["default"].ensure_connection()
        except Exception:  # noqa: BLE001 - base caída: se reintenta en el minuto siguiente
            logger.warning("Base de datos no disponible; se reintenta en un minuto.")
            connections["default"].close()
            return
        for name in EVERY_MINUTE:
            self.run(name)
        now = timezone.localtime()
        if now.hour >= daily_hour:
            for name in _daily_jobs():
                if not self.ran_today(name, now):
                    self.run(name, wrap=name in DAILY_WRAPPED)
            if (
                now.weekday() == restore_day
                and os.environ.get("RESTORE_POSTGRES_HOST")
                and not self.ran_today("verify_restore", now)
            ):
                self.run("verify_restore", "--latest")

    @staticmethod
    def ran_today(name: str, now: datetime) -> bool:
        last = (
            JobHeartbeat.objects.filter(name=name).values_list("last_started_at", flat=True).first()
        )
        if last is None:
            return False
        start_of_day = now.replace(hour=0, minute=0, second=0, microsecond=0)
        return timezone.localtime(last) >= start_of_day and now - last < timedelta(days=1)

    def run(self, name: str, *args: str, wrap: bool = False) -> None:
        try:
            if wrap:
                with beat(name):
                    call_command(name, *args, verbosity=0)
            else:
                call_command(name, *args, verbosity=0)
        except Exception:
            logger.exception("Falló el comando programado %s.", name)
        finally:
            close_old_connections()
