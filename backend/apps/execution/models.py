"""Ejecución manual de órdenes, lotes y terminal de planta (Sprint 07).

Solo existe el modo ``manual_terminal``: el operador declara en InduGestor lo ocurrido en planta.
Nada de este módulo escribe tags, direcciones, registros ni comandos en un PLC, y nada cambia la
bandeja de salida del Sprint 06.

- ``ProductionRun`` es una ejecución real de una orden y corresponde a exactamente un ``Batch``
  (el lote, unidad de trazabilidad). El bache o cochada es un ciclo del equipo dentro de la
  ejecución (``cycle_no``) y solo existe en líneas configuradas ``cycles`` (ADR-0005).
- Declaraciones, eventos, pausas cerradas y asignaciones de operadores son históricos: una
  corrección agrega un registro compensatorio, nunca reescribe el original.

Reglas que garantiza PostgreSQL además de los servicios (migración 0002): FK compuestas de
empresa y planta, transiciones de la ejecución, snapshots inmutables, una ejecución abierta por
línea y por orden, una pausa abierta por ejecución, registros de solo inserción, ``cycle_no``
dentro de ``planned_cycles`` en líneas por baches, y destinos de ejecución bloqueados con una
ejecución abierta en la línea.
"""

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Lower

from apps.assets.models import Equipment
from apps.catalog.models import Product, UnitOfMeasure
from apps.common.models import TimestampedModel, UUIDModel
from apps.orders.models import ProductionOrder
from apps.organization.models import Area, Company, Plant, ProductionLine, Shift
from apps.recipes.models import RecipeVersion

QTY_DIGITS = 24
QTY_PLACES = 6
PCT_DIGITS = 7
PCT_PLACES = 4
TEXT_MAX = 500
CODE_MAX = 40
BATCH_CODE_MAX = 60
PREFIX_MAX = 20
PADDING_MAX = 12
PAYLOAD_SCHEMA = 1
IDEMPOTENCY_HOURS = 24

PERMISSIONS = [
    ("operate_line", "Operar la terminal de su planta (ejecuciones asignadas)"),
    ("supervise", "Supervisar ejecuciones: cierre corto, turno explícito y relevo"),
    ("correct_declaration", "Corregir declaraciones con movimientos compensatorios"),
    ("abort", "Abortar ejecuciones"),
    ("view_timeline", "Consultar ejecuciones, lotes y su línea de tiempo"),
    ("manage_reasons", "Administrar causas de ejecución corporativas"),
    ("assign_operators", "Asignar y retirar operadores de una ejecución"),
    ("manage_policy", "Administrar la política de ejecución de la empresa"),
]


class OwnerMode(models.TextChoices):
    MANUAL_TERMINAL = "manual_terminal", "Terminal manual"
    EXISTING_SCADA = "existing_scada", "SCADA existente"
    HMI_LITE = "hmi_lite", "HMI Lite"


class LineMode(models.TextChoices):
    CONTINUOUS = "continuous", "Continuo"
    CYCLES = "cycles", "Por baches"


class RunStatus(models.TextChoices):
    RUNNING = "running", "En curso"
    PAUSED = "paused", "En pausa"
    COMPLETED = "completed", "Terminada"
    ABORTED = "aborted", "Abortada"


OPEN_RUN = (RunStatus.RUNNING, RunStatus.PAUSED)


class ReasonCategory(models.TextChoices):
    PAUSE = "pause", "Pausa"
    REJECT = "reject", "Rechazo"
    REWORK = "rework", "Reproceso"
    ABORT = "abort", "Aborto"
    CORRECTION = "correction", "Corrección"


class QualityStatus(models.TextChoices):
    PENDING = "pending", "Pendiente"
    RELEASED = "released", "Liberado"
    BLOCKED = "blocked", "Bloqueado"
    CONDITIONALLY_RELEASED = "conditionally_released", "Liberado con condición"


