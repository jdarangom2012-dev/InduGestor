"""Piloto, incidencias y aceptación de la liberación (Sprint 17, decisiones 5, 6 y 10).

- **Escenario**: catálogo del sistema por rol y módulo, con pasos y resultado esperado
  (``manage.py seed_pilot_scenarios``). Describe funciones existentes; no crea reglas.
- **Ronda de piloto**: una planta prueba una versión. Los resultados se registran por escenario
  (aprobado, fallido o bloqueado, con evidencia); vale el último de cada escenario.
- **Incidencia**: severidad S1 a S4, componente, línea de tiempo de solo inserción y
  resolución.
- **Problema conocido**: lo que se libera sabiendo que existe, con su alternativa.
- **Acta de aceptación**: go, no-go o aplazar, con el resumen del momento. Inmutable; solo el
  administrador corporativo (``pilot.approve``, alcance de empresa) la firma.

Reglas en PostgreSQL además de los servicios (migración 0002).
"""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.organization.models import Company, Plant

PERMISSIONS = [
    ("record", "Registrar resultados del piloto e incidencias"),
    ("approve", "Firmar el acta de go/no-go (alcance de empresa)"),
]
TEXT_MAX = 2000
SHORT_MAX = 200


class Component(models.TextChoices):
    ACCESS = "access", "Acceso y seguridad"
    ORGANIZATION = "organization", "Organización y usuarios"
    CATALOG = "catalog", "Catálogo"
    ASSETS = "assets", "Activos y líneas"
    RECIPES = "recipes", "Recetas"
    ORDERS = "orders", "Órdenes e importación"
    EXECUTION = "execution", "Ejecución"
    INVENTORY = "inventory", "Inventario y trazabilidad"
    QUALITY = "quality", "Calidad"
    DOWNTIME = "downtime", "Paros y OEE"
    EDGE = "edge", "HMI Lite y edge"
    INTEGRATIONS = "integrations", "Integraciones"
    REPORTING = "reporting", "Tableros y reportes"
    OPERATIONS = "operations", "Operación e instalación"


class PilotScenario(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField("código", max_length=20, unique=True)
    role = models.CharField("rol", max_length=80)
    component = models.CharField("componente", max_length=20, choices=Component.choices)
    title = models.CharField("título", max_length=SHORT_MAX)
    steps = models.JSONField("pasos")
    expected = models.CharField("resultado esperado", max_length=TEXT_MAX)
    position = models.PositiveIntegerField("orden", default=0)
    active = models.BooleanField("activo", default=True)

    class Meta:
        verbose_name = "escenario de piloto"
        verbose_name_plural = "escenarios de piloto"
        ordering = ["position", "code"]
        default_permissions = ()
        permissions = PERMISSIONS
        constraints = [
            models.CheckConstraint(
                condition=Q(component__in=Component.values), name="pilot_scenario_component"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.code} {self.title}"


class RunStatus(models.TextChoices):
    OPEN = "open", "En curso"
    ACCEPTED = "accepted", "Aceptada (go)"


class PilotRun(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(
        Company, verbose_name="empresa", on_delete=models.PROTECT, related_name="+"
    )
    plant = models.ForeignKey(
        Plant, verbose_name="planta", on_delete=models.PROTECT, related_name="+"
    )
    name = models.CharField("nombre", max_length=120)
    version = models.CharField("versión probada", max_length=40)
    segment = models.CharField("segmento", max_length=80, blank=True)
    status = models.CharField(
        "estado", max_length=10, choices=RunStatus.choices, default=RunStatus.OPEN
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="creada por",
        on_delete=models.PROTECT,
        related_name="+",
    )
    created_at = models.DateTimeField("creada", auto_now_add=True)

    class Meta:
        verbose_name = "ronda de piloto"
        verbose_name_plural = "rondas de piloto"
        ordering = ["-created_at"]
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=RunStatus.values), name="pilot_run_status"
            ),
            models.UniqueConstraint(fields=["plant", "name"], name="pilot_run_plant_name_uniq"),
        ]


