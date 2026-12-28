"""Diagnóstico del sistema (Sprint 17, decisión 4).

Un documento para soporte, descargable en JSON y **sin secretos**: versión y manifiesto,
migraciones, configuración como sí/no (nunca valores), salud (base, colas, latidos, nodos edge),
respaldos y los últimos errores como **códigos** con fecha (sin mensajes libres, rutas, IP ni
contenido). Las colas, nodos y errores se limitan a las plantas del alcance del usuario.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from django.conf import settings
from django.utils import timezone

from apps.common.version import API_VERSION
from apps.operations import health
from apps.operations.models import JobHeartbeat

from . import backup, manifest
from .access import DIAGNOSTICS, ReleaseAccess
from .models import BackupRecord, ReleaseManifest

ERRORS_DAYS = 7
ERRORS_MAX = 20


def config_flags() -> dict[str, bool]:
    import os

    email_backend = getattr(settings, "EMAIL_BACKEND", "")
    return {
        "debug_off": not settings.DEBUG,
        "production": settings.APP_ENV == "production",
        "secure_cookies": bool(getattr(settings, "SESSION_COOKIE_SECURE", False)),
        "hsts": bool(getattr(settings, "SECURE_HSTS_SECONDS", 0)),
        "ssl_redirect": bool(getattr(settings, "SECURE_SSL_REDIRECT", False)),
        "trusted_proxies": bool(getattr(settings, "TRUSTED_PROXIES", [])),
        "allowed_hosts": bool([h for h in settings.ALLOWED_HOSTS if h not in ("*",)]),
        "shared_cache": "redis" in settings.CACHES["default"]["BACKEND"].lower(),
        "email_smtp": "smtp" in email_backend.lower() and bool(getattr(settings, "EMAIL_HOST", "")),
        "import_files_key": bool(getattr(settings, "IMPORT_FILES_KEY", "")),
        "backup_dir": bool(os.environ.get("BACKUP_DIR")),
        "restore_server": bool(os.environ.get("RESTORE_POSTGRES_HOST")),
        "persistent_connections": bool(settings.DATABASES["default"].get("CONN_MAX_AGE")),
    }


def last_errors(company_ids: set[Any], plant_ids: set[Any]) -> list[dict[str, Any]]:
    from apps.imports.models import BatchStatus, ImportBatch
    from apps.integrations.models import DeadLetter
    from apps.reports.models import JobStatus, ReportJob

    since = timezone.now() - timedelta(days=ERRORS_DAYS)
    rows: list[dict[str, Any]] = []
    for beat in JobHeartbeat.objects.filter(last_status="error"):
        rows.append(
            {
                "source": "job",
                "code": beat.name,
                "at": (beat.last_finished_at or beat.last_started_at or since).isoformat(),
                "plant": None,
            }
        )
    reports = ReportJob.objects.filter(
        status=JobStatus.FAILED, created_at__gte=since, company_id__in=company_ids
    ).select_related("definition", "plant")
    for job in reports.order_by("-created_at")[:ERRORS_MAX]:
        if job.plant_id and job.plant_id not in plant_ids:
            continue
        rows.append(
            {
                "source": "report",
                "code": f"{job.definition.code}:{job.error_code or 'error'}",
                "at": job.created_at.isoformat(),
                "plant": job.plant.code if job.plant_id else None,
            }
        )
    dead = DeadLetter.objects.filter(
        created_at__gte=since,
        resolved_at__isnull=True,
        message__company_id__in=company_ids,
    ).select_related("message__integration", "message__plant")
    for item in dead.order_by("-created_at")[:ERRORS_MAX]:
        message = item.message
        if message.plant_id and message.plant_id not in plant_ids:
            continue
        rows.append(
            {
                "source": "integration",
                "code": f"{message.integration.code}:{item.reason_code}",
                "at": item.created_at.isoformat(),
                "plant": message.plant.code if message.plant_id else None,
            }
        )
    imports = ImportBatch.objects.filter(
        status=BatchStatus.FAILED, updated_at__gte=since, plant_id__in=plant_ids
    ).select_related("plant")
    for batch in imports.order_by("-updated_at")[:ERRORS_MAX]:
        rows.append(
            {
                "source": "import",
                "code": batch.failure_code or "failed",
                "at": batch.updated_at.isoformat(),
                "plant": batch.plant.code,
            }
        )
    rows.sort(key=lambda r: r["at"], reverse=True)
    return rows[:ERRORS_MAX]


def build(access: ReleaseAccess) -> dict[str, Any]:
    now = timezone.now()
    plants = access.plants(DIAGNOSTICS)
    plant_ids = set(plants.values_list("pk", flat=True))
    company_ids = set(plants.values_list("company_id", flat=True))
    latest = ReleaseManifest.objects.order_by("-created_at").first()
    running = manifest.app_version_label()
    state = manifest.migration_state()
    status = health.collect(company_ids, plant_ids, now)
    last_backup = BackupRecord.objects.order_by("-started_at").first()
    verified = backup.latest_verified()
    return {
        "generated_at": now.isoformat(),
        "version": {
            "running": running,
            "build": settings.APP_BUILD_SHA,
            "api_version": API_VERSION,
            "environment": settings.APP_ENV,
            "time_zone": settings.TIME_ZONE,
            "manifest": manifest.manifest_data(latest),
            "manifest_matches": bool(
                latest
                and latest.version == running
                and latest.migrations["sha256"] == state["sha256"]
            ),
        },
        "migrations": {
            "count": state["count"],
            "applied": state["applied_count"],
            "pending": state["pending"],
        },
        "config": config_flags(),
        "health": status,
        "backups": {
            "last": backup.backup_data(last_backup) if last_backup else None,
            "last_verified": verified,
            "stale": backup.is_stale(verified, now),
        },
        "errors": last_errors(company_ids, plant_ids),
    }
