"""Órdenes de producción, consecutivos, restricciones de planeación y outbox de ejecución (Sprint 06).

Una orden pertenece a una empresa y a una planta. Puede nacer en pantalla (``manual``) o de una
importación confirmada (``file_import``); ambas comparten modelo y reglas. El número interno es
único por empresa + planta + ``order_no``; el UUID público es el identificador global.

Reglas que garantiza PostgreSQL además de los servicios (migración 0002):

- FK compuestas: planta, producto, versión de receta, material y orden de la misma empresa.
- La línea pertenece a la planta de la orden; la versión de receta es del producto de la orden.
- Transiciones válidas de estado; contenido productivo editable solo en borrador o planeada.
- Liberar exige una versión aprobada, sin desviación pendiente y con fechas.
- Requerimientos editables solo con la orden en borrador o planeada; historial de solo inserción.
- Secuencias: una sola efectiva por planta (la propia o la corporativa); alcance, prefijo, relleno
  y reinicio inmutables tras emitir el primer número; el contador nunca retrocede.
- Outbox: solo ``pending`` o ``cancelled`` en este sprint, mensaje inmutable, un mensaje pendiente
  por orden.
"""

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from apps.catalog.models import Material, Product, UnitOfMeasure
from apps.common.models import TimestampedModel, UUIDModel
from apps.organization.models import Company, Plant, ProductionLine
from apps.recipes.models import RecipeVersion

ORDER_NO_MAX = 40
EXTERNAL_MAX = 60
SYSTEM_MAX = 50
TEXT_MAX = 500
QTY_DIGITS = 24
QTY_PLACES = 6
PREFIX_MAX = 20
PADDING_MAX = 12
PRIORITY_MIN = 1
PRIORITY_MAX = 9
PRIORITY_DEFAULT = 5
MAX_REQUIREMENTS = 500
MAX_SPLIT_CHILDREN = 20
CONTRACT_VERSION = "1.0"

PERMISSIONS = [
    ("view", "Consultar órdenes de producción"),
    ("create", "Crear órdenes manuales"),
    ("edit", "Editar órdenes en borrador o planeadas"),
    ("release", "Liberar órdenes y aceptar desviaciones contra la receta"),
    ("hold", "Retener y reanudar órdenes"),
    ("cancel", "Cancelar órdenes"),
    ("reschedule", "Reprogramar órdenes"),
    ("split", "Dividir órdenes"),
    ("manage_sequences", "Administrar secuencias de numeración"),
    ("manage_planning", "Administrar restricciones de planeación y destinos de ejecución"),
]


class OrderStatus(models.TextChoices):
    DRAFT = "draft", "Borrador"
    PLANNED = "planned", "Planeada"
    RELEASED = "released", "Liberada"
    IN_PROGRESS = "in_progress", "En proceso"
    HELD = "held", "Retenida"
    COMPLETED = "completed", "Terminada"
    CANCELLED = "cancelled", "Cancelada"


EDITABLE = (OrderStatus.DRAFT, OrderStatus.PLANNED)
OPEN = (OrderStatus.DRAFT, OrderStatus.PLANNED, OrderStatus.RELEASED, OrderStatus.HELD)


class Origin(models.TextChoices):
    MANUAL = "manual", "Manual"
    FILE_IMPORT = "file_import", "Importación de archivo"
    INTEGRATION = "integration", "Integración ERP"


# Órdenes cuyos componentes vienen del ERP (archivo o integración).
ERP_ORIGINS = ("file_import", "integration")


class DeviationStatus(models.TextChoices):
    NONE = "none", "Sin desviación"
    PENDING = "pending", "Pendiente de resolver"
    ACCEPTED = "accepted", "Aceptada"


class RequirementSource(models.TextChoices):
    RECIPE = "recipe", "Receta"
    IMPORT = "import", "Importación"
    SPLIT = "split", "División"


class SequenceScope(models.TextChoices):
    PLANT = "plant", "Planta"
    COMPANY = "company", "Empresa"


class SequenceStatus(models.TextChoices):
    DRAFT = "draft", "Borrador"
    ACTIVE = "active", "Activa"
    RETIRED = "retired", "Retirada"


