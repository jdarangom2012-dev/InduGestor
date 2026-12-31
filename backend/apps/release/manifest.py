"""Manifiesto de liberación (Sprint 17, decisión 3).

Reúne en un documento con huella SHA-256: versión y compilación, migraciones (aplicadas y en
disco, con su huella), huella de la interfaz compilada (``build-manifest.json`` de Caddy),
componentes (Python, Django, PostgreSQL) y compatibilidad (API v1, PostgreSQL 18 y versión
mínima de HMI Lite). Lo genera ``manage.py release_manifest`` en cada instalación o
actualización; la API devuelve el último.
"""

from __future__ import annotations

import hashlib
import json
import platform
from typing import Any

import django
from django.conf import settings
from django.db import connection
from django.db.migrations.loader import MigrationLoader

from apps.common.version import API_VERSION, app_version

from .models import ReleaseManifest

POSTGRES_MAJOR = 18
# Versión mínima de HMI Lite probada con esta liberación (contrato de sincronización del
# Sprint 11 y drivers del Sprint 12). HMI Lite se instala aparte y no se modifica aquí.
HMI_LITE_MIN = "0.3.0"


def canonical(data: Any) -> str:
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def sha256_of(data: Any) -> str:
    return hashlib.sha256(canonical(data).encode()).hexdigest()


def migration_state() -> dict[str, Any]:
    """Migraciones en disco y aplicadas. ``pending`` > 0 significa que falta ``migrate``."""
    loader = MigrationLoader(connection, ignore_no_migrations=True)
    on_disk = sorted(f"{app}.{name}" for app, name in loader.disk_migrations)
    applied = sorted(f"{app}.{name}" for app, name in loader.applied_migrations)
    ours = set(on_disk)
    return {
        "count": len(on_disk),
        "sha256": hashlib.sha256("\n".join(on_disk).encode()).hexdigest(),
        "applied_count": len([m for m in applied if m in ours]),
        "applied_sha256": hashlib.sha256(
            "\n".join(m for m in applied if m in ours).encode()
        ).hexdigest(),
        "pending": sorted(ours - set(applied)),
    }


def server_version() -> str:
    with connection.cursor() as cursor:
        cursor.execute("SELECT CAST(SERVERPROPERTY('ProductVersion') AS nvarchar(128))")
        return str(cursor.fetchone()[0])


def components() -> dict[str, str]:
    return {
        "python": platform.python_version(),
        "django": django.get_version(),
        "postgresql": server_version(),
    }


def compatibility(postgres: str | None = None) -> dict[str, Any]:
    postgres = postgres or server_version()
    major = int(postgres.split(".")[0]) if postgres[:2].isdigit() else 0
    return {
        "api_versions": [API_VERSION],
        "postgresql": {"required_major": POSTGRES_MAJOR, "found": postgres},
        "postgresql_ok": major == POSTGRES_MAJOR,
        "hmi_lite_min": HMI_LITE_MIN,
        "frontend_version": app_version_label(),
    }


def app_version_label(version: str | None = None) -> str:
    """Versión semántica para mostrar: ``1.0.0rc1`` (PEP 440) → ``1.0.0-rc.1``."""
    version = version or app_version()
    for tag in ("rc", "b", "a"):
        if tag in version:
            base, _, number = version.partition(tag)
            name = {"rc": "rc", "b": "beta", "a": "alpha"}[tag]
            return f"{base}-{name}.{number}"
    return version


def validate_frontend(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict) or not isinstance(data.get("files"), dict):
        raise ValueError("build-manifest.json no tiene el formato esperado.")  # noqa: TRY004
    files = data["files"]
    digest = hashlib.sha256(
        json.dumps(files, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()
    # El script de compilación usa JSON.stringify (mismo orden de inserción, sin espacios).
    if data.get("digest") not in (digest, None):
        raise ValueError("La huella de la interfaz no coincide con sus archivos.")
    return {
        "version": str(data.get("version", ""))[:40],
        "digest": str(data.get("digest") or digest),
        "files": len(files),
    }


def build(frontend: dict[str, Any] | None = None) -> dict[str, Any]:
    comps = components()
    body = {
        "version": app_version_label(),
        "build": settings.APP_BUILD_SHA,
        "api_version": API_VERSION,
        "migrations": migration_state(),
        "frontend": frontend,
        "components": comps,
        "compatibility": compatibility(comps["postgresql"]),
    }
    body["sha256"] = sha256_of(body)
    return body


def create(frontend: dict[str, Any] | None = None) -> ReleaseManifest:
    body = build(frontend)
    return ReleaseManifest.objects.create(**body)


def manifest_data(item: ReleaseManifest | None) -> dict[str, Any] | None:
    if item is None:
        return None
    return {
        "id": str(item.id),
        "version": item.version,
        "build": item.build,
        "api_version": item.api_version,
        "migrations": {k: v for k, v in item.migrations.items() if k != "pending"}
        | {"pending": len(item.migrations.get("pending", []))},
        "frontend": item.frontend,
        "components": item.components,
        "compatibility": item.compatibility,
        "sha256": item.sha256,
        "created_at": item.created_at.isoformat(),
    }
