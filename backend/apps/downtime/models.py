"""Paros, estados de equipo y calendario productivo (Sprint 10).

- ``DowntimeReason`` es el catálogo de causas de la empresa, de hasta 3 niveles (grupo, causa y
  subcausa). Cada causa es planificada o no planificada y tiene una categoría de pérdida.
- ``EquipmentStateEvent`` es el contrato de estados que enviará HMI Lite o un SCADA existente:
  solo inserción. En este sprint no hay adaptador; ningún proceso de Django lee PLC.
- ``DowntimeEvent`` es un paro de una línea (equipo opcional). Nace de la pausa de una ejecución
  (un disparador de PostgreSQL lo crea y lo cierra), de un registro manual o de un estado
  automático. Clasificar es poner su causa una sola vez; corregir crea un evento nuevo que
  reemplaza al anterior sin reescribirlo.
- ``ProductionCalendar`` es el calendario versionado de la planta sobre sus turnos: descansos
  planificados y excepciones por fecha. Cada cambio sube la versión y las filas guardan en qué
  versión entraron y salieron, así que cualquier versión pasada se puede reconstruir.

Nada de este módulo conecta PLC, OPC UA, Modbus ni SCADA.
"""

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Lower

from apps.assets.models import Equipment, EquipmentType
from apps.common.models import TimestampedModel, UUIDModel
from apps.execution.models import ExecutionReason, ProductionRun, RunPause
from apps.organization.models import Company, Plant, ProductionLine, Shift

CODE_MAX = 40
NAME_MAX = 150
TEXT_MAX = 500
EXTERNAL_ID_MAX = 100
MAX_LEVEL = 3
MAX_BREAK_MINUTES = 480

PERMISSIONS = [
    ("view", "Consultar paros, estados y calendario"),
    ("classify", "Registrar paros manuales y clasificar paros sin causa"),
    ("correct", "Corregir la causa o la duración de un paro (motivo obligatorio)"),
    ("manage_reasons", "Administrar el catálogo de causas de paro de la empresa"),
    ("manage_calendar", "Administrar el calendario productivo de la planta"),
]

CODE_CHECK = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$"


class LossCategory(models.TextChoices):
    BREAKDOWN = "breakdown", "Avería"
    SETUP = "setup", "Cambio o alistamiento"
    MATERIAL = "material", "Falta de material"
    LABOR = "labor", "Falta de personal"
    QUALITY = "quality", "Calidad"
    MINOR_STOP = "minor_stop", "Parada menor"
    OTHER = "other", "Otra"


class MachineState(models.TextChoices):
    RUNNING = "running", "En marcha"
    STOPPED = "stopped", "Detenido"
    IDLE = "idle", "En espera"
    SETUP = "setup", "Alistamiento"
    FAULT = "fault", "Falla"
    UNKNOWN = "unknown", "Desconocido"


# Estados que abren un paro automático sin clasificar.
STOP_STATES = (MachineState.STOPPED, MachineState.FAULT, MachineState.SETUP, MachineState.IDLE)


class StateSource(models.TextChoices):
    HMI_LITE = "hmi_lite", "HMI Lite"
    EXISTING_SCADA = "existing_scada", "SCADA existente"


class DowntimeSource(models.TextChoices):
    RUN_PAUSE = "run_pause", "Pausa de ejecución"
    MANUAL = "manual", "Registro manual"
    AUTOMATIC = "automatic", "Estado automático"


class ExceptionKind(models.TextChoices):
    HOLIDAY = "holiday", "Festivo"
    NO_PRODUCTION = "no_production", "Sin producción"
    EXTRA_SHIFT = "extra_shift", "Turno extra"


def _choices(name: str, field: str, choices: type[models.TextChoices]) -> models.CheckConstraint:
    return models.CheckConstraint(
        condition=Q(**{f"{field}__in": [c.value for c in choices]}), name=name
    )


