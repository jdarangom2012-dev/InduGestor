"""Operación del sistema (Sprint 16, decisiones 7, 8 y 9).

- **Notificaciones** en la aplicación y, por suscripción, por correo. Las generan los comandos
  periódicos; se conservan 90 días.
- **Salud del sistema**: una instantánea cada 5 minutos (30 días), sin secretos ni rutas internas.
- **Mantenimiento seguro**: solo acciones de una lista blanca, con vista previa, motivo,
  confirmación escribiendo el código y auditoría. El registro de cada ejecución es inmutable.
- **Latidos** de los comandos periódicos, para saber cuándo corrieron por última vez.

Reglas en PostgreSQL además de los servicios (migración 0002): instantáneas y acciones de
mantenimiento de solo inserción; una notificación solo cambia su lectura y su envío por correo.
"""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.organization.models import Company

PERMISSIONS = [
    ("view", "Consultar la salud del sistema, colas, nodos y trabajos"),
    ("manage", "Ejecutar acciones de mantenimiento seguro (alcance de empresa)"),
]
TEXT_MAX = 500
NOTIFICATION_RETENTION_DAYS = 90
SNAPSHOT_RETENTION_DAYS = 30
SNAPSHOT_EVERY_MINUTES = 5


class NotificationKind(models.TextChoices):
    REPORT_READY = "report_ready", "Reporte listo"
    REPORT_FAILED = "report_failed", "Reporte fallido"
    INTEGRATION_DEAD_LETTER = "integration_dead_letter", "Mensaje de integración en dead-letter"
    EDGE_DISCONNECTED = "edge_disconnected", "Nodo edge desconectado"
    NONCONFORMANCE_CRITICAL = "nonconformance_critical", "No conformidad crítica abierta"


class Severity(models.TextChoices):
    INFO = "info", "Información"
    WARNING = "warning", "Advertencia"
    CRITICAL = "critical", "Crítica"


class EmailStatus(models.TextChoices):
    NONE = "none", "Sin correo"
    PENDING = "pending", "Por enviar"
    SENT = "sent", "Enviado"
    FAILED = "failed", "Fallido"


class Notification(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="destinatario",
        on_delete=models.CASCADE,
        related_name="+",
    )
    company = models.ForeignKey(
        Company,
        verbose_name="empresa",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="+",
    )
    kind = models.CharField("tipo", max_length=40, choices=NotificationKind.choices)
    severity = models.CharField(
        "severidad", max_length=10, choices=Severity.choices, default=Severity.INFO
    )
    title = models.CharField("título", max_length=200)
    body = models.CharField("detalle", max_length=TEXT_MAX, blank=True)
    link = models.CharField("enlace interno", max_length=200, blank=True)
    dedupe_key = models.CharField("clave de unicidad", max_length=120, blank=True)
    created_at = models.DateTimeField("creada", auto_now_add=True, db_index=True)
    read_at = models.DateTimeField("leída", null=True, blank=True)
    email_status = models.CharField(
        "correo", max_length=10, choices=EmailStatus.choices, default=EmailStatus.NONE
    )
    emailed_at = models.DateTimeField("enviada por correo", null=True, blank=True)

    class Meta:
        verbose_name = "notificación"
        verbose_name_plural = "notificaciones"
        ordering = ["-created_at"]
        default_permissions = ()
        permissions = PERMISSIONS
        constraints = [
            models.UniqueConstraint(
                fields=["recipient", "dedupe_key"],
                condition=~Q(dedupe_key=""),
                name="ops_notif_dedupe_uniq",
            ),
            models.CheckConstraint(
                condition=Q(kind__in=NotificationKind.values), name="ops_notif_kind_valid"
            ),
            models.CheckConstraint(
                condition=Q(severity__in=Severity.values), name="ops_notif_severity_valid"
            ),
            models.CheckConstraint(
                condition=Q(email_status__in=EmailStatus.values), name="ops_notif_email_valid"
            ),
            models.CheckConstraint(
                condition=Q(link="") | Q(link__startswith="/"), name="ops_notif_link_internal"
            ),
        ]
        indexes = [models.Index(fields=["recipient", "read_at"], name="ops_notif_unread_idx")]


class NotificationSubscription(models.Model):
    """Qué recibe un usuario por tipo. Sin fila: en la aplicación sí, por correo no."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="usuario",
        on_delete=models.CASCADE,
        related_name="+",
    )
    kind = models.CharField("tipo", max_length=40, choices=NotificationKind.choices)
    in_app = models.BooleanField("en la aplicación", default=True)
    email = models.BooleanField("por correo", default=False)
    updated_at = models.DateTimeField("modificada", auto_now=True)

    class Meta:
        verbose_name = "suscripción de notificación"
        verbose_name_plural = "suscripciones de notificación"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["user", "kind"], name="ops_sub_user_kind_uniq"),
            models.CheckConstraint(
                condition=Q(kind__in=NotificationKind.values), name="ops_sub_kind_valid"
            ),
        ]


class HealthStatus(models.TextChoices):
    OK = "ok", "Operando"
    DEGRADED = "degraded", "Degradado"
    DOWN = "down", "Caído"


class SystemHealthSnapshot(models.Model):
    id = models.BigAutoField(primary_key=True)
    created_at = models.DateTimeField("tomada", auto_now_add=True, db_index=True)
    status = models.CharField("estado", max_length=10, choices=HealthStatus.choices)
    checks = models.JSONField("comprobaciones")

    class Meta:
        verbose_name = "instantánea de salud"
        verbose_name_plural = "instantáneas de salud"
        ordering = ["-created_at"]
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=HealthStatus.values), name="ops_health_status_valid"
            ),
        ]


class MaintenanceStatus(models.TextChoices):
    SUCCEEDED = "succeeded", "Ejecutada"
    FAILED = "failed", "Fallida"


class MaintenanceAction(models.Model):
    """Una ejecución de mantenimiento: quién, qué, con qué vista previa y qué resultó."""

    entity_type = "maintenance_action"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField("acción", max_length=40)
    company = models.ForeignKey(
        Company,
        verbose_name="empresa",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="ejecutada por",
        on_delete=models.PROTECT,
        related_name="+",
    )
    reason = models.CharField("motivo", max_length=TEXT_MAX)
    params = models.JSONField("parámetros", default=dict)
    preview = models.JSONField("vista previa")
    result = models.JSONField("resultado", default=dict)
    status = models.CharField("estado", max_length=10, choices=MaintenanceStatus.choices)
    correlation_id = models.CharField("correlación", max_length=64, blank=True)
    created_at = models.DateTimeField("ejecutada", auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "acción de mantenimiento"
        verbose_name_plural = "acciones de mantenimiento"
        ordering = ["-created_at"]
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=MaintenanceStatus.values), name="ops_maint_status_valid"
            ),
            models.CheckConstraint(condition=~Q(reason=""), name="ops_maint_reason_required"),
        ]


class JobHeartbeat(models.Model):
    """Última ejecución de un comando periódico (``run_integrations``, ``run_report_jobs``…)."""

    name = models.CharField("comando", max_length=60, primary_key=True)
    last_started_at = models.DateTimeField("último inicio", null=True, blank=True)
    last_finished_at = models.DateTimeField("último fin", null=True, blank=True)
    last_status = models.CharField("último estado", max_length=10, blank=True)
    last_duration_ms = models.PositiveIntegerField("duración (ms)", null=True, blank=True)
    last_summary = models.JSONField("resumen", default=dict, blank=True)

    class Meta:
        verbose_name = "latido de comando"
        verbose_name_plural = "latidos de comandos"
        default_permissions = ()