class DeclarationKind(models.TextChoices):
    NORMAL = "normal", "Declaración"
    CORRECTION = "correction", "Corrección"


class OperatorRole(models.TextChoices):
    OPERATOR = "operator", "Operador"


class SequenceReset(models.TextChoices):
    NEVER = "never", "Nunca"
    YEARLY = "yearly", "Anual"


class EventType(models.TextChoices):
    RUN_STARTED = "run_started", "Ejecución iniciada"
    RUN_PAUSED = "run_paused", "Ejecución pausada"
    RUN_RESUMED = "run_resumed", "Ejecución reanudada"
    QUANTITY_DECLARED = "quantity_declared", "Cantidades declaradas"
    DECLARATION_CORRECTED = "declaration_corrected", "Declaración corregida"
    OPERATOR_ASSIGNED = "operator_assigned", "Operador asignado"
    OPERATOR_RELEASED = "operator_released", "Operador retirado"
    SHIFT_CHANGED = "shift_changed", "Cambio de turno detectado"
    HANDOVER_COMPLETED = "handover_completed", "Relevo confirmado"
    RUN_COMPLETED = "run_completed", "Ejecución terminada"
    RUN_ABORTED = "run_aborted", "Ejecución abortada"


def _choices(name: str, field: str, choices: type[models.TextChoices]) -> models.CheckConstraint:
    return models.CheckConstraint(
        condition=Q(**{f"{field}__in": [c.value for c in choices]}), name=name
    )


def _actor(label: str, **kwargs: object) -> models.ForeignKey:  # type: ignore[type-arg]
    options: dict[str, object] = {"null": True, "blank": True}
    options.update(kwargs)
    return models.ForeignKey(  # type: ignore[call-overload]
        settings.AUTH_USER_MODEL,
        verbose_name=label,
        on_delete=models.PROTECT,
        related_name="+",
        **options,
    )


def _qty(label: str, **kwargs: object) -> models.DecimalField:  # type: ignore[type-arg]
    return models.DecimalField(label, max_digits=QTY_DIGITS, decimal_places=QTY_PLACES, **kwargs)  # type: ignore[arg-type]


def _pct(label: str) -> models.DecimalField:  # type: ignore[type-arg]
    return models.DecimalField(label, max_digits=PCT_DIGITS, decimal_places=PCT_PLACES, default=0)


def _fk(model: type[models.Model], label: str, **kwargs: object) -> models.ForeignKey:  # type: ignore[type-arg]
    return models.ForeignKey(  # type: ignore[call-overload]
        model, verbose_name=label, on_delete=models.PROTECT, related_name="+", **kwargs
    )


# --- Configuración ------------------------------------------------------------------------------


class ExecutionReason(UUIDModel, TimestampedModel):
    """Causa corporativa de pausa, rechazo, reproceso, aborto o corrección."""

    entity_type = "execution_reason"

    company = _fk(Company, "empresa")
    category = models.CharField("categoría", max_length=20, choices=ReasonCategory.choices)
    code = models.CharField("código", max_length=CODE_MAX)
    name = models.CharField("nombre", max_length=150)
    requires_comment = models.BooleanField("exige comentario", default=False)
    is_active = models.BooleanField("activa", default=True)
    created_by = _actor("creada por")
    updated_by = _actor("modificada por")

    class Meta:
        verbose_name = "causa de ejecución"
        verbose_name_plural = "causas de ejecución"
        ordering = ["category", "code"]
        default_permissions = ()
        permissions = PERMISSIONS
        constraints = [
            models.UniqueConstraint(
                "company", "category", Lower("code"), name="exe_reason_code_uniq"
            ),
            models.UniqueConstraint(fields=["id", "company"], name="exe_reason_id_company_uniq"),
            models.CheckConstraint(
                condition=Q(code__regex=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$"),
                name="exe_reason_code_valid",
            ),
            models.CheckConstraint(condition=~Q(name=""), name="exe_reason_name_required"),
            _choices("exe_reason_category_valid", "category", ReasonCategory),
        ]


class ExecutionPolicy(UUIDModel, TimestampedModel):
    """Tolerancias de cierre y código externo de lote por empresa (porcentajes de lo asignado)."""

    entity_type = "execution_policy"

    company = models.OneToOneField(
        Company, verbose_name="empresa", on_delete=models.PROTECT, related_name="+"
    )
    short_close_tolerance = _pct("tolerancia de cierre corto (%)")
    overproduction_tolerance = _pct("tolerancia de sobreproducción (%)")
    allow_external_batch_code = models.BooleanField("admite código de lote externo", default=False)
    updated_by = _actor("modificada por")

    class Meta:
        verbose_name = "política de ejecución"
        verbose_name_plural = "políticas de ejecución"
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=Q(short_close_tolerance__gte=0, short_close_tolerance__lte=100),
                name="exe_policy_short_range",
            ),
            models.CheckConstraint(
                condition=Q(overproduction_tolerance__gte=0, overproduction_tolerance__lte=100),
                name="exe_policy_over_range",
            ),
        ]