class ResultStatus(models.TextChoices):
    PASSED = "passed", "Aprobado"
    FAILED = "failed", "Fallido"
    BLOCKED = "blocked", "Bloqueado"


class PilotResult(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    run = models.ForeignKey(
        PilotRun, verbose_name="ronda", on_delete=models.PROTECT, related_name="results"
    )
    scenario = models.ForeignKey(
        PilotScenario, verbose_name="escenario", on_delete=models.PROTECT, related_name="+"
    )
    status = models.CharField("resultado", max_length=10, choices=ResultStatus.choices)
    evidence = models.CharField("evidencia", max_length=TEXT_MAX, blank=True)
    notes = models.CharField("observaciones", max_length=TEXT_MAX, blank=True)
    incident = models.ForeignKey(
        "Incident",
        verbose_name="incidencia",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="registrado por",
        on_delete=models.PROTECT,
        related_name="+",
    )
    created_at = models.DateTimeField("registrado", auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "resultado de piloto"
        verbose_name_plural = "resultados de piloto"
        ordering = ["-created_at"]
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=ResultStatus.values), name="pilot_result_status"
            ),
            models.CheckConstraint(
                condition=Q(status="passed") | ~Q(notes=""), name="pilot_result_notes_required"
            ),
            models.CheckConstraint(condition=~Q(evidence=""), name="pilot_result_evidence"),
        ]


class Severity(models.TextChoices):
    S1 = "S1", "S1 · Crítica (detiene la operación)"
    S2 = "S2", "S2 · Alta (sin alternativa)"
    S3 = "S3", "S3 · Media (con alternativa)"
    S4 = "S4", "S4 · Baja (cosmética)"


class IncidentStatus(models.TextChoices):
    OPEN = "open", "Abierta"
    IN_PROGRESS = "in_progress", "En atención"
    RESOLVED = "resolved", "Resuelta"


BLOCKING_SEVERITIES = (Severity.S1, Severity.S2)


class Incident(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    run = models.ForeignKey(
        PilotRun, verbose_name="ronda", on_delete=models.PROTECT, related_name="incidents"
    )
    number = models.PositiveIntegerField("número")
    severity = models.CharField("severidad", max_length=2, choices=Severity.choices)
    component = models.CharField("componente", max_length=20, choices=Component.choices)
    title = models.CharField("título", max_length=SHORT_MAX)
    description = models.CharField("descripción", max_length=TEXT_MAX)
    status = models.CharField(
        "estado", max_length=12, choices=IncidentStatus.choices, default=IncidentStatus.OPEN
    )
    resolution = models.CharField("resolución", max_length=TEXT_MAX, blank=True)
    opened_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="abierta por",
        on_delete=models.PROTECT,
        related_name="+",
    )
    opened_at = models.DateTimeField("abierta", auto_now_add=True)
    resolved_at = models.DateTimeField("resuelta", null=True, blank=True)

    class Meta:
        verbose_name = "incidencia"
        verbose_name_plural = "incidencias"
        ordering = ["-opened_at"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["run", "number"], name="pilot_incident_number_uniq"),
            models.CheckConstraint(
                condition=Q(severity__in=Severity.values), name="pilot_incident_severity"
            ),
            models.CheckConstraint(
                condition=Q(component__in=Component.values), name="pilot_incident_component"
            ),
            models.CheckConstraint(
                condition=Q(status__in=IncidentStatus.values), name="pilot_incident_status"
            ),
            models.CheckConstraint(
                condition=(Q(status="resolved", resolved_at__isnull=False) & ~Q(resolution=""))
                | (~Q(status="resolved") & Q(resolved_at__isnull=True)),
                name="pilot_incident_resolution",
            ),
        ]

    @property
    def code(self) -> str:
        return f"INC-{self.number:04d}"