def _actor(label: str) -> models.ForeignKey:  # type: ignore[type-arg]
    return models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=label,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )


def _fk(model: type[models.Model], label: str, **kwargs: object) -> models.ForeignKey:  # type: ignore[type-arg]
    return models.ForeignKey(  # type: ignore[call-overload]
        model, verbose_name=label, on_delete=models.PROTECT, related_name="+", **kwargs
    )


# --- Causas --------------------------------------------------------------------------------------


class DowntimeReason(UUIDModel, TimestampedModel):
    entity_type = "downtime_reason"

    company = _fk(Company, "empresa")
    parent = models.ForeignKey(
        "self",
        verbose_name="causa padre",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="children",
    )
    level = models.PositiveSmallIntegerField("nivel", default=1, editable=False)
    code = models.CharField("código", max_length=CODE_MAX)
    name = models.CharField("nombre", max_length=NAME_MAX)
    planned = models.BooleanField("planificada", default=False)
    category = models.CharField("categoría", max_length=20, choices=LossCategory.choices)
    equipment_types = models.ManyToManyField(
        EquipmentType, verbose_name="tipos de equipo", blank=True, related_name="+"
    )
    is_active = models.BooleanField("activa", default=True)
    created_by = _actor("creada por")

    class Meta:
        verbose_name = "causa de paro"
        verbose_name_plural = "causas de paro"
        ordering = ["code"]
        default_permissions = ()
        permissions = PERMISSIONS
        constraints = [
            _choices("dtm_reason_category_valid", "category", LossCategory),
            models.UniqueConstraint("company", Lower("code"), name="dtm_reason_code_uniq"),
            models.UniqueConstraint(fields=["id", "company"], name="dtm_reason_id_company_uniq"),
            models.CheckConstraint(
                condition=Q(level__gte=1, level__lte=MAX_LEVEL), name="dtm_reason_level_range"
            ),
            models.CheckConstraint(
                condition=Q(code__regex=CODE_CHECK), name="dtm_reason_code_format"
            ),
        ]


class PauseReasonLink(UUIDModel, TimestampedModel):
    """Enlace de una causa de pausa del Sprint 07 con una causa del catálogo (decisión 2)."""

    entity_type = "pause_reason_link"

    company = _fk(Company, "empresa")
    execution_reason = models.OneToOneField(
        ExecutionReason, verbose_name="causa de pausa", on_delete=models.PROTECT, related_name="+"
    )
    reason = _fk(DowntimeReason, "causa de paro")
    updated_by = _actor("modificado por")

    class Meta:
        verbose_name = "enlace de causa de pausa"
        verbose_name_plural = "enlaces de causas de pausa"
        default_permissions = ()


# --- Estados automáticos (contrato HMI) ----------------------------------------------------------


class EquipmentStateEvent(UUIDModel):
    entity_type = "equipment_state_event"

    company = _fk(Company, "empresa")
    plant = _fk(Plant, "planta")
    line = _fk(ProductionLine, "línea")
    equipment = _fk(Equipment, "equipo", null=True, blank=True)
    state = models.CharField("estado", max_length=20, choices=MachineState.choices)
    source = models.CharField("fuente", max_length=20, choices=StateSource.choices)
    external_id = models.CharField("identificador en la fuente", max_length=EXTERNAL_ID_MAX)
    started_at = models.DateTimeField("inicio")
    ended_at = models.DateTimeField("fin", null=True, blank=True)
    confidence = models.DecimalField("confianza", max_digits=4, decimal_places=3, default=1)
    conflict = models.BooleanField("se solapa con otro estado de la misma fuente", default=False)
    received_at = models.DateTimeField("recibido", auto_now_add=True)

    class Meta:
        verbose_name = "evento de estado de equipo"
        verbose_name_plural = "eventos de estado de equipo"
        ordering = ["line", "started_at"]
        default_permissions = ()
        constraints = [
            _choices("dtm_state_state_valid", "state", MachineState),
            _choices("dtm_state_source_valid", "source", StateSource),
            models.UniqueConstraint(
                fields=["source", "line", "external_id"], name="dtm_state_external_uniq"
            ),
            models.UniqueConstraint(fields=["id", "company"], name="dtm_state_id_company_uniq"),
            models.CheckConstraint(
                condition=Q(ended_at__isnull=True) | Q(ended_at__gt=F("started_at")),
                name="dtm_state_range",
            ),
            models.CheckConstraint(
                condition=Q(confidence__gte=0, confidence__lte=1), name="dtm_state_confidence"
            ),
        ]
        indexes = [models.Index(fields=["line", "started_at"], name="dtm_state_line_idx")]