class BatchNumberSequence(UUIDModel, TimestampedModel):
    """Consecutivo de lotes de una planta. Se crea con ``LOT-`` y relleno 5 al primer uso."""

    entity_type = "batch_sequence"

    company = _fk(Company, "empresa")
    plant = models.OneToOneField(
        Plant, verbose_name="planta", on_delete=models.PROTECT, related_name="+"
    )
    prefix = models.CharField("prefijo", max_length=PREFIX_MAX, default="LOT-")
    padding = models.PositiveSmallIntegerField("relleno", default=5)
    next_value = models.PositiveBigIntegerField("siguiente valor", default=1)
    reset = models.CharField(
        "reinicio", max_length=10, choices=SequenceReset.choices, default=SequenceReset.NEVER
    )
    period_year = models.PositiveSmallIntegerField("año en curso", null=True, blank=True)
    issued_count = models.PositiveBigIntegerField("números emitidos", default=0)
    updated_by = _actor("modificada por")

    class Meta:
        verbose_name = "secuencia de lotes"
        verbose_name_plural = "secuencias de lotes"
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=Q(prefix__regex=r"^[A-Z0-9][A-Z0-9_-]{0,19}$"),
                name="exe_seq_prefix_valid",
            ),
            models.CheckConstraint(
                condition=Q(padding__gte=1, padding__lte=PADDING_MAX), name="exe_seq_padding_range"
            ),
            models.CheckConstraint(condition=Q(next_value__gte=1), name="exe_seq_next_positive"),
            models.CheckConstraint(
                condition=Q(reset="never", period_year__isnull=True)
                | Q(reset="yearly", period_year__isnull=False),
                name="exe_seq_reset_year",
            ),
            _choices("exe_seq_reset_valid", "reset", SequenceReset),
        ]

    def format(self, value: int, year: int | None = None) -> str:
        number = str(value).zfill(self.padding)
        if self.reset == SequenceReset.YEARLY:
            return f"{self.prefix}{year or self.period_year}-{number}"
        return f"{self.prefix}{number}"


class LineExecutionConfig(UUIDModel, TimestampedModel):
    """Modo de ejecución de una línea (ampliación del Sprint 04, ADR-0005).

    Sin configuración la línea es ``continuous``. Una línea ``cycles`` nombra el equipo principal
    cuya capacidad por ciclo calcula los baches planeados.
    """

    entity_type = "line_execution_config"

    company = _fk(Company, "empresa")
    plant = _fk(Plant, "planta")
    line = models.OneToOneField(
        ProductionLine, verbose_name="línea", on_delete=models.PROTECT, related_name="+"
    )
    mode = models.CharField(
        "modo", max_length=20, choices=LineMode.choices, default=LineMode.CONTINUOUS
    )
    cycle_equipment = _fk(Equipment, "equipo principal", null=True, blank=True)
    updated_by = _actor("modificada por")

    class Meta:
        verbose_name = "modo de ejecución de línea"
        verbose_name_plural = "modos de ejecución de línea"
        default_permissions = ()
        constraints = [
            _choices("exe_linecfg_mode_valid", "mode", LineMode),
            models.CheckConstraint(
                condition=Q(mode="continuous") | Q(cycle_equipment__isnull=False),
                name="exe_linecfg_cycles_equipment",
            ),
        ]