class SequenceReset(models.TextChoices):
    NEVER = "never", "Nunca"
    YEARLY = "yearly", "Anual"


class ExecutionTarget(models.TextChoices):
    EXISTING_SCADA = "existing_scada", "SCADA existente"
    HMI_LITE = "hmi_lite", "HMI Lite"


class OutboxStatus(models.TextChoices):
    # Sprint 06: no existe adaptador. ``published``, ``acknowledged`` y ``rejected`` llegan con él.
    PENDING = "pending", "Pendiente de integración; no transmitida"
    CANCELLED = "cancelled", "Cancelada"


class ConstraintKind(models.TextChoices):
    UNAVAILABLE = "unavailable", "Línea no disponible"
    CAPACITY = "capacity", "Capacidad máxima"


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


def _qty(label: str, **kwargs: object) -> models.DecimalField:  # type: ignore[type-arg]
    return models.DecimalField(label, max_digits=QTY_DIGITS, decimal_places=QTY_PLACES, **kwargs)  # type: ignore[arg-type]


def _company() -> models.ForeignKey:  # type: ignore[type-arg]
    return models.ForeignKey(
        Company, verbose_name="empresa", on_delete=models.PROTECT, related_name="+"
    )


class OrdersModel(UUIDModel, TimestampedModel):
    created_by = _actor("creado por")
    updated_by = _actor("modificado por")

    entity_type: str = ""

    class Meta:
        abstract = True


# --- Numeración ---------------------------------------------------------------------------------