# --- Paros ---------------------------------------------------------------------------------------


class DowntimeEvent(UUIDModel):
    entity_type = "downtime_event"

    company = _fk(Company, "empresa")
    plant = _fk(Plant, "planta")
    line = _fk(ProductionLine, "línea")
    equipment = _fk(Equipment, "equipo", null=True, blank=True)
    run = _fk(ProductionRun, "ejecución", null=True, blank=True)
    pause = models.OneToOneField(
        RunPause,
        verbose_name="pausa",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    state_event = models.OneToOneField(
        EquipmentStateEvent,
        verbose_name="estado automático",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    source = models.CharField("fuente", max_length=20, choices=DowntimeSource.choices)
    reason = _fk(DowntimeReason, "causa", null=True, blank=True)
    started_at = models.DateTimeField("inicio")
    ended_at = models.DateTimeField("fin", null=True, blank=True)
    comment = models.CharField("comentario", max_length=TEXT_MAX, blank=True)
    corrects = models.ForeignKey(
        "self",
        verbose_name="corrige a",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    correction_reason = models.CharField("motivo de la corrección", max_length=TEXT_MAX, blank=True)
    superseded_by = models.OneToOneField(
        "self",
        verbose_name="reemplazado por",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    classified_by = _actor("clasificado por")
    classified_at = models.DateTimeField("clasificado", null=True, blank=True)
    created_by = _actor("registrado por")
    created_at = models.DateTimeField("registrado", auto_now_add=True)

    class Meta:
        verbose_name = "paro"
        verbose_name_plural = "paros"
        ordering = ["line", "started_at"]
        default_permissions = ()
        constraints = [
            _choices("dtm_event_source_valid", "source", DowntimeSource),
            models.UniqueConstraint(fields=["id", "company"], name="dtm_event_id_company_uniq"),
            models.CheckConstraint(
                condition=Q(ended_at__isnull=True) | Q(ended_at__gte=F("started_at")),
                name="dtm_event_range",
            ),
            models.CheckConstraint(
                condition=(Q(corrects__isnull=True) & Q(correction_reason=""))
                | (
                    Q(corrects__isnull=False) & ~Q(correction_reason="") & Q(ended_at__isnull=False)
                ),
                name="dtm_event_correction",
            ),
            models.CheckConstraint(
                condition=Q(source="run_pause", run__isnull=False) | ~Q(source="run_pause"),
                name="dtm_event_pause_run",
            ),
            models.CheckConstraint(
                condition=(Q(classified_at__isnull=True) | Q(reason__isnull=False)),
                name="dtm_event_classified_reason",
            ),
        ]
        indexes = [
            models.Index(fields=["line", "started_at"], name="dtm_event_line_idx"),
            models.Index(
                fields=["plant", "started_at"],
                condition=Q(superseded_by__isnull=True, reason__isnull=True),
                name="dtm_event_inbox_idx",
            ),
        ]


# --- Calendario ----------------------------------------------------------------------------------


class ProductionCalendar(UUIDModel, TimestampedModel):
    entity_type = "production_calendar"

    company = _fk(Company, "empresa")
    plant = models.OneToOneField(
        Plant, verbose_name="planta", on_delete=models.PROTECT, related_name="+"
    )
    version = models.PositiveIntegerField("versión", default=1)
    updated_by = _actor("modificado por")

    class Meta:
        verbose_name = "calendario productivo"
        verbose_name_plural = "calendarios productivos"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["id", "company"], name="dtm_cal_id_company_uniq"),
            models.CheckConstraint(condition=Q(version__gte=1), name="dtm_cal_version_pos"),
        ]


class ShiftBreak(UUIDModel):
    """Descanso planificado dentro de un turno (hora local de inicio y minutos)."""

    entity_type = "shift_break"

    company = _fk(Company, "empresa")
    calendar = models.ForeignKey(
        ProductionCalendar,
        verbose_name="calendario",
        on_delete=models.PROTECT,
        related_name="breaks",
    )
    shift = _fk(Shift, "turno")
    name = models.CharField("nombre", max_length=NAME_MAX)
    start_time = models.TimeField("hora de inicio")
    minutes = models.PositiveSmallIntegerField("minutos")
    added_in = models.PositiveIntegerField("agregado en la versión")
    removed_in = models.PositiveIntegerField("retirado en la versión", null=True, blank=True)
    created_by = _actor("creado por")
    created_at = models.DateTimeField("creado", auto_now_add=True)

    class Meta:
        verbose_name = "descanso planificado"
        verbose_name_plural = "descansos planificados"
        ordering = ["shift", "start_time"]
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=Q(minutes__gte=1, minutes__lte=MAX_BREAK_MINUTES),
                name="dtm_break_minutes",
            ),
            models.CheckConstraint(
                condition=Q(removed_in__isnull=True) | Q(removed_in__gt=F("added_in")),
                name="dtm_break_versions",
            ),
        ]