class EventKind(models.TextChoices):
    OPENED = "opened", "Abierta"
    NOTE = "note", "Nota"
    STATUS = "status", "Cambio de estado"
    SEVERITY = "severity", "Cambio de severidad"
    RESOLVED = "resolved", "Resuelta"
    REOPENED = "reopened", "Reabierta"


class IncidentEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    incident = models.ForeignKey(
        Incident, verbose_name="incidencia", on_delete=models.PROTECT, related_name="events"
    )
    kind = models.CharField("tipo", max_length=10, choices=EventKind.choices)
    text = models.CharField("texto", max_length=TEXT_MAX, blank=True)
    data = models.JSONField("datos", default=dict)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="por", on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField("fecha", auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "evento de incidencia"
        verbose_name_plural = "eventos de incidencia"
        ordering = ["created_at"]
        default_permissions = ()
        constraints = [
            models.CheckConstraint(condition=Q(kind__in=EventKind.values), name="pilot_event_kind"),
        ]


class KnownIssueStatus(models.TextChoices):
    OPEN = "open", "Vigente"
    FIXED = "fixed", "Corregido"


class KnownIssue(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    number = models.PositiveIntegerField("número", unique=True)
    title = models.CharField("título", max_length=SHORT_MAX)
    description = models.CharField("descripción", max_length=TEXT_MAX)
    workaround = models.CharField("alternativa", max_length=TEXT_MAX, blank=True)
    severity = models.CharField("severidad", max_length=2, choices=Severity.choices)
    component = models.CharField("componente", max_length=20, choices=Component.choices)
    status = models.CharField(
        "estado", max_length=10, choices=KnownIssueStatus.choices, default=KnownIssueStatus.OPEN
    )
    fixed_in = models.CharField("corregido en", max_length=40, blank=True)
    incident = models.ForeignKey(
        Incident,
        verbose_name="incidencia",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="registrado por",
        on_delete=models.PROTECT,
        related_name="+",
    )
    created_at = models.DateTimeField("registrado", auto_now_add=True)
    updated_at = models.DateTimeField("actualizado", auto_now=True)

    class Meta:
        verbose_name = "problema conocido"
        verbose_name_plural = "problemas conocidos"
        ordering = ["-number"]
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=Q(severity__in=Severity.values), name="pilot_known_severity"
            ),
            models.CheckConstraint(
                condition=Q(component__in=Component.values), name="pilot_known_component"
            ),
            models.CheckConstraint(
                condition=Q(status__in=KnownIssueStatus.values), name="pilot_known_status"
            ),
            models.CheckConstraint(
                condition=Q(status="open") | ~Q(fixed_in=""), name="pilot_known_fixed_in"
            ),
        ]

    @property
    def code(self) -> str:
        return f"PC-{self.number:03d}"


class Decision(models.TextChoices):
    GO = "go", "Go (liberar)"
    NO_GO = "no_go", "No-go (no liberar)"
    POSTPONE = "postpone", "Aplazar"


class AcceptanceRecord(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    run = models.ForeignKey(
        PilotRun, verbose_name="ronda", on_delete=models.PROTECT, related_name="acceptances"
    )
    decision = models.CharField("decisión", max_length=10, choices=Decision.choices)
    reason = models.CharField("motivo", max_length=TEXT_MAX)
    conditions = models.CharField("condiciones y plan de soporte", max_length=TEXT_MAX, blank=True)
    summary = models.JSONField("resumen al firmar")
    version = models.CharField("versión", max_length=40)
    manifest = models.ForeignKey(
        "release.ReleaseManifest",
        verbose_name="manifiesto",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="firmada por",
        on_delete=models.PROTECT,
        related_name="+",
    )
    created_at = models.DateTimeField("firmada", auto_now_add=True)

    class Meta:
        verbose_name = "acta de aceptación"
        verbose_name_plural = "actas de aceptación"
        ordering = ["-created_at"]
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=Q(decision__in=Decision.values), name="pilot_acceptance_decision"
            ),
            models.CheckConstraint(condition=~Q(reason=""), name="pilot_acceptance_reason"),
        ]
