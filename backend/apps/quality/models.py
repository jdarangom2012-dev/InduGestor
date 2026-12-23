"""Calidad en proceso y liberación de lotes (Sprint 09).

- ``QualityPlan`` es el plan de un producto en una etapa (en proceso o producto terminado) de la
  empresa. Sus versiones pasan de borrador a enviada, aprobada y obsoleta. Una versión enviada o
  aprobada es inmutable con sus parámetros.
- ``Inspection`` es una muestra de un lote producido. Guarda una copia del plan aprobado; sus
  resultados se registran una vez por parámetro y la conformidad se calcula por límites. Corregir
  es tomar otra muestra.
- ``QualityDecision`` es el historial de decisiones del lote: nunca se edita. Solo un disparador
  de PostgreSQL copia la última decisión a ``Batch.quality_status`` y al estado de los lotes de
  inventario de ese lote producido.
- ``SequenceRule`` y ``CleaningRecord`` implementan las reglas de secuencia y contaminación
  cruzada del ADR-0005. Las reglas no se borran: cambiar una es desactivarla y crear su versión
  siguiente.

Nada de este módulo conecta PLC, OPC UA, Modbus ni SCADA.
"""

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Lower

from apps.catalog.models import Material, Product, UnitOfMeasure
from apps.common.models import TimestampedModel, UUIDModel
from apps.execution.models import Batch, ProductionRun
from apps.organization.models import Company, Plant, ProductionLine
from apps.recipes.models import Recipe

VALUE_DIGITS = 24
VALUE_PLACES = 6
CODE_MAX = 40
NAME_MAX = 150
TEXT_MAX = 500
LONG_TEXT_MAX = 2000
FILE_NAME_MAX = 200
SAMPLE_MAX = 60
EVIDENCE_MAX_BYTES = 10 * 1024 * 1024
MAX_EVIDENCES = 10
MAX_PARAMETERS = 100
MAX_OPTIONS = 30

PERMISSIONS = [
    ("view", "Consultar planes, inspecciones, decisiones y no conformidades"),
    ("design_plan", "Diseñar planes de calidad y enviarlos a aprobación"),
    ("approve_plan", "Aprobar y declarar obsoletos planes de calidad"),
    ("inspect", "Registrar muestras, resultados, evidencias y no conformidades"),
    ("decide", "Bloquear y liberar lotes; tratar y cerrar no conformidades"),
    ("override_block", "Liberar con condición o sin resultados conformes (motivo obligatorio)"),
    ("manage_policy", "Administrar la política de calidad de la planta"),
    ("manage_sequence_rules", "Administrar reglas de secuencia y contaminación cruzada"),
    ("record_cleaning", "Registrar limpiezas de línea"),
]

CODE_CHECK = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$"


class Stage(models.TextChoices):
    IN_PROCESS = "in_process", "En proceso"
    FINISHED = "finished", "Producto terminado"


class PlanStatus(models.TextChoices):
    DRAFT = "draft", "Borrador"
    SUBMITTED = "submitted", "Enviada a aprobación"
    APPROVED = "approved", "Aprobada"
    OBSOLETE = "obsolete", "Obsoleta"


class Frequency(models.TextChoices):
    PER_BATCH = "per_batch", "Una vez por lote"
    EVERY_N_CYCLES = "every_n_cycles", "Cada N baches"
    EVERY_MINUTES = "every_minutes", "Cada X minutos"
    MANUAL = "manual", "Manual"


class DataType(models.TextChoices):
    NUMERIC = "numeric", "Numérico"
    BOOLEAN = "boolean", "Sí o no"
    TEXT = "text", "Texto"
    OPTION = "option", "Lista de opciones"


class InspectionStatus(models.TextChoices):
    OPEN = "open", "Abierta"
    COMPLETED = "completed", "Completada"


class Conformity(models.TextChoices):
    PENDING = "pending", "Pendiente"
    CONFORM = "conform", "Conforme"
    NONCONFORM = "nonconform", "No conforme"
    REVIEW = "review", "Requiere revisión"


class DecisionStatus(models.TextChoices):
    RELEASED = "released", "Liberado"
    BLOCKED = "blocked", "Bloqueado"
    CONDITIONALLY_RELEASED = "conditionally_released", "Liberado con condición"


class Severity(models.TextChoices):
    MINOR = "minor", "Leve"
    MAJOR = "major", "Mayor"
    CRITICAL = "critical", "Crítica"