class CalendarException(UUIDModel):
    """Festivo, día (o turno) sin producción, o turno extra en una fecha local."""

    entity_type = "calendar_exception"

    company = _fk(Company, "empresa")
    calendar = models.ForeignKey(
        ProductionCalendar,
        verbose_name="calendario",
        on_delete=models.PROTECT,
        related_name="exceptions",
    )
    date = models.DateField("fecha")
    kind = models.CharField("tipo", max_length=20, choices=ExceptionKind.choices)
    shift = _fk(Shift, "turno", null=True, blank=True)
    start_time = models.TimeField("hora de inicio", null=True, blank=True)
    end_time = models.TimeField("hora de fin", null=True, blank=True)
    name = models.CharField("descripción", max_length=NAME_MAX)
    added_in = models.PositiveIntegerField("agregada en la versión")
    removed_in = models.PositiveIntegerField("retirada en la versión", null=True, blank=True)
    created_by = _actor("creada por")
    created_at = models.DateTimeField("creada", auto_now_add=True)

    class Meta:
        verbose_name = "excepción de calendario"
        verbose_name_plural = "excepciones de calendario"
        ordering = ["date", "start_time"]
        default_permissions = ()
        constraints = [
            _choices("dtm_exc_kind_valid", "kind", ExceptionKind),
            models.CheckConstraint(
                condition=(
                    Q(kind="extra_shift", shift__isnull=True)
                    & Q(start_time__isnull=False, end_time__isnull=False)
                    & ~Q(start_time=F("end_time"))
                )
                | (
                    Q(
                        kind="holiday",
                        shift__isnull=True,
                        start_time__isnull=True,
                        end_time__isnull=True,
                    )
                )
                | (Q(kind="no_production", start_time__isnull=True, end_time__isnull=True)),
                name="dtm_exc_shape",
            ),
            models.CheckConstraint(
                condition=Q(removed_in__isnull=True) | Q(removed_in__gt=F("added_in")),
                name="dtm_exc_versions",
            ),
        ]
        indexes = [models.Index(fields=["calendar", "date"], name="dtm_exc_date_idx")]