# --- Lote y ejecución -----------------------------------------------------------------------------


class Batch(UUIDModel, TimestampedModel):
    """Lote producido por una ejecución. La calidad inicial es ``pending`` (se decide en S09)."""

    entity_type = "batch"

    company = _fk(Company, "empresa")
    plant = _fk(Plant, "planta")
    code = models.CharField("código", max_length=BATCH_CODE_MAX)
    external_code = models.BooleanField("código externo", default=False)
    product = _fk(Product, "producto")
    recipe_version = _fk(RecipeVersion, "versión de receta")
    recipe_hash = models.CharField("hash de la receta", max_length=64, blank=True)
    manufacturing_date = models.DateField("fecha de fabricación")
    manufacturing_date_reason = models.CharField(
        "motivo de corrección de fecha", max_length=TEXT_MAX, blank=True
    )
    expiry_date = models.DateField("fecha de vencimiento", null=True, blank=True)
    quality_status = models.CharField(
        "estado de calidad",
        max_length=30,
        choices=QualityStatus.choices,
        default=QualityStatus.PENDING,
    )
    created_by = _actor("creado por")

    class Meta:
        verbose_name = "lote"
        verbose_name_plural = "lotes"
        ordering = ["-created_at"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint("company", "plant", Lower("code"), name="exe_batch_code_uniq"),
            models.UniqueConstraint(fields=["id", "company"], name="exe_batch_id_company_uniq"),
            models.CheckConstraint(
                condition=Q(code__regex=r"^[A-Za-z0-9][A-Za-z0-9_./-]{0,59}$"),
                name="exe_batch_code_valid",
            ),
            models.CheckConstraint(
                condition=Q(expiry_date__isnull=True) | Q(expiry_date__gte=F("manufacturing_date")),
                name="exe_batch_expiry_after",
            ),
            _choices("exe_batch_quality_valid", "quality_status", QualityStatus),
        ]
        indexes = [models.Index(fields=["plant", "created_at"], name="exe_batch_plant_idx")]