class Disposition(models.TextChoices):
    REWORK = "rework", "Reproceso"
    SCRAP = "scrap", "Desecho"
    USE_AS_IS = "use_as_is", "Usar con condición"
    RETURN_TO_SUPPLIER = "return_to_supplier", "Devolver al proveedor"


class NonConformanceStatus(models.TextChoices):
    OPEN = "open", "Abierta"
    IN_TREATMENT = "in_treatment", "En tratamiento"
    CLOSED = "closed", "Cerrada"


class RuleAction(models.TextChoices):
    BLOCK = "block", "Bloquear el inicio"
    REQUIRE_CLEANING = "require_cleaning", "Exigir limpieza"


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


def _fk(model: type[models.Model], label: str, **kwargs: object) -> models.ForeignKey:  # type: ignore[type-arg]
    return models.ForeignKey(  # type: ignore[call-overload]
        model, verbose_name=label, on_delete=models.PROTECT, related_name="+", **kwargs
    )


def _value(label: str, **kwargs: object) -> models.DecimalField:  # type: ignore[type-arg]
    return models.DecimalField(  # type: ignore[call-overload]
        label, max_digits=VALUE_DIGITS, decimal_places=VALUE_PLACES, null=True, blank=True, **kwargs
    )


# --- Política ------------------------------------------------------------------------------------


class QualityPolicy(UUIDModel, TimestampedModel):
    """Política de calidad de una planta. Sin registro rigen los valores por defecto."""

    entity_type = "quality_policy"

    company = _fk(Company, "empresa")
    plant = models.OneToOneField(
        Plant, verbose_name="planta", on_delete=models.PROTECT, related_name="+"
    )
    allow_pending_consumption = models.BooleanField(
        "permite consumir lotes pendientes de calidad", default=False
    )
    updated_by = _actor("modificada por")

    class Meta:
        verbose_name = "política de calidad"
        verbose_name_plural = "políticas de calidad"
        default_permissions = ()
        permissions = PERMISSIONS


# --- Planes --------------------------------------------------------------------------------------


class QualityPlan(UUIDModel, TimestampedModel):
    entity_type = "quality_plan"

    company = _fk(Company, "empresa")
    product = _fk(Product, "producto")
    stage = models.CharField("etapa", max_length=20, choices=Stage.choices)
    code = models.CharField("código", max_length=CODE_MAX)
    name = models.CharField("nombre", max_length=NAME_MAX)
    is_active = models.BooleanField("activo", default=True)
    created_by = _actor("creado por")

    class Meta:
        verbose_name = "plan de calidad"
        verbose_name_plural = "planes de calidad"
        ordering = ["code"]
        default_permissions = ()
        constraints = [
            _choices("qlt_plan_stage_valid", "stage", Stage),
            models.CheckConstraint(
                condition=Q(code__regex=CODE_CHECK), name="qlt_plan_code_format"
            ),
            models.UniqueConstraint("company", Lower("code"), name="qlt_plan_code_uniq"),
            models.UniqueConstraint(
                fields=["company", "product", "stage"],
                condition=Q(is_active=True),
                name="qlt_plan_active_uniq",
            ),
            models.UniqueConstraint(fields=["id", "company"], name="qlt_plan_id_company_uniq"),
        ]

    def __str__(self) -> str:
        return self.code


