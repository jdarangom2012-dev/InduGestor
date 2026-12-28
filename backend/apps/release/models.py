"""Liberación, respaldos y diagnóstico (Sprint 17, decisiones 3, 4 y 7).

- **Manifiesto de liberación**: lo genera ``manage.py release_manifest`` en cada instalación o
  actualización. Versiones, migraciones con su huella, huella de la interfaz compilada y
  compatibilidad. Inmutable.
- **Respaldo**: lo registra ``manage.py backup_database`` (pg_dump en formato custom con
  SHA-256 y conteos exactos tomados en la misma instantánea del volcado). Solo cambia cuando la
  retención borra el archivo.
- **Prueba de restauración**: ``manage.py verify_restore`` restaura un respaldo en un servidor
  alterno y compara migraciones, conteos y huella. Un respaldo **cuenta** solo con una prueba
  aprobada. Inmutable.

Reglas en PostgreSQL además de los servicios (migración 0002).
"""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q

PERMISSIONS = [
    ("view", "Consultar la versión, la compatibilidad y los respaldos"),
    ("manage", "Gestionar los problemas conocidos de la liberación"),
    ("view_diagnostics", "Consultar y descargar el diagnóstico del sistema"),
]


class ReleaseManifest(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    version = models.CharField("versión", max_length=40)
    build = models.CharField("compilación", max_length=64, blank=True)
    api_version = models.CharField("versión de la API", max_length=10)
    migrations = models.JSONField("migraciones")
    frontend = models.JSONField("interfaz compilada", null=True, blank=True)
    components = models.JSONField("componentes")
    compatibility = models.JSONField("compatibilidad")
    sha256 = models.CharField("huella", max_length=64)
    created_at = models.DateTimeField("generado", auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "manifiesto de liberación"
        verbose_name_plural = "manifiestos de liberación"
        ordering = ["-created_at"]
        default_permissions = ()
        permissions = PERMISSIONS
        constraints = [
            models.CheckConstraint(condition=~Q(version=""), name="rel_manifest_version"),
            models.CheckConstraint(
                condition=Q(sha256__regex=r"^[0-9a-f]{64}$"), name="rel_manifest_sha"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.version} ({self.created_at:%Y-%m-%d %H:%M})"


class BackupKind(models.TextChoices):
    DAILY = "daily", "Diario"
    WEEKLY = "weekly", "Semanal"
    MANUAL = "manual", "Manual"


class BackupStatus(models.TextChoices):
    SUCCEEDED = "succeeded", "Completado"
    FAILED = "failed", "Fallido"


class BackupRecord(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    kind = models.CharField("tipo", max_length=10, choices=BackupKind.choices)
    status = models.CharField("estado", max_length=10, choices=BackupStatus.choices)
    # Solo el nombre del archivo, nunca la ruta del servidor.
    file_name = models.CharField("archivo", max_length=120, blank=True)
    size_bytes = models.BigIntegerField("tamaño (bytes)", default=0)
    sha256 = models.CharField("huella", max_length=64, blank=True)
    app_version = models.CharField("versión", max_length=40)
    server_version = models.CharField("versión de PostgreSQL", max_length=20, blank=True)
    migrations_sha256 = models.CharField("huella de migraciones", max_length=64, blank=True)
    migrations_count = models.PositiveIntegerField("migraciones", default=0)
    table_counts = models.JSONField("conteos por tabla", default=dict)
    error = models.CharField("error", max_length=300, blank=True)
    started_at = models.DateTimeField("inicio")
    finished_at = models.DateTimeField("fin")
    pruned_at = models.DateTimeField("archivo retirado", null=True, blank=True)

    class Meta:
        verbose_name = "respaldo"
        verbose_name_plural = "respaldos"
        ordering = ["-started_at"]
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=Q(kind__in=BackupKind.values), name="rel_backup_kind_valid"
            ),
            models.CheckConstraint(
                condition=Q(status__in=BackupStatus.values), name="rel_backup_status_valid"
            ),
            models.CheckConstraint(
                condition=Q(status="failed")
                | (Q(sha256__regex=r"^[0-9a-f]{64}$") & ~Q(file_name="") & Q(size_bytes__gt=0)),
                name="rel_backup_ok_has_file",
            ),
            models.CheckConstraint(
                condition=Q(finished_at__gte=models.F("started_at")), name="rel_backup_times"
            ),
        ]


class RestoreStatus(models.TextChoices):
    PASSED = "passed", "Verificada"
    FAILED = "failed", "Fallida"


class RestoreTest(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    backup = models.ForeignKey(
        BackupRecord, verbose_name="respaldo", on_delete=models.PROTECT, related_name="restores"
    )
    status = models.CharField("estado", max_length=10, choices=RestoreStatus.choices)
    # Nombre descriptivo del servidor alterno (nunca su dirección).
    target_label = models.CharField("servidor alterno", max_length=80)
    checks = models.JSONField("comprobaciones", default=dict)
    duration_ms = models.PositiveIntegerField("duración (ms)", default=0)
    error = models.CharField("error", max_length=300, blank=True)
    performed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="realizada por",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    created_at = models.DateTimeField("verificada", auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "prueba de restauración"
        verbose_name_plural = "pruebas de restauración"
        ordering = ["-created_at"]
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=RestoreStatus.values), name="rel_restore_status_valid"
            ),
            models.CheckConstraint(condition=~Q(target_label=""), name="rel_restore_target"),
        ]
