"""Respaldo y restauración verificada (Sprint 17, decisión 7).

**Respaldo.** ``pg_dump`` en formato custom de la instantánea exportada por una transacción
``REPEATABLE READ``; en esa misma transacción se cuentan las filas de cada tabla, así los conteos
corresponden exactamente al volcado. Se guarda el SHA-256 del archivo y la huella de migraciones.
Retención: 7 diarios y 4 semanales (el del domingo es semanal). La clave ``IMPORT_FILES_KEY``
**no** va en el respaldo: se custodia aparte (docs/DEPLOY.md).

**Restauración verificada.** En un servidor alterno (``RESTORE_POSTGRES_*``) se crea una base
temporal, se restaura el archivo y se comprueban: la huella del archivo, las migraciones
aplicadas y los conteos por tabla. La base temporal se borra al terminar. Un respaldo cuenta
solo con una restauración verificada.

Nunca se registran rutas del servidor, direcciones ni contraseñas: solo el nombre del archivo y
la etiqueta del servidor alterno.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
from django.conf import settings
from django.utils import timezone
from psycopg import sql

from .manifest import app_version_label
from .models import BackupKind, BackupRecord, BackupStatus, RestoreStatus, RestoreTest

DAILY_KEEP = 7
WEEKLY_KEEP = 4
FILE_RE = re.compile(r"^indugestor-(daily|weekly|manual)-\d{8}T\d{6}Z\.dump$")
ERROR_MAX = 300


class BackupError(Exception):
    pass


def _db() -> dict[str, Any]:
    db = settings.DATABASES["default"]
    return {
        "host": db["HOST"],
        "port": str(db["PORT"]),
        "user": db["USER"],
        "password": db["PASSWORD"],
        "dbname": db["NAME"],
    }


def _env(password: str) -> dict[str, str]:
    # La contraseña va por variable de entorno del proceso hijo, nunca en la línea de comandos.
    return {**os.environ, "PGPASSWORD": password}


def backup_dir() -> Path:
    value = os.environ.get("BACKUP_DIR", "")
    if not value:
        raise BackupError("BACKUP_DIR no está definido.")
    path = Path(value)
    path.mkdir(parents=True, exist_ok=True)
    return path


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _clean(error: Exception | str) -> str:
    """Mensaje sin rutas ni secretos (solo la primera línea, recortada)."""
    text = str(error).strip().splitlines()[0] if str(error).strip() else type(error).__name__
    text = re.sub(r"(/[^\s:]+)+", "<ruta>", text)
    text = re.sub(r"[A-Za-z]:\\[^\s]+", "<ruta>", text)
    return text[:ERROR_MAX]


def _table_counts(cursor: Any) -> dict[str, int]:
    cursor.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename")
    tables = [row[0] for row in cursor.fetchall()]
    counts: dict[str, int] = {}
    for table in tables:
        cursor.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table)))
        counts[table] = int(cursor.fetchone()[0])
    return counts


def _migrations(cursor: Any) -> tuple[int, str]:
    cursor.execute("SELECT app || '.' || name FROM django_migrations ORDER BY app, name")
    names = [row[0] for row in cursor.fetchall()]
    return len(names), hashlib.sha256("\n".join(names).encode()).hexdigest()


def kind_for(now: datetime) -> str:
    return BackupKind.WEEKLY if timezone.localtime(now).weekday() == 6 else BackupKind.DAILY


def create_backup(kind: str | None = None, now: datetime | None = None) -> BackupRecord:
    started = now or timezone.now()
    kind = kind or kind_for(started)
    folder = backup_dir()
    name = f"indugestor-{kind}-{started.astimezone(timezone.UTC):%Y%m%dT%H%M%SZ}.dump"
    target = folder / name
    partial = folder / f".{name}.partial"
    params = _db()
    values: dict[str, Any] = {"kind": kind, "app_version": app_version_label()}
    try:
        with psycopg.connect(
            host=params["host"],
            port=params["port"],
            user=params["user"],
            password=params["password"],
            dbname=params["dbname"],
        ) as conn:
            conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
            conn.read_only = True
            with conn.cursor() as cursor:
                cursor.execute("SELECT pg_export_snapshot()")
                snapshot = cursor.fetchone()[0]
                cursor.execute("SHOW server_version")
                values["server_version"] = str(cursor.fetchone()[0]).split(" ")[0]
                result = subprocess.run(
                    [
                        "pg_dump",
                        "--format=custom",
                        "--compress=6",
                        "--no-owner",
                        f"--snapshot={snapshot}",
                        "--host",
                        params["host"],
                        "--port",
                        params["port"],
                        "--username",
                        params["user"],
                        "--file",
                        str(partial),
                        params["dbname"],
                    ],
                    env=_env(params["password"]),
                    capture_output=True,
                    text=True,
                    timeout=6 * 3600,
                    check=False,
                )
                if result.returncode != 0:
                    raise BackupError(f"pg_dump falló: {result.stderr}")
                values["migrations_count"], values["migrations_sha256"] = _migrations(cursor)
                values["table_counts"] = _table_counts(cursor)
        partial.replace(target)
        values.update(
            status=BackupStatus.SUCCEEDED,
            file_name=name,
            size_bytes=target.stat().st_size,
            sha256=sha256_file(target),
        )
    except Exception as error:  # noqa: BLE001 - se registra el fallo sin rutas
        partial.unlink(missing_ok=True)
        values.update(status=BackupStatus.FAILED, error=_clean(error))
    return BackupRecord.objects.create(
        started_at=started, finished_at=max(timezone.now(), started), **values
    )


def prune(now: datetime | None = None) -> list[str]:
    """Retiene los 7 diarios y los 4 semanales más recientes (los manuales no se tocan)."""
    folder = backup_dir()
    removed: list[str] = []
    for kind, keep in ((BackupKind.DAILY, DAILY_KEEP), (BackupKind.WEEKLY, WEEKLY_KEEP)):
        old = BackupRecord.objects.filter(
            kind=kind, status=BackupStatus.SUCCEEDED, pruned_at__isnull=True
        ).order_by("-started_at")[keep:]
        for item in old:
            if FILE_RE.match(item.file_name):
                (folder / item.file_name).unlink(missing_ok=True)
            BackupRecord.objects.filter(pk=item.pk).update(pruned_at=now or timezone.now())
            removed.append(item.file_name)
    return removed


def _restore_params() -> dict[str, str]:
    host = os.environ.get("RESTORE_POSTGRES_HOST", "")
    if not host:
        raise BackupError("No hay servidor alterno configurado (RESTORE_POSTGRES_HOST).")
    return {
        "host": host,
        "port": os.environ.get("RESTORE_POSTGRES_PORT", "5432"),
        "user": os.environ.get("RESTORE_POSTGRES_USER", "") or "postgres",
        "password": os.environ.get("RESTORE_POSTGRES_PASSWORD", ""),
        "label": os.environ.get("RESTORE_TARGET_LABEL", "") or "servidor alterno",
    }


def verify_restore(backup: BackupRecord, user: Any = None) -> RestoreTest:
    clock = time.monotonic()
    checks: dict[str, Any] = {}
    error = ""
    label = os.environ.get("RESTORE_TARGET_LABEL", "") or "servidor alterno"
    try:
        if backup.status != BackupStatus.SUCCEEDED or backup.pruned_at is not None:
            raise BackupError("El respaldo no está disponible para restaurar.")
        target = _restore_params()
        label = target["label"]
        path = backup_dir() / backup.file_name
        if not path.is_file():
            raise BackupError("El archivo del respaldo no está en la carpeta de respaldos.")
        checks["file_sha256"] = sha256_file(path) == backup.sha256
        if not checks["file_sha256"]:
            raise BackupError("La huella del archivo no coincide: el respaldo está dañado.")
        temp_db = f"indugestor_restore_{uuid.uuid4().hex[:12]}"
        admin = {k: target[k] for k in ("host", "port", "user", "password")}
        with psycopg.connect(**admin, dbname="postgres", autocommit=True) as conn:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(temp_db)))
        try:
            result = subprocess.run(
                [
                    "pg_restore",
                    "--no-owner",
                    "--exit-on-error",
                    "--jobs=2",
                    "--host",
                    target["host"],
                    "--port",
                    target["port"],
                    "--username",
                    target["user"],
                    "--dbname",
                    temp_db,
                    str(path),
                ],
                env=_env(target["password"]),
                capture_output=True,
                text=True,
                timeout=6 * 3600,
                check=False,
            )
            checks["pg_restore"] = result.returncode == 0
            if result.returncode != 0:
                raise BackupError(f"pg_restore falló: {result.stderr}")
            with psycopg.connect(**admin, dbname=temp_db) as conn, conn.cursor() as cursor:
                count, digest = _migrations(cursor)
                checks["migrations"] = (
                    count == backup.migrations_count and digest == backup.migrations_sha256
                )
                counts = _table_counts(cursor)
            expected = backup.table_counts
            diff = sorted(
                t for t in set(expected) | set(counts) if expected.get(t) != counts.get(t)
            )
            checks["tables"] = len(expected)
            checks["rows"] = sum(expected.values())
            checks["counts_match"] = not diff
            if diff:
                checks["count_mismatches"] = diff[:20]
        finally:
            with psycopg.connect(**admin, dbname="postgres", autocommit=True) as conn:
                conn.execute(
                    sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                        sql.Identifier(temp_db)
                    )
                )
    except Exception as exc:  # noqa: BLE001 - el fallo queda registrado
        error = _clean(exc)
    passed = (
        not error
        and checks.get("file_sha256")
        and checks.get("pg_restore")
        and checks.get("migrations")
        and checks.get("counts_match")
    )
    return RestoreTest.objects.create(
        backup=backup,
        status=RestoreStatus.PASSED if passed else RestoreStatus.FAILED,
        target_label=label[:80],
        checks=checks,
        duration_ms=int((time.monotonic() - clock) * 1000),
        error=error or ("" if passed else "Alguna comprobación no coincide."),
        performed_by=user,
    )


def latest_verified() -> dict[str, Any] | None:
    test = (
        RestoreTest.objects.filter(status=RestoreStatus.PASSED)
        .select_related("backup")
        .order_by("-backup__started_at", "-created_at")
        .first()
    )
    return restore_data(test) if test else None


def backup_data(item: BackupRecord) -> dict[str, Any]:
    last = item.restores.order_by("-created_at").first()
    return {
        "id": str(item.id),
        "kind": item.kind,
        "kind_label": BackupKind(item.kind).label,
        "status": item.status,
        "file_name": item.file_name,
        "size_bytes": item.size_bytes,
        "sha256": item.sha256,
        "app_version": item.app_version,
        "server_version": item.server_version,
        "migrations_count": item.migrations_count,
        "tables": len(item.table_counts),
        "rows": sum(item.table_counts.values()),
        "error": item.error,
        "started_at": item.started_at.isoformat(),
        "finished_at": item.finished_at.isoformat(),
        "pruned_at": item.pruned_at.isoformat() if item.pruned_at else None,
        "verified": bool(last and last.status == RestoreStatus.PASSED),
        "last_restore": restore_data(last, nested=True) if last else None,
    }


def restore_data(item: RestoreTest, nested: bool = False) -> dict[str, Any]:
    body: dict[str, Any] = {
        "id": str(item.id),
        "status": item.status,
        "target_label": item.target_label,
        "checks": item.checks,
        "duration_ms": item.duration_ms,
        "error": item.error,
        "created_at": item.created_at.isoformat(),
    }
    if not nested:
        body["backup"] = {
            "id": str(item.backup_id),
            "file_name": item.backup.file_name,
            "started_at": item.backup.started_at.isoformat(),
            "app_version": item.backup.app_version,
            "size_bytes": item.backup.size_bytes,
        }
    return body


def is_stale(item: dict[str, Any] | None, now: datetime | None = None) -> bool:
    """Sin restauración verificada de un respaldo de los últimos 8 días."""
    if item is None:
        return True
    started = datetime.fromisoformat(item["backup"]["started_at"])
    return (now or timezone.now()) - started > timedelta(days=8)