class QualityPlanVersion(UUIDModel, TimestampedModel):
    entity_type = "quality_plan_version"

    company = _fk(Company, "empresa")
    plan = models.ForeignKey(
        QualityPlan, verbose_name="plan", on_delete=models.PROTECT, related_name="versions"
    )
    version_no = models.PositiveIntegerField("versión")
    status = models.CharField(
        "estado", max_length=20, choices=PlanStatus.choices, default=PlanStatus.DRAFT
    )
    frequency = models.CharField(
        "frecuencia", max_length=20, choices=Frequency.choices, default=Frequency.PER_BATCH
    )
    frequency_value = models.PositiveIntegerField("valor de la frecuencia", null=True, blank=True)
    effective_from = models.DateField("vigente desde")
    effective_to = models.DateField("vigente hasta", null=True, blank=True)
    change_summary = models.CharField("resumen del cambio", max_length=TEXT_MAX, blank=True)
    content_hash = models.CharField("hash del contenido", max_length=64, blank=True)
    created_by = _actor("creada por")
    submitted_by = _actor("enviada por")
    submitted_at = models.DateTimeField("enviada", null=True, blank=True)
    approved_by = _actor("aprobada por")
    approved_at = models.DateTimeField("aprobada", null=True, blank=True)
    obsoleted_by = _actor("declarada obsoleta por")
    obsoleted_at = models.DateTimeField("declarada obsoleta", null=True, blank=True)

    class Meta:
        verbose_name = "versión de plan de calidad"
        verbose_name_plural = "versiones de plan de calidad"
        ordering = ["plan", "-version_no"]
        default_permissions = ()
        constraints = [
            _choices("qlt_ver_status_valid", "status", PlanStatus),
            _choices("qlt_ver_frequency_valid", "frequency", Frequency),
            models.UniqueConstraint(fields=["plan", "version_no"], name="qlt_ver_no_uniq"),
            models.UniqueConstraint(
                fields=["plan"],
                condition=Q(status__in=["draft", "submitted"]),
                name="qlt_ver_one_open",
            ),
            models.CheckConstraint(condition=Q(version_no__gte=1), name="qlt_ver_no_positive"),
            models.CheckConstraint(
                condition=(
                    Q(frequency__in=["per_batch", "manual"], frequency_value__isnull=True)
                    | Q(
                        frequency__in=["every_n_cycles", "every_minutes"],
                        frequency_value__gte=1,
                    )
                ),
                name="qlt_ver_frequency_value",
            ),
            models.CheckConstraint(
                condition=Q(effective_to__isnull=True) | Q(effective_to__gte=F("effective_from")),
                name="qlt_ver_effective_range",
            ),
            models.CheckConstraint(
                condition=Q(status="draft") | ~Q(content_hash=""), name="qlt_ver_hash_when_frozen"
            ),
            models.UniqueConstraint(fields=["id", "company"], name="qlt_ver_id_company_uniq"),
        ]


class QualityParameter(UUIDModel):
    entity_type = "quality_parameter"

    company = _fk(Company, "empresa")
    version = models.ForeignKey(
        QualityPlanVersion,
        verbose_name="versión",
        on_delete=models.CASCADE,
        related_name="parameters",
    )
    position = models.PositiveIntegerField("posición")
    code = models.CharField("código", max_length=CODE_MAX)
    name = models.CharField("nombre", max_length=NAME_MAX)
    method = models.CharField("método", max_length=NAME_MAX, blank=True)
    data_type = models.CharField("tipo de dato", max_length=10, choices=DataType.choices)
    uom = _fk(UnitOfMeasure, "unidad", null=True, blank=True)
    target = _value("objetivo")
    min_value = _value("mínimo")
    max_value = _value("máximo")
    min_inclusive = models.BooleanField("mínimo inclusivo", default=True)
    max_inclusive = models.BooleanField("máximo inclusivo", default=True)
    expected_boolean = models.BooleanField("valor esperado", null=True, blank=True)
    options = models.JSONField("opciones", default=list, blank=True)
    required = models.BooleanField("obligatorio", default=True)
    critical = models.BooleanField("crítico", default=False)

    class Meta:
        verbose_name = "parámetro de calidad"
        verbose_name_plural = "parámetros de calidad"
        ordering = ["version", "position"]
        default_permissions = ()
        constraints = [
            _choices("qlt_par_type_valid", "data_type", DataType),
            models.CheckConstraint(condition=Q(code__regex=CODE_CHECK), name="qlt_par_code_format"),
            models.UniqueConstraint("version", Lower("code"), name="qlt_par_code_uniq"),
            models.UniqueConstraint(fields=["version", "position"], name="qlt_par_position_uniq"),
            models.CheckConstraint(
                condition=(
                    Q(data_type="numeric")
                    | Q(
                        uom__isnull=True,
                        target__isnull=True,
                        min_value__isnull=True,
                        max_value__isnull=True,
                    )
                ),
                name="qlt_par_limits_numeric_only",
            ),
            models.CheckConstraint(
                condition=(
                    Q(min_value__isnull=True)
                    | Q(max_value__isnull=True)
                    | Q(min_value__lte=F("max_value"))
                ),
                name="qlt_par_min_le_max",
            ),
            models.CheckConstraint(
                condition=Q(data_type="boolean") | Q(expected_boolean__isnull=True),
                name="qlt_par_boolean_only",
            ),
            models.CheckConstraint(
                condition=Q(data_type="option") | Q(options=[]),
                name="qlt_par_options_only",
            ),
        ]