class OrderNumberSequence(OrdersModel):
    """Consecutivo de órdenes manuales. Alcance de planta (por defecto) o de empresa.

    Cada planta usa exactamente una secuencia efectiva: la suya activa o, si no tiene, la
    corporativa activa. Una secuencia que ya emitió números no cambia alcance, prefijo, relleno ni
    reinicio: se retira y se clona.
    """

    entity_type = "order_sequence"

    company = _company()
    plant = models.ForeignKey(
        Plant,
        verbose_name="planta",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    scope = models.CharField("alcance", max_length=10, choices=SequenceScope.choices)
    prefix = models.CharField("prefijo", max_length=PREFIX_MAX)
    padding = models.PositiveSmallIntegerField("relleno", default=5)
    next_value = models.PositiveBigIntegerField("siguiente valor", default=1)
    reset = models.CharField(
        "reinicio", max_length=10, choices=SequenceReset.choices, default=SequenceReset.NEVER
    )
    # Año del siguiente número cuando el reinicio es anual (el número incluye el año).
    period_year = models.PositiveSmallIntegerField("año en curso", null=True, blank=True)
    status = models.CharField(
        "estado", max_length=10, choices=SequenceStatus.choices, default=SequenceStatus.DRAFT
    )
    issued_count = models.PositiveBigIntegerField("números emitidos", default=0)
    cloned_from = models.ForeignKey(
        "self",
        verbose_name="clonada de",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    activated_at = models.DateTimeField("activada", null=True, blank=True)
    activated_by = _actor("activada por")
    retired_at = models.DateTimeField("retirada", null=True, blank=True)
    retired_by = _actor("retirada por")
    retire_reason = models.CharField("motivo de retiro", max_length=TEXT_MAX, blank=True)

    class Meta:
        verbose_name = "secuencia de órdenes"
        verbose_name_plural = "secuencias de órdenes"
        ordering = ["company", "plant", "-created_at"]
        default_permissions = ()
        permissions = PERMISSIONS
        constraints = [
            models.UniqueConstraint(fields=["id", "company"], name="ord_seq_id_company_uniq"),
            models.UniqueConstraint(
                fields=["plant"],
                condition=Q(status="active", scope="plant"),
                name="ord_seq_one_active_plant",
            ),
            models.UniqueConstraint(
                fields=["company"],
                condition=Q(status="active", scope="company"),
                name="ord_seq_one_active_company",
            ),
            models.CheckConstraint(
                condition=Q(scope="plant", plant__isnull=False)
                | Q(scope="company", plant__isnull=True),
                name="ord_seq_scope_plant",
            ),
            models.CheckConstraint(
                condition=Q(prefix__regex=r"^[A-Z0-9][A-Z0-9_-]{0,19}$"),
                name="ord_seq_prefix_valid",
            ),
            models.CheckConstraint(
                condition=Q(padding__gte=1, padding__lte=PADDING_MAX), name="ord_seq_padding_range"
            ),
            models.CheckConstraint(condition=Q(next_value__gte=1), name="ord_seq_next_positive"),
            models.CheckConstraint(
                condition=Q(reset="never", period_year__isnull=True)
                | Q(reset="yearly", period_year__isnull=False),
                name="ord_seq_reset_year",
            ),
            _choices("ord_seq_scope_valid", "scope", SequenceScope),
            _choices("ord_seq_status_valid", "status", SequenceStatus),
            _choices("ord_seq_reset_valid", "reset", SequenceReset),
            models.CheckConstraint(
                condition=~Q(status="retired") | Q(retired_at__isnull=False),
                name="ord_seq_retired_has_date",
            ),
        ]
        indexes = [models.Index(fields=["company", "status"], name="ord_seq_company_idx")]

    def __str__(self) -> str:
        return f"{self.prefix} ({self.get_scope_display()})"

    def format(self, value: int, year: int | None = None) -> str:
        number = str(value).zfill(self.padding)
        if self.reset == SequenceReset.YEARLY:
            return f"{self.prefix}{year or self.period_year}-{number}"
        return f"{self.prefix}{number}"


# --- Configuración de planeación ------------------------------------------------------------------


class ExecutionRoute(OrdersModel):
    """Destino lógico de ejecución por planta (o por línea, que manda sobre la planta).

    Los destinos son mutuamente excluyentes: una planta o línea tiene a lo sumo uno. En el
    Sprint 06 solo decide el destino del mensaje canónico; nada se transmite.
    """

    entity_type = "execution_route"

    company = _company()
    plant = models.ForeignKey(
        Plant, verbose_name="planta", on_delete=models.PROTECT, related_name="+"
    )
    line = models.ForeignKey(
        ProductionLine,
        verbose_name="línea",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    target = models.CharField("destino", max_length=20, choices=ExecutionTarget.choices)

    class Meta:
        verbose_name = "destino de ejecución"
        verbose_name_plural = "destinos de ejecución"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["plant"], condition=Q(line__isnull=True), name="ord_route_plant_uniq"
            ),
            models.UniqueConstraint(
                fields=["line"], condition=Q(line__isnull=False), name="ord_route_line_uniq"
            ),
            _choices("ord_route_target_valid", "target", ExecutionTarget),
        ]


class PlanningConstraint(OrdersModel):
    """Ventana de una línea: no disponible o con capacidad máxima por hora.

    ``blocks_release``: si la orden la incumple, liberar responde 409. Si no, solo se informa.
    """

    entity_type = "planning_constraint"

    company = _company()
    plant = models.ForeignKey(
        Plant, verbose_name="planta", on_delete=models.PROTECT, related_name="+"
    )
    line = models.ForeignKey(
        ProductionLine, verbose_name="línea", on_delete=models.PROTECT, related_name="+"
    )
    kind = models.CharField("tipo", max_length=20, choices=ConstraintKind.choices)
    starts_at = models.DateTimeField("desde")
    ends_at = models.DateTimeField("hasta")
    capacity_per_hour = _qty("capacidad por hora", null=True, blank=True)
    capacity_uom = models.ForeignKey(
        UnitOfMeasure,
        verbose_name="unidad de capacidad",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    blocks_release = models.BooleanField("bloquea la liberación", default=False)
    description = models.CharField("descripción", max_length=TEXT_MAX, blank=True)
    is_active = models.BooleanField("activa", default=True)

    class Meta:
        verbose_name = "restricción de planeación"
        verbose_name_plural = "restricciones de planeación"
        ordering = ["line", "starts_at"]
        default_permissions = ()
        constraints = [
            _choices("ord_pc_kind_valid", "kind", ConstraintKind),
            models.CheckConstraint(condition=Q(ends_at__gt=F("starts_at")), name="ord_pc_range"),
            models.CheckConstraint(
                condition=Q(kind="unavailable", capacity_per_hour__isnull=True)
                | Q(kind="capacity", capacity_per_hour__gt=0, capacity_uom__isnull=False),
                name="ord_pc_capacity",
            ),
        ]
        indexes = [models.Index(fields=["line", "starts_at"], name="ord_pc_line_idx")]


# --- Orden -----------------------------------------------------------------------------------------


class ProductionOrder(OrdersModel):
    entity_type = "production_order"

    company = _company()
    plant = models.ForeignKey(
        Plant, verbose_name="planta", on_delete=models.PROTECT, related_name="+"
    )
    order_no = models.CharField("número interno", max_length=ORDER_NO_MAX)
    origin = models.CharField("origen", max_length=20, choices=Origin.choices)
    sequence = models.ForeignKey(
        OrderNumberSequence,
        verbose_name="secuencia",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    source_system = models.CharField("sistema de origen", max_length=SYSTEM_MAX, blank=True)
    external_no = models.CharField("número externo", max_length=EXTERNAL_MAX, blank=True)
    external_type = models.CharField("tipo externo", max_length=EXTERNAL_MAX, blank=True)
    product = models.ForeignKey(
        Product, verbose_name="producto", on_delete=models.PROTECT, related_name="+"
    )
    recipe_version = models.ForeignKey(
        RecipeVersion,
        verbose_name="versión de receta",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    planned_quantity = _qty("cantidad planeada")
    uom = models.ForeignKey(
        UnitOfMeasure, verbose_name="unidad", on_delete=models.PROTECT, related_name="+"
    )
    produced_quantity = _qty("cantidad producida", default=0)
    line = models.ForeignKey(
        ProductionLine,
        verbose_name="línea",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    priority = models.PositiveSmallIntegerField("prioridad", default=PRIORITY_DEFAULT)
    planned_start = models.DateTimeField("inicio planeado", null=True, blank=True)
    planned_end = models.DateTimeField("fin planeado", null=True, blank=True)
    status = models.CharField(
        "estado", max_length=20, choices=OrderStatus.choices, default=OrderStatus.DRAFT
    )
    parent = models.ForeignKey(
        "self",
        verbose_name="orden de origen (división)",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="children",
    )
    # Importación: lote, hash del contenido normalizado y metadatos internos (no fechas del ERP).
    import_batch_id = models.UUIDField("lote de importación", null=True, blank=True)
    content_hash = models.CharField("hash de contenido", max_length=64, blank=True)
    received_at = models.DateTimeField("recibida", null=True, blank=True)
    imported_at = models.DateTimeField("importada", null=True, blank=True)
    # Sprint 08: destinos opcionales del perfil de importación. Se congelan con la orden.
    erp_batch_code = models.CharField("lote del ERP", max_length=60, blank=True)
    erp_planned_cycles = models.PositiveIntegerField("baches del ERP", null=True, blank=True)
    erp_recipe_code = models.CharField("receta del ERP", max_length=EXTERNAL_MAX, blank=True)
    destination_location = models.ForeignKey(
        "inventory.StorageLocation",
        verbose_name="ubicación de destino",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    # Diferencia entre los componentes importados y la receta (nunca modifica la receta).
    deviation_status = models.CharField(
        "desviación", max_length=10, choices=DeviationStatus.choices, default=DeviationStatus.NONE
    )
    deviation_summary = models.JSONField("detalle de la desviación", default=list, blank=True)
    deviation_reason = models.CharField("motivo de aceptación", max_length=TEXT_MAX, blank=True)
    deviation_accepted_by = _actor("desviación aceptada por")
    deviation_accepted_at = models.DateTimeField("desviación aceptada", null=True, blank=True)
    released_by = _actor("liberada por")
    released_at = models.DateTimeField("liberada", null=True, blank=True)
    status_reason = models.CharField("motivo del estado", max_length=TEXT_MAX, blank=True)
    notes = models.TextField("notas", max_length=2000, blank=True)

    class Meta:
        verbose_name = "orden de producción"
        verbose_name_plural = "órdenes de producción"
        ordering = ["-created_at"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["company", "plant", "order_no"], name="ord_order_no_uniq"
            ),
            models.UniqueConstraint(
                fields=["company", "source_system", "external_no"],
                condition=~Q(external_no=""),
                name="ord_external_uniq",
            ),
            models.UniqueConstraint(fields=["id", "company"], name="ord_order_id_company_uniq"),
            models.UniqueConstraint(fields=["id", "plant"], name="ord_order_id_plant_uniq"),
            models.CheckConstraint(
                condition=Q(order_no__regex=r"^[A-Za-z0-9][A-Za-z0-9_./-]{0,39}$"),
                name="ord_order_no_valid",
            ),
            models.CheckConstraint(
                condition=Q(planned_quantity__gt=0), name="ord_order_qty_positive"
            ),
            models.CheckConstraint(
                condition=Q(produced_quantity__gte=0), name="ord_order_produced_nonneg"
            ),
            models.CheckConstraint(
                condition=Q(priority__gte=PRIORITY_MIN, priority__lte=PRIORITY_MAX),
                name="ord_order_priority_range",
            ),
            models.CheckConstraint(
                condition=Q(planned_start__isnull=True)
                | Q(planned_end__isnull=True)
                | Q(planned_end__gt=F("planned_start")),
                name="ord_order_dates_range",
            ),
            models.CheckConstraint(
                condition=Q(external_no="") | ~Q(source_system=""),
                name="ord_order_external_has_system",
            ),
            _choices("ord_order_status_valid", "status", OrderStatus),
            _choices("ord_order_origin_valid", "origin", Origin),
            _choices("ord_order_deviation_valid", "deviation_status", DeviationStatus),
            models.CheckConstraint(
                condition=~Q(status__in=["planned", "released", "in_progress", "completed"])
                | Q(planned_start__isnull=False, planned_end__isnull=False),
                name="ord_order_scheduled_has_dates",
            ),
            models.CheckConstraint(
                condition=~Q(status__in=["released", "in_progress", "completed"])
                | (Q(recipe_version__isnull=False) & ~Q(deviation_status="pending")),
                name="ord_order_released_ready",
            ),
        ]
        indexes = [
            models.Index(fields=["company", "plant", "status"], name="ord_order_status_idx"),
            models.Index(fields=["line", "status", "priority"], name="ord_order_queue_idx"),
            models.Index(fields=["plant", "planned_start"], name="ord_order_start_idx"),
        ]

    def __str__(self) -> str:
        return self.order_no

    @property
    def pending_quantity(self) -> object:
        return self.planned_quantity - self.produced_quantity


class OrderRequirement(UUIDModel):
    """Snapshot de componentes de la orden: de la receta escalada o tal como llegaron del ERP."""

    company = _company()
    order = models.ForeignKey(
        ProductionOrder,
        verbose_name="orden",
        on_delete=models.CASCADE,
        related_name="requirements",
    )
    line_no = models.PositiveIntegerField("línea")
    position = models.CharField("posición externa", max_length=20, blank=True)
    material = models.ForeignKey(
        Material, verbose_name="material", on_delete=models.PROTECT, related_name="+"
    )
    external_code = models.CharField("código externo", max_length=100, blank=True)
    external_description = models.CharField("descripción externa", max_length=200, blank=True)
    quantity = _qty("cantidad")
    uom = models.ForeignKey(
        UnitOfMeasure, verbose_name="unidad", on_delete=models.PROTECT, related_name="+"
    )
    source = models.CharField("origen", max_length=10, choices=RequirementSource.choices)
    source_row = models.PositiveIntegerField("fila de origen", null=True, blank=True)
    # Sprint 08: lote previsto (no es reserva), fase y ubicación de origen del ERP.
    planned_lot = models.CharField("lote previsto", max_length=60, blank=True)
    phase = models.CharField("fase", max_length=40, blank=True)
    location = models.ForeignKey(
        "inventory.StorageLocation",
        verbose_name="ubicación de origen",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )

    class Meta:
        verbose_name = "requerimiento de la orden"
        verbose_name_plural = "requerimientos de la orden"
        ordering = ["order", "line_no"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["order", "line_no"], name="ord_req_line_uniq"),
            models.CheckConstraint(condition=Q(quantity__gt=0), name="ord_req_qty_positive"),
            _choices("ord_req_source_valid", "source", RequirementSource),
        ]


class OrderStatusHistory(UUIDModel):
    """Evento de la orden (solo inserción): estado anterior y nuevo, actor, motivo y detalle."""

    company = _company()
    order = models.ForeignKey(
        ProductionOrder, verbose_name="orden", on_delete=models.PROTECT, related_name="history"
    )
    action = models.CharField("acción", max_length=40)
    from_status = models.CharField("estado anterior", max_length=20, blank=True)
    to_status = models.CharField("estado nuevo", max_length=20)
    actor = _actor("actor")
    reason = models.CharField("motivo", max_length=TEXT_MAX, blank=True)
    details = models.JSONField("detalle", default=dict, blank=True)
    correlation_id = models.CharField("correlación", max_length=64, blank=True)
    created_at = models.DateTimeField("fecha", auto_now_add=True)

    class Meta:
        verbose_name = "evento de la orden"
        verbose_name_plural = "eventos de la orden"
        ordering = ["order", "created_at"]
        default_permissions = ()


class OrderSplit(UUIDModel):
    """División: cantidad pasada de la orden de origen a una orden hija."""

    company = _company()
    parent = models.ForeignKey(
        ProductionOrder, verbose_name="orden de origen", on_delete=models.PROTECT, related_name="+"
    )
    child = models.OneToOneField(
        ProductionOrder, verbose_name="orden hija", on_delete=models.PROTECT, related_name="+"
    )
    quantity = _qty("cantidad")
    reason = models.CharField("motivo", max_length=TEXT_MAX)
    created_by = _actor("dividida por")
    created_at = models.DateTimeField("fecha", auto_now_add=True)

    class Meta:
        verbose_name = "división de orden"
        verbose_name_plural = "divisiones de órdenes"
        default_permissions = ()
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name="ord_split_qty_positive"),
            models.CheckConstraint(condition=~Q(parent=F("child")), name="ord_split_not_self"),
        ]


class ExecutionOutbox(UUIDModel):
    """Mensaje canónico de ejecución creado al liberar. En el Sprint 06 nunca se transmite."""

    company = _company()
    plant = models.ForeignKey(
        Plant, verbose_name="planta", on_delete=models.PROTECT, related_name="+"
    )
    order = models.ForeignKey(
        ProductionOrder, verbose_name="orden", on_delete=models.PROTECT, related_name="outbox"
    )
    message_id = models.UUIDField("message_id", unique=True)
    contract_version = models.CharField("versión de contrato", max_length=10)
    target = models.CharField("destino", max_length=20, choices=ExecutionTarget.choices)
    payload = models.JSONField("mensaje canónico")
    payload_sha256 = models.CharField("SHA-256 del mensaje", max_length=64)
    status = models.CharField(
        "estado", max_length=20, choices=OutboxStatus.choices, default=OutboxStatus.PENDING
    )
    correlation_id = models.CharField("correlación", max_length=64, blank=True)
    created_by = _actor("creado por")
    created_at = models.DateTimeField("creado", auto_now_add=True)
    cancelled_by = _actor("cancelado por")
    cancelled_at = models.DateTimeField("cancelado", null=True, blank=True)
    cancel_reason = models.CharField("motivo de cancelación", max_length=TEXT_MAX, blank=True)

    class Meta:
        verbose_name = "mensaje de ejecución"
        verbose_name_plural = "mensajes de ejecución"
        ordering = ["-created_at"]
        default_permissions = ()
        constraints = [
            _choices("ord_outbox_status_valid", "status", OutboxStatus),
            _choices("ord_outbox_target_valid", "target", ExecutionTarget),
            models.UniqueConstraint(
                fields=["order"], condition=Q(status="pending"), name="ord_outbox_one_pending"
            ),
            models.CheckConstraint(
                condition=Q(payload_sha256__regex=r"^[0-9a-f]{64}$"), name="ord_outbox_sha_valid"
            ),
            models.CheckConstraint(
                condition=Q(status="pending", cancelled_at__isnull=True)
                | Q(status="cancelled", cancelled_at__isnull=False),
                name="ord_outbox_cancel_date",
            ),
        ]
