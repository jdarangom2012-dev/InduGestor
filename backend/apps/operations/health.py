"""Salud del sistema (Sprint 16, decisión 8).

Resume sin secretos ni rutas internas: base de datos (latencia y tamaño), migraciones
pendientes, almacenamiento cifrado por uso, colas (integraciones, reportes, importaciones y
correos), nodos edge, latidos de los comandos periódicos y versión. Las colas y nodos se filtran
por las plantas donde el usuario tiene ``operations.view``; lo global (base, migraciones,
almacenamiento total, versión) no expone datos de ninguna empresa.
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta
from typing import Any

from django.conf import settings
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.models import Count, Q, Sum
from django.utils import timezone

from apps.common.version import app_version
from apps.dashboards import access as perms
from apps.dashboards.access import ReportingAccess
from apps.dashboards.sources import edge_nodes

from .heartbeat import EXPECTED, LABELS
from .models import (
    SNAPSHOT_EVERY_MINUTES,
    SNAPSHOT_RETENTION_DAYS,
    EmailStatus,
    HealthStatus,
    JobHeartbeat,
    Notification,
    SystemHealthSnapshot,
)


def _database() -> dict[str, Any]:
    started = time.monotonic()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.execute("SELECT SUM(CAST(size AS bigint)) * 8192 FROM sys.database_files")
            size = cursor.fetchone()[0]
    except Exception:  # noqa: BLE001 - la base no responde: se informa caída
        return {"status": HealthStatus.DOWN, "detail": "La base de datos no responde."}
    latency = int((time.monotonic() - started) * 1000)
    return {
        "status": HealthStatus.OK if latency < 500 else HealthStatus.DEGRADED,
        "latency_ms": latency,
        "size_bytes": int(size),
    }


def _migrations() -> dict[str, Any]:
    try:
        executor = MigrationExecutor(connection)
        plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
    except Exception:  # noqa: BLE001 - sin plan de migraciones: degradado
        return {"status": HealthStatus.DEGRADED, "pending": None}
    pending = sorted(f"{m.app_label}.{m.name}" for m, _ in plan)
    return {
        "status": HealthStatus.OK if not pending else HealthStatus.DEGRADED,
        "pending": len(pending),
        "names": pending[:20],
    }


def _storage() -> dict[str, Any]:
    from apps.imports.models import StoredFile
    from apps.integrations.models import IntegrationMessage
    from apps.reports.models import ReportJob

    active = StoredFile.objects.filter(purged_at__isnull=True)
    total = active.aggregate(n=Count("pk"), size=Sum("size"))
    reports = active.filter(
        pk__in=ReportJob.objects.exclude(output__isnull=True).values("output_id")
    ).aggregate(n=Count("pk"), size=Sum("size"))
    payloads = active.filter(
        pk__in=IntegrationMessage.objects.exclude(payload_ref__isnull=True).values("payload_ref_id")
    ).aggregate(n=Count("pk"), size=Sum("size"))
    due = active.filter(retain_until__lte=timezone.now()).count()
    other_n = (total["n"] or 0) - (reports["n"] or 0) - (payloads["n"] or 0)
    other_size = (total["size"] or 0) - (reports["size"] or 0) - (payloads["size"] or 0)
    return {
        "status": HealthStatus.OK if due < 1000 else HealthStatus.DEGRADED,
        "files": total["n"] or 0,
        "bytes": total["size"] or 0,
        "due_for_purge": due,
        "by_use": [
            {
                "use": "reports",
                "label": "Reportes",
                "files": reports["n"] or 0,
                "bytes": reports["size"] or 0,
            },
            {
                "use": "integrations",
                "label": "Contenido de integraciones",
                "files": payloads["n"] or 0,
                "bytes": payloads["size"] or 0,
            },
            {
                "use": "imports",
                "label": "Originales de importación",
                "files": other_n,
                "bytes": other_size,
            },
        ],
    }


def _queues(company_ids: set[Any], plant_ids: set[Any], now: datetime) -> dict[str, Any]:
    from apps.imports.models import BatchStatus, ImportBatch
    from apps.integrations.models import DeadLetter, IntegrationMessage, MessageStatus
    from apps.reports.models import JobStatus, ReportJob

    messages = IntegrationMessage.objects.filter(
        Q(company_id__in=company_ids) | Q(plant_id__in=plant_ids)
    )
    integration = dict(
        messages.filter(status__in=[MessageStatus.PENDING, MessageStatus.RETRYING])
        .values_list("status")
        .annotate(n=Count("pk"))
    )
    dead = DeadLetter.objects.filter(company_id__in=company_ids, resolved_at__isnull=True).count()
    jobs = ReportJob.objects.filter(Q(company_id__in=company_ids) | Q(plant_id__in=plant_ids))
    report_counts = dict(
        jobs.filter(status__in=[JobStatus.QUEUED, JobStatus.RUNNING])
        .values_list("status")
        .annotate(n=Count("pk"))
    )
    failed_24h = jobs.filter(
        status=JobStatus.FAILED, finished_at__gte=now - timedelta(hours=24)
    ).count()
    oldest = jobs.filter(status=JobStatus.QUEUED).order_by("created_at").first()
    imports = ImportBatch.objects.filter(
        company_id__in=company_ids,
        status__in=[BatchStatus.PREVIEW, BatchStatus.WITH_ERRORS],
    ).count()
    emails = Notification.objects.filter(
        company_id__in=company_ids, email_status=EmailStatus.PENDING
    ).count()
    waiting = (now - oldest.created_at).total_seconds() if oldest else 0
    degraded = dead > 0 or waiting > 600 or failed_24h > 0
    return {
        "status": HealthStatus.DEGRADED if degraded else HealthStatus.OK,
        "integrations": {
            "pending": integration.get(MessageStatus.PENDING, 0),
            "retrying": integration.get(MessageStatus.RETRYING, 0),
            "dead_letter": dead,
        },
        "reports": {
            "queued": report_counts.get(JobStatus.QUEUED, 0),
            "running": report_counts.get(JobStatus.RUNNING, 0),
            "failed_24h": failed_24h,
            "oldest_wait_seconds": int(waiting),
        },
        "imports": {"open_previews": imports},
        "emails": {"pending": emails},
    }


def _jobs(now: datetime) -> dict[str, Any]:
    beats = {b.name: b for b in JobHeartbeat.objects.all()}
    rows = []
    worst = HealthStatus.OK
    for name, interval in EXPECTED.items():
        beat = beats.get(name)
        last = beat.last_finished_at if beat else None
        if last is None:
            state = "never"
        elif now - last > interval * 3:
            state = "late"
        elif beat and beat.last_status == "error":
            state = "error"
        else:
            state = "ok"
        # Los diarios y semanales recién instalados aún no corren: no degradan la salud.
        if state in ("late", "error") or (state == "never" and interval < timedelta(days=1)):
            worst = HealthStatus.DEGRADED
        rows.append(
            {
                "name": name,
                "label": LABELS[name],
                "expected_every_seconds": int(interval.total_seconds()),
                "last_finished_at": last.isoformat() if last else None,
                "last_duration_ms": beat.last_duration_ms if beat else None,
                "last_summary": beat.last_summary if beat else {},
                "state": state,
            }
        )
    return {"status": worst, "commands": rows}


def _overall(*parts: dict[str, Any]) -> str:
    statuses = {p["status"] for p in parts}
    if HealthStatus.DOWN in statuses:
        return HealthStatus.DOWN
    if HealthStatus.DEGRADED in statuses:
        return HealthStatus.DEGRADED
    return HealthStatus.OK


def collect(
    company_ids: set[Any], plant_ids: set[Any], now: datetime | None = None
) -> dict[str, Any]:
    now = now or timezone.now()
    database = _database()
    if database["status"] == HealthStatus.DOWN:
        return {"status": HealthStatus.DOWN, "as_of": now.isoformat(), "database": database}
    migrations = _migrations()
    storage = _storage()
    queues = _queues(company_ids, plant_ids, now)
    jobs = _jobs(now)
    nodes = edge_nodes(list(plant_ids), now)
    edge = {
        "status": HealthStatus.DEGRADED
        if any(n["status"] == "disconnected" for n in nodes)
        else HealthStatus.OK,
        "nodes": nodes,
    }
    return {
        "status": _overall(database, migrations, storage, queues, jobs, edge),
        "as_of": now.isoformat(),
        "database": database,
        "migrations": migrations,
        "storage": storage,
        "queues": queues,
        "jobs": jobs,
        "edge": edge,
        "version": {
            "app": app_version(),
            "build": settings.APP_BUILD_SHA,
            "environment": settings.APP_ENV,
            "time_zone": settings.TIME_ZONE,
        },
    }


def summary(user: Any, now: datetime | None = None) -> dict[str, Any]:
    access = ReportingAccess.for_user(user)
    plants = access.plants(perms.OPS_VIEW)
    plant_ids = set(plants.values_list("pk", flat=True))
    company_ids = set(plants.values_list("company_id", flat=True))
    return collect(company_ids, plant_ids, now)


def snapshot_if_due(now: datetime | None = None) -> SystemHealthSnapshot | None:
    """Instantánea global cada 5 minutos (todas las empresas), para el histórico."""
    now = now or timezone.now()
    last = SystemHealthSnapshot.objects.order_by("-created_at").first()
    if last and now - last.created_at < timedelta(minutes=SNAPSHOT_EVERY_MINUTES):
        return None
    from apps.organization.models import Plant

    plants = Plant.objects.filter(is_active=True)
    data = collect(
        set(plants.values_list("company_id", flat=True)),
        set(plants.values_list("pk", flat=True)),
        now,
    )
    checks = {
        key: {"status": data[key]["status"]}
        for key in ("database", "migrations", "storage", "queues", "jobs", "edge")
        if key in data
    }
    if "queues" in data:
        checks["queues"].update(
            dead_letter=data["queues"]["integrations"]["dead_letter"],
            reports_queued=data["queues"]["reports"]["queued"],
        )
        checks["edge"]["disconnected"] = sum(
            1 for n in data["edge"]["nodes"] if n["status"] == "disconnected"
        )
        checks["database"]["latency_ms"] = data["database"].get("latency_ms")
    return SystemHealthSnapshot.objects.create(status=data["status"], checks=checks)


def purge_snapshots(now: datetime | None = None) -> int:
    before = (now or timezone.now()) - timedelta(days=SNAPSHOT_RETENTION_DAYS)
    deleted, _ = SystemHealthSnapshot.objects.filter(created_at__lt=before).delete()
    return deleted