# --- Inspecciones ------------------------------------------------------------------------------


class Inspection(UUIDModel, TimestampedModel):
    entity_type = "inspection"

    company = _fk(Company, "empresa")
    plant = _fk(Plant, "planta")
    batch = _fk(Batch, "lote producido")
    run = _fk(ProductionRun, "ejecución", null=True, blank=True)
    plan_version = _fk(QualityPlanVersion, "versión del plan")
    stage = models.CharField("etapa", max_length=20, choices=Stage.choices)
    plan_snapshot = models.JSONField("copia del plan")
    sample_code = models.CharField("código de muestra", max_length=SAMPLE_MAX, blank=True)
    cycle_no = models.PositiveIntegerField("bache", null=True, blank=True)
    sampling_time = models.DateTimeField("hora de muestreo")
    inspector = _actor("inspector", null=False, blank=False)
    status = models.CharField(
        "estado", max_length=20, choices=InspectionStatus.choices, default=InspectionStatus.OPEN
    )
    conformity = models.CharField(
        "conformidad", max_length=20, choices=Conformity.choices, default=Conformity.PENDING
    )
    comment = models.CharField("observación", max_length=TEXT_MAX, blank=True)
    completed_by = _actor("completada por")
    completed_at = models.DateTimeField("completada", null=True, blank=True)

    class Meta:
        verbose_name = "inspección"
        verbose_name_plural = "inspecciones"
        ordering = ["-sampling_time"]
        default_permissions = ()
        constraints = [
            _choices("qlt_ins_stage_valid", "stage", Stage),
            _choices("qlt_ins_status_valid", "status", InspectionStatus),
            _choices("qlt_ins_conformity_valid", "conformity", Conformity),
            models.CheckConstraint(
                condition=(
                    Q(status="open", completed_at__isnull=True, conformity="pending")
                    | (Q(status="completed", completed_at__isnull=False) & ~Q(conformity="pending"))
                ),
                name="qlt_ins_completion",
            ),
            models.CheckConstraint(
                condition=Q(cycle_no__isnull=True) | Q(cycle_no__gte=1), name="qlt_ins_cycle"
            ),
            models.UniqueConstraint(fields=["id", "company"], name="qlt_ins_id_company_uniq"),
        ]
        indexes = [
            models.Index(fields=["batch", "stage", "sampling_time"], name="qlt_ins_batch_idx"),
            models.Index(fields=["plant", "status"], name="qlt_ins_plant_status_idx"),
        ]


class InspectionResult(UUIDModel):
    entity_type = "inspection_result"

    company = _fk(Company, "empresa")
    inspection = models.ForeignKey(
        Inspection, verbose_name="inspección", on_delete=models.PROTECT, related_name="results"
    )
    parameter_code = models.CharField("parámetro", max_length=CODE_MAX)
    parameter = models.JSONField("copia del parámetro")
    value_numeric = _value("valor numérico")
    value_text = models.CharField("valor de texto", max_length=TEXT_MAX, blank=True)
    value_boolean = models.BooleanField("valor sí o no", null=True, blank=True)
    conformity = models.CharField("conformidad", max_length=20, choices=Conformity.choices)
    recorded_by = _actor("registrado por", null=False, blank=False)
    recorded_at = models.DateTimeField("registrado", auto_now_add=True)

    class Meta:
        verbose_name = "resultado de inspección"
        verbose_name_plural = "resultados de inspección"
        ordering = ["inspection", "recorded_at"]
        default_permissions = ()
        constraints = [
            _choices("qlt_res_conformity_valid", "conformity", Conformity),
            models.CheckConstraint(
                condition=~Q(conformity="pending"), name="qlt_res_conformity_decided"
            ),
            models.UniqueConstraint(
                "inspection", Lower("parameter_code"), name="qlt_res_parameter_uniq"
            ),
        ]