class ProductionRun(UUIDModel, TimestampedModel):
    """Ejecución real de una orden en una línea. Nace ``running``; ``completed``/``aborted`` son
    finales. Los campos de snapshot no cambian después del inicio."""

    entity_type = "production_run"

    company = _fk(Company, "empresa")
    plant = _fk(Plant, "planta")
    area = _fk(Area, "área")
    line = _fk(ProductionLine, "línea")
    order = models.ForeignKey(
        ProductionOrder, verbose_name="orden", on_delete=models.PROTECT, related_name="runs"
    )
    batch = models.OneToOneField(
        Batch, verbose_name="lote", on_delete=models.PROTECT, related_name="run"
    )
    run_no = models.PositiveIntegerField("número de ejecución de la orden")
    status = models.CharField(
        "estado", max_length=20, choices=RunStatus.choices, default=RunStatus.RUNNING
    )
    owner_mode = models.CharField(
        "propietario de ejecución",
        max_length=20,
        choices=OwnerMode.choices,
        default=OwnerMode.MANUAL_TERMINAL,
    )
    line_mode = models.CharField(
        "modo de línea", max_length=20, choices=LineMode.choices, default=LineMode.CONTINUOUS
    )
    cycle_capacity = _qty("capacidad por ciclo (unidad de la orden)", null=True, blank=True)
    planned_cycles = models.PositiveIntegerField("baches planeados", null=True, blank=True)
    product = _fk(Product, "producto")
    recipe_version = _fk(RecipeVersion, "versión de receta")
    assigned_quantity = _qty("cantidad asignada")
    uom = _fk(UnitOfMeasure, "unidad")
    shift = _fk(Shift, "turno de inicio")
    shift_date = models.DateField("fecha del turno de inicio")
    shift_explicit_reason = models.CharField(
        "motivo del turno elegido", max_length=TEXT_MAX, blank=True
    )
    timezone = models.CharField("zona horaria de la planta", max_length=64)
    snapshot = models.JSONField("snapshot de inicio")
    current_shift = _fk(Shift, "turno vigente")
    current_shift_date = models.DateField("fecha del turno vigente")
    handover_pending = models.BooleanField("relevo pendiente", default=False)
    good_quantity = _qty("buena neta", default=0)
    rejected_quantity = _qty("rechazo neto", default=0)
    rework_quantity = _qty("reproceso neto", default=0)
    next_event_seq = models.PositiveIntegerField("siguiente secuencia de evento", default=1)
    started_at = models.DateTimeField("inicio")
    started_by = _actor("iniciada por", null=False, blank=False)
    ended_at = models.DateTimeField("fin", null=True, blank=True)
    ended_by = _actor("terminada por")
    short_closed = models.BooleanField("cierre corto", default=False)
    deviation = models.BooleanField("cierre con desviación", default=False)
    end_reason = models.ForeignKey(
        ExecutionReason,
        verbose_name="causa de aborto",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    end_comment = models.CharField("comentario de cierre", max_length=TEXT_MAX, blank=True)

    class Meta:
        verbose_name = "ejecución de producción"
        verbose_name_plural = "ejecuciones de producción"
        ordering = ["-started_at"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["id", "company"], name="exe_run_id_company_uniq"),
            models.UniqueConstraint(fields=["order", "run_no"], name="exe_run_no_uniq"),
            models.UniqueConstraint(
                fields=["line"], condition=Q(status__in=OPEN_RUN), name="exe_run_one_open_line"
            ),
            models.UniqueConstraint(
                fields=["order"], condition=Q(status__in=OPEN_RUN), name="exe_run_one_open_order"
            ),
            _choices("exe_run_status_valid", "status", RunStatus),
            _choices("exe_run_owner_valid", "owner_mode", OwnerMode),
            _choices("exe_run_line_mode_valid", "line_mode", LineMode),
            models.CheckConstraint(
                condition=Q(owner_mode="manual_terminal"), name="exe_run_manual_only"
            ),
            models.CheckConstraint(
                condition=Q(assigned_quantity__gt=0), name="exe_run_qty_positive"
            ),
            models.CheckConstraint(
                condition=Q(good_quantity__gte=0, rejected_quantity__gte=0, rework_quantity__gte=0),
                name="exe_run_totals_nonneg",
            ),
            models.CheckConstraint(
                condition=Q(line_mode="continuous", planned_cycles__isnull=True)
                | Q(line_mode="cycles", planned_cycles__gte=1, cycle_capacity__gt=0),
                name="exe_run_cycles_consistent",
            ),
            models.CheckConstraint(
                condition=Q(status__in=OPEN_RUN, ended_at__isnull=True)
                | Q(status__in=["completed", "aborted"], ended_at__isnull=False),
                name="exe_run_end_consistent",
            ),
            models.CheckConstraint(
                condition=~Q(status="aborted") | Q(end_reason__isnull=False),
                name="exe_run_abort_reason",
            ),
        ]
        indexes = [
            models.Index(fields=["line", "status"], name="exe_run_line_idx"),
            models.Index(fields=["plant", "started_at"], name="exe_run_plant_idx"),
        ]


