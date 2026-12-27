"""Reportes predefinidos y trabajos asíncronos (Sprint 16, decisiones 4 y 5).

No hay SQL libre: un reporte es una definición versionada del catálogo cerrado
(``reports/registry.py``) con parámetros tipados. Cada solicitud es un **trabajo** que corre el
comando ``run_report_jobs``; el archivo resultante se guarda cifrado (``imports.StoredFile``),
vence a los 7 días y solo lo descarga quien lo pidió, revalidando su permiso.

Reglas que garantiza PostgreSQL además de los servicios (migración 0002): definición sin cambios
una vez creada; identidad del trabajo inmutable (quién, qué, con qué filtros y formato);
transiciones ``queued → running → succeeded|failed``, ``queued → cancelled``,
``succeeded → expired``; sin borrado de trabajos.
"""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.imports.models import StoredFile
from apps.organization.models import Company, Plant

PERMISSIONS = [
    ("run", "Generar reportes predefinidos"),
    ("export", "Descargar reportes generados"),
]
CODE_RE = r"^[a-z][a-z0-9_]{2,39}$"
TEXT_MAX = 500
RETENTION_DAYS = 7
MAX_ROWS = 200_000
MAX_INFLIGHT = 3


class ReportFormat(models.TextChoices):
    CSV = "csv", "CSV"
    XLSX = "xlsx", "Excel"


class JobStatus(models.TextChoices):
    QUEUED = "queued", "En cola"
    RUNNING = "running", "Generando"
    SUCCEEDED = "succeeded", "Listo"
    FAILED = "failed", "Falló"
    CANCELLED = "cancelled", "Cancelado"
    EXPIRED = "expired", "Vencido"


INFLIGHT = (JobStatus.QUEUED, JobStatus.RUNNING)


class ReportDefinition(models.Model):
    """Versión de un reporte del catálogo. Una versión publicada no cambia (trigger)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField("código", max_length=40)
    version = models.PositiveSmallIntegerField("versión")
    name = models.CharField("nombre", max_length=120)
    description = models.CharField("descripción", max_length=TEXT_MAX)
    params = models.JSONField("parámetros tipados")
    columns = models.JSONField("columnas")
    is_active = models.BooleanField("vigente", default=True)
    created_at = models.DateTimeField("creada", auto_now_add=True)

    class Meta:
        verbose_name = "definición de reporte"
        verbose_name_plural = "definiciones de reporte"
        ordering = ["code", "-version"]
        default_permissions = ()
        permissions = PERMISSIONS
        constraints = [
            models.UniqueConstraint(fields=["code", "version"], name="rep_def_version_uniq"),
            models.UniqueConstraint(
                fields=["code"], condition=Q(is_active=True), name="rep_def_one_active"
            ),
            models.CheckConstraint(condition=Q(code__regex=CODE_RE), name="rep_def_code_valid"),
            models.CheckConstraint(condition=Q(version__gte=1), name="rep_def_version_pos"),
        ]

    def __str__(self) -> str:
        return f"{self.code} v{self.version}"


class ReportJob(models.Model):
    """Una solicitud de reporte. Los filtros quedan congelados (``params``) al pedirla."""

    entity_type = "report_job"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(
        Company, verbose_name="empresa", on_delete=models.PROTECT, related_name="+"
    )
    plant = models.ForeignKey(
        Plant,
        verbose_name="planta (si es una sola)",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    requester = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="solicitado por",
        on_delete=models.PROTECT,
        related_name="+",
    )
    definition = models.ForeignKey(
        ReportDefinition, verbose_name="reporte", on_delete=models.PROTECT, related_name="jobs"
    )
    format = models.CharField("formato", max_length=10, choices=ReportFormat.choices)
    params = models.JSONField("filtros congelados")
    status = models.CharField(
        "estado", max_length=20, choices=JobStatus.choices, default=JobStatus.QUEUED
    )
    row_count = models.PositiveIntegerField("filas", null=True, blank=True)
    output = models.ForeignKey(
        StoredFile,
        verbose_name="archivo cifrado",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    output_name = models.CharField("nombre del archivo", max_length=150, blank=True)
    output_size = models.PositiveIntegerField("tamaño", null=True, blank=True)
    output_sha256 = models.CharField("SHA-256", max_length=64, blank=True)
    error_code = models.CharField("código de error", max_length=60, blank=True)
    error_message = models.CharField("error", max_length=TEXT_MAX, blank=True)
    correlation_id = models.CharField("correlación", max_length=64, blank=True)
    created_at = models.DateTimeField("solicitado", auto_now_add=True, db_index=True)
    started_at = models.DateTimeField("iniciado", null=True, blank=True)
    finished_at = models.DateTimeField("terminado", null=True, blank=True)
    expires_at = models.DateTimeField("vence", null=True, blank=True)
    downloads = models.PositiveIntegerField("descargas", default=0)
    last_download_at = models.DateTimeField("última descarga", null=True, blank=True)

    class Meta:
        verbose_name = "trabajo de reporte"
        verbose_name_plural = "trabajos de reporte"
        ordering = ["-created_at"]
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=Q(format__in=ReportFormat.values), name="rep_job_format_valid"
            ),
            models.CheckConstraint(
                condition=Q(status__in=JobStatus.values), name="rep_job_status_valid"
            ),
            models.CheckConstraint(
                condition=~Q(status=JobStatus.SUCCEEDED)
                | (
                    Q(row_count__isnull=False)
                    & Q(finished_at__isnull=False)
                    & Q(expires_at__isnull=False)
                    & ~Q(output_name="")
                ),
                name="rep_job_succeeded_complete",
            ),
            models.CheckConstraint(
                condition=~Q(status=JobStatus.FAILED) | ~Q(error_code=""),
                name="rep_job_failed_reason",
            ),
            models.CheckConstraint(
                condition=Q(output__isnull=True)
                | Q(status__in=[JobStatus.SUCCEEDED, JobStatus.EXPIRED]),
                name="rep_job_output_when_done",
            ),
        ]
        indexes = [
            models.Index(fields=["status", "created_at"], name="rep_job_status_idx"),
            models.Index(fields=["requester", "status"], name="rep_job_requester_idx"),
        ]
