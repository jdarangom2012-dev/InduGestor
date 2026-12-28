"""Latidos de los comandos periódicos (Sprint 16, decisión 8).

Cada comando programado envuelve su trabajo en ``beat(nombre)``: queda la hora de inicio y fin,
la duración, el estado y un resumen de conteos (sin datos sensibles). La salud del sistema marca
«atrasado» un comando que no termina en más de tres veces su intervalo esperado.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from typing import Any

from django.utils import timezone

from .models import JobHeartbeat

# Intervalo esperado de cada comando conocido (programador del sistema).
EXPECTED = {
    "run_integrations": timedelta(minutes=1),
    "run_report_jobs": timedelta(minutes=1),
    "run_operations": timedelta(minutes=1),
    "purge_edge_events": timedelta(days=1),
    # Sprint 17: programador de producción (run_scheduler).
    "purge_import_files": timedelta(days=1),
    "clearsessions": timedelta(days=1),
    "backup_database": timedelta(days=1),
    "verify_restore": timedelta(days=7),
}
LABELS = {
    "run_integrations": "Integraciones (salida, entregas y purga)",
    "run_report_jobs": "Reportes asíncronos",
    "run_operations": "Notificaciones y salud",
    "purge_edge_events": "Retención de eventos edge",
    "purge_import_files": "Retención de originales de importación",
    "clearsessions": "Limpieza de sesiones vencidas",
    "backup_database": "Respaldo de la base de datos",
    "verify_restore": "Restauración verificada en el servidor alterno",
}


@contextmanager
def beat(name: str) -> Iterator[dict[str, Any]]:
    started = timezone.now()
    clock = time.monotonic()
    JobHeartbeat.objects.update_or_create(name=name, defaults={"last_started_at": started})
    summary: dict[str, Any] = {}
    status = "ok"
    try:
        yield summary
    except Exception:
        status = "error"
        raise
    finally:
        JobHeartbeat.objects.filter(name=name).update(
            last_finished_at=timezone.now(),
            last_status=status,
            last_duration_ms=int((time.monotonic() - clock) * 1000),
            last_summary={k: v for k, v in summary.items() if isinstance(v, (int, str, bool))},
        )