class RunOperatorAssignment(UUIDModel):
    """Operador asignado a una ejecución con vigencia. Retirar cierra la vigencia; nunca borra."""

    company = _fk(Company, "empresa")
    run = models.ForeignKey(
        ProductionRun, verbose_name="ejecución", on_delete=models.PROTECT, related_name="operators"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="operador",
        on_delete=models.PROTECT,
        related_name="+",
    )
    role = models.CharField(
        "rol", max_length=20, choices=OperatorRole.choices, default=OperatorRole.OPERATOR
    )
    assigned_from = models.DateTimeField("desde")
    assigned_to = models.DateTimeField("hasta", null=True, blank=True)
    assigned_by = _actor("asignado por")
    released_by = _actor("retirado por")
    reason = models.CharField("motivo", max_length=TEXT_MAX, blank=True)

    class Meta:
        verbose_name = "operador de la ejecución"
        verbose_name_plural = "operadores de la ejecución"
        ordering = ["run", "assigned_from"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["run", "user"],
                condition=Q(assigned_to__isnull=True),
                name="exe_op_one_active",
            ),
            models.CheckConstraint(
                condition=Q(assigned_to__isnull=True) | Q(assigned_to__gte=F("assigned_from")),
                name="exe_op_range",
            ),
            _choices("exe_op_role_valid", "role", OperatorRole),
        ]


class RunPause(UUIDModel):
    """Pausa de una ejecución. Reanudar cierra exactamente la pausa abierta."""

    company = _fk(Company, "empresa")
    run = models.ForeignKey(
        ProductionRun, verbose_name="ejecución", on_delete=models.PROTECT, related_name="pauses"
    )
    reason = _fk(ExecutionReason, "causa")
    comment = models.CharField("comentario", max_length=TEXT_MAX, blank=True)
    started_at = models.DateTimeField("inicio")
    started_by = _actor("pausada por")
    ended_at = models.DateTimeField("fin", null=True, blank=True)
    ended_by = _actor("reanudada por")
    handover_pending = models.BooleanField("con relevo pendiente", default=False)

    class Meta:
        verbose_name = "pausa"
        verbose_name_plural = "pausas"
        ordering = ["run", "started_at"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["run"], condition=Q(ended_at__isnull=True), name="exe_pause_one_open"
            ),
            models.CheckConstraint(
                condition=Q(ended_at__isnull=True) | Q(ended_at__gte=F("started_at")),
                name="exe_pause_range",
            ),
        ]