class InspectionEvidence(UUIDModel):
    """Archivo de evidencia. El contenido se guarda en la base y nunca se ejecuta."""

    entity_type = "inspection_evidence"

    company = _fk(Company, "empresa")
    inspection = models.ForeignKey(
        Inspection, verbose_name="inspección", on_delete=models.PROTECT, related_name="evidences"
    )
    file_name = models.CharField("nombre", max_length=FILE_NAME_MAX)
    content_type = models.CharField("tipo de contenido", max_length=100)
    size = models.PositiveIntegerField("tamaño")
    sha256 = models.CharField("SHA-256", max_length=64)
    content = models.BinaryField("contenido")
    uploaded_by = _actor("cargado por", null=False, blank=False)
    uploaded_at = models.DateTimeField("cargado", auto_now_add=True)

    class Meta:
        verbose_name = "evidencia de inspección"
        verbose_name_plural = "evidencias de inspección"
        ordering = ["inspection", "uploaded_at"]
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=Q(sha256__regex=r"^[0-9a-f]{64}$"), name="qlt_evi_sha"
            ),
            models.CheckConstraint(
                condition=Q(size__gt=0, size__lte=EVIDENCE_MAX_BYTES), name="qlt_evi_size_range"
            ),
            models.CheckConstraint(
                condition=Q(content_type__in=["application/pdf", "image/png", "image/jpeg"]),
                name="qlt_evi_type_valid",
            ),
            models.UniqueConstraint(fields=["inspection", "sha256"], name="qlt_evi_sha_uniq"),
        ]


# --- Decisiones ----------------------------------------------------------------------------------


class QualityDecision(UUIDModel):
    """Una decisión del lote. Solo inserción; la última es el estado vigente."""

    entity_type = "quality_decision"

    company = _fk(Company, "empresa")
    plant = _fk(Plant, "planta")
    batch = _fk(Batch, "lote producido")
    status = models.CharField("decisión", max_length=30, choices=DecisionStatus.choices)
    previous_status = models.CharField("estado anterior", max_length=30)
    reason = models.CharField("motivo", max_length=TEXT_MAX, blank=True)
    override = models.BooleanField("con permiso especial", default=False)
    automatic = models.BooleanField("automática por resultado crítico", default=False)
    inspection = _fk(Inspection, "inspección", null=True, blank=True)
    actor = _actor("decidida por", null=False, blank=False)
    created_at = models.DateTimeField("decidida", auto_now_add=True)

    class Meta:
        verbose_name = "decisión de calidad"
        verbose_name_plural = "decisiones de calidad"
        ordering = ["-created_at"]
        default_permissions = ()
        constraints = [
            _choices("qlt_dec_status_valid", "status", DecisionStatus),
            models.CheckConstraint(
                condition=~Q(status=F("previous_status")), name="qlt_dec_changes_status"
            ),
            models.CheckConstraint(
                condition=Q(override=False, automatic=False)
                | Q(reason__regex=r"^\s*\S.{8,}\S\s*$"),
                name="qlt_dec_reason_when_special",
            ),
            models.CheckConstraint(
                condition=~Q(status="conditionally_released") | Q(override=True),
                name="qlt_dec_conditional_override",
            ),
        ]
        indexes = [models.Index(fields=["batch", "created_at"], name="qlt_dec_batch_idx")]


# --- No conformidades ----------------------------------------------------------------------------


class NonConformance(UUIDModel, TimestampedModel):
    entity_type = "non_conformance"

    company = _fk(Company, "empresa")
    plant = _fk(Plant, "planta")
    code = models.CharField("código", max_length=CODE_MAX)
    batch = _fk(Batch, "lote producido", null=True, blank=True)
    inspection = _fk(Inspection, "inspección", null=True, blank=True)
    severity = models.CharField("severidad", max_length=10, choices=Severity.choices)
    description = models.CharField("descripción", max_length=LONG_TEXT_MAX)
    disposition = models.CharField(
        "disposición", max_length=30, choices=Disposition.choices, blank=True
    )
    status = models.CharField(
        "estado",
        max_length=20,
        choices=NonConformanceStatus.choices,
        default=NonConformanceStatus.OPEN,
    )
    treatment = models.CharField("tratamiento", max_length=LONG_TEXT_MAX, blank=True)
    closing_comment = models.CharField("comentario de cierre", max_length=TEXT_MAX, blank=True)
    opened_by = _actor("abierta por", null=False, blank=False)
    treated_by = _actor("tratada por")
    treated_at = models.DateTimeField("en tratamiento desde", null=True, blank=True)
    closed_by = _actor("cerrada por")
    closed_at = models.DateTimeField("cerrada", null=True, blank=True)

    class Meta:
        verbose_name = "no conformidad"
        verbose_name_plural = "no conformidades"
        ordering = ["-created_at"]
        default_permissions = ()
        constraints = [
            _choices("qlt_nc_severity_valid", "severity", Severity),
            _choices("qlt_nc_status_valid", "status", NonConformanceStatus),
            models.CheckConstraint(
                condition=Q(disposition="") | Q(disposition__in=[c.value for c in Disposition]),
                name="qlt_nc_disposition_valid",
            ),
            models.CheckConstraint(
                condition=Q(status="open") | ~Q(disposition=""), name="qlt_nc_disposition_set"
            ),
            models.CheckConstraint(
                condition=~Q(status="closed") | Q(closed_at__isnull=False),
                name="qlt_nc_closed_at",
            ),
            models.UniqueConstraint(fields=["plant", "code"], name="qlt_nc_code_uniq"),
        ]