class ProductionDeclaration(UUIDModel):
    """Movimiento de cantidades (solo inserción), en la unidad de la orden.

    Una declaración normal tiene cantidades ≥ 0 con al menos una positiva. Una corrección puede
    ser positiva o negativa, referencia una declaración normal de la misma ejecución y conserva
    su ``cycle_no``.
    """

    company = _fk(Company, "empresa")
    run = models.ForeignKey(
        ProductionRun,
        verbose_name="ejecución",
        on_delete=models.PROTECT,
        related_name="declarations",
    )
    kind = models.CharField("tipo", max_length=20, choices=DeclarationKind.choices)
    corrects = models.ForeignKey(
        "self",
        verbose_name="corrige a",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="corrections",
    )
    cycle_no = models.PositiveIntegerField("bache", null=True, blank=True)
    good_qty = _qty("buena")
    rejected_qty = _qty("rechazo")
    rework_qty = _qty("reproceso")
    uom = _fk(UnitOfMeasure, "unidad de la orden")
    entered_uom = _fk(UnitOfMeasure, "unidad ingresada")
    reject_reason = models.ForeignKey(
        ExecutionReason,
        verbose_name="causa de rechazo",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    rework_reason = models.ForeignKey(
        ExecutionReason,
        verbose_name="causa de reproceso",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    correction_reason = models.ForeignKey(
        ExecutionReason,
        verbose_name="causa de corrección",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    comment = models.CharField("comentario", max_length=TEXT_MAX, blank=True)
    shift = _fk(Shift, "turno")
    actor = _actor("declarada por")
    device_time = models.DateTimeField("hora del dispositivo (no confiable)", null=True, blank=True)
    created_at = models.DateTimeField("registrada", auto_now_add=True)

    class Meta:
        verbose_name = "declaración de producción"
        verbose_name_plural = "declaraciones de producción"
        ordering = ["run", "created_at"]
        default_permissions = ()
        constraints = [
            _choices("exe_decl_kind_valid", "kind", DeclarationKind),
            models.CheckConstraint(
                condition=(
                    Q(kind="normal", corrects__isnull=True)
                    & Q(good_qty__gte=0, rejected_qty__gte=0, rework_qty__gte=0)
                    & (Q(good_qty__gt=0) | Q(rejected_qty__gt=0) | Q(rework_qty__gt=0))
                )
                | (
                    Q(kind="correction", corrects__isnull=False, correction_reason__isnull=False)
                    & (~Q(good_qty=0) | ~Q(rejected_qty=0) | ~Q(rework_qty=0))
                ),
                name="exe_decl_quantities",
            ),
            models.CheckConstraint(
                condition=Q(cycle_no__isnull=True) | Q(cycle_no__gte=1), name="exe_decl_cycle_pos"
            ),
        ]
        indexes = [models.Index(fields=["run", "cycle_no"], name="exe_decl_cycle_idx")]


class ExecutionEvent(UUIDModel):
    """Evento de la ejecución (solo inserción) con secuencia monotónica asignada bajo bloqueo.

    La hora oficial es ``occurred_at`` del servidor; ``device_time`` es un metadato no confiable.
    ``payload`` tiene esquema versionado y lista cerrada de claves por tipo (``events.py``).
    """

    company = _fk(Company, "empresa")
    run = models.ForeignKey(
        ProductionRun, verbose_name="ejecución", on_delete=models.PROTECT, related_name="events"
    )
    seq = models.PositiveIntegerField("secuencia")
    event_type = models.CharField("tipo", max_length=30, choices=EventType.choices)
    occurred_at = models.DateTimeField("hora del servidor")
    device_time = models.DateTimeField("hora del dispositivo", null=True, blank=True)
    actor = _actor("actor")
    source = models.CharField("fuente", max_length=20, default="terminal")
    schema_version = models.PositiveSmallIntegerField("versión del esquema", default=PAYLOAD_SCHEMA)
    payload = models.JSONField("datos", default=dict)
    correlation_id = models.CharField("correlación", max_length=64, blank=True)

    class Meta:
        verbose_name = "evento de ejecución"
        verbose_name_plural = "eventos de ejecución"
        ordering = ["run", "seq"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["run", "seq"], name="exe_event_seq_uniq"),
            models.CheckConstraint(condition=Q(seq__gte=1), name="exe_event_seq_pos"),
            _choices("exe_event_type_valid", "event_type", EventType),
        ]


class ExecutionIdempotency(models.Model):
    """Respuesta guardada de una acción mutable (alcance usuario + operación + recurso)."""

    id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="usuario", on_delete=models.CASCADE, related_name="+"
    )
    operation = models.CharField("operación", max_length=40)
    resource = models.CharField("recurso", max_length=64)
    key_hash = models.CharField("hash de la clave", max_length=64)
    request_hash = models.CharField("hash de la solicitud", max_length=64)
    status_code = models.PositiveSmallIntegerField("estado HTTP", default=0)
    response = models.JSONField("respuesta", default=dict)
    created_at = models.DateTimeField("creada", auto_now_add=True)
    expires_at = models.DateTimeField("vence")

    class Meta:
        verbose_name = "clave de idempotencia"
        verbose_name_plural = "claves de idempotencia"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["user", "operation", "resource", "key_hash"], name="exe_idem_uniq"
            ),
        ]
        indexes = [models.Index(fields=["expires_at"], name="exe_idem_expiry_idx")]