# --- Reglas de secuencia y limpiezas (ADR-0005) ---------------------------------------------------


class SequenceRule(UUIDModel):
    """Regla de secuencia. Nunca se borra ni cambia: se desactiva y se crea su versión siguiente."""

    entity_type = "sequence_rule"

    company = _fk(Company, "empresa")
    line = _fk(ProductionLine, "línea", null=True, blank=True)
    code = models.CharField("código", max_length=CODE_MAX)
    version_no = models.PositiveIntegerField("versión", default=1)
    source_recipe = _fk(Recipe, "receta anterior", null=True, blank=True)
    source_material = _fk(Material, "material anterior", null=True, blank=True)
    target_recipe = _fk(Recipe, "receta siguiente")
    action = models.CharField("acción", max_length=20, choices=RuleAction.choices)
    cleaning_valid_hours = models.PositiveIntegerField(
        "validez de la limpieza (horas)", null=True, blank=True
    )
    description = models.CharField("descripción", max_length=TEXT_MAX, blank=True)
    is_active = models.BooleanField("activa", default=True)
    created_by = _actor("creada por")
    created_at = models.DateTimeField("creada", auto_now_add=True)
    deactivated_by = _actor("desactivada por")
    deactivated_at = models.DateTimeField("desactivada", null=True, blank=True)

    class Meta:
        verbose_name = "regla de secuencia"
        verbose_name_plural = "reglas de secuencia"
        ordering = ["code", "-version_no"]
        default_permissions = ()
        constraints = [
            _choices("qlt_rule_action_valid", "action", RuleAction),
            models.CheckConstraint(
                condition=Q(code__regex=CODE_CHECK), name="qlt_rule_code_format"
            ),
            models.CheckConstraint(
                condition=(
                    Q(source_recipe__isnull=False, source_material__isnull=True)
                    | Q(source_recipe__isnull=True, source_material__isnull=False)
                ),
                name="qlt_rule_one_source",
            ),
            models.CheckConstraint(
                condition=Q(action="require_cleaning") | Q(cleaning_valid_hours__isnull=True),
                name="qlt_rule_hours_cleaning_only",
            ),
            models.CheckConstraint(
                condition=Q(cleaning_valid_hours__isnull=True) | Q(cleaning_valid_hours__gte=1),
                name="qlt_rule_hours_positive",
            ),
            models.UniqueConstraint(
                "company", Lower("code"), "version_no", name="qlt_rule_ver_uniq"
            ),
            models.UniqueConstraint(
                "company",
                Lower("code"),
                condition=Q(is_active=True),
                name="qlt_rule_active_uniq",
            ),
        ]


class CleaningRecord(UUIDModel):
    """Limpieza de una línea. Solo inserción."""

    entity_type = "cleaning_record"

    company = _fk(Company, "empresa")
    plant = _fk(Plant, "planta")
    line = _fk(ProductionLine, "línea")
    cleaning_type = models.CharField("tipo de limpieza", max_length=NAME_MAX)
    started_at = models.DateTimeField("inicio")
    ended_at = models.DateTimeField("fin")
    responsible = _actor("responsable", null=False, blank=False)
    observation = models.CharField("observación", max_length=TEXT_MAX, blank=True)
    recorded_by = _actor("registrada por", null=False, blank=False)
    created_at = models.DateTimeField("registrada", auto_now_add=True)

    class Meta:
        verbose_name = "limpieza de línea"
        verbose_name_plural = "limpiezas de línea"
        ordering = ["-ended_at"]
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=Q(ended_at__gte=F("started_at")), name="qlt_clean_range"
            ),
        ]
        indexes = [models.Index(fields=["line", "ended_at"], name="qlt_clean_line_idx")]
