"""Inventario operativo, consumos y trazabilidad (Sprint 08).

- ``StorageLocation`` es una bodega, la ubicación de una línea o una ubicación de proceso (tolva,
  silo o tanque enlazado a un recipiente del Sprint 04). El nivel de una ubicación de proceso es
  su saldo: no se guarda aparte.
- ``InventoryMovement`` es la única forma de cambiar un saldo. Nunca se edita ni se borra: una
  corrección es un contramovimiento (``reversal``) que referencia al original.
- ``InventoryBalance`` lo mantiene solo el disparador de movimientos (migración 0002).
- ``MaterialConsumption`` liga un lote consumido a una ejecución y a su lote producido; cada
  consumo crea su movimiento y su vínculo de genealogía. Validar un consumo automático agrega un
  ``ConsumptionValidation``; no cambia el consumo.

Nada de este módulo lee ni escribe PLC, OPC UA, Modbus o SCADA. Los consumos de origen
``hmi_lite`` o ``existing_scada`` entran por el mismo servicio que los manuales; sus endpoints de
ingreso llegan en los Sprints 11 y 15.

Reglas que garantiza PostgreSQL además de los servicios (migración 0002): empresa y planta
coherentes entre registros, saldos que solo cambian por movimientos, saldo no negativo salvo en
ubicaciones de línea autorizadas, material exclusivo de la ubicación, registros de solo inserción,
contramovimientos coherentes con su original, lote utilizable o excepción autorizada al consumir y
genealogía sin vínculos de un lote a su propio lote producido.
"""

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Lower

from apps.assets.models import Equipment
from apps.catalog.models import Material, Product, ThirdParty, UnitOfMeasure
from apps.common.models import TimestampedModel, UUIDModel
from apps.execution.models import Batch, ProductionRun
from apps.organization.models import Company, Plant, ProductionLine

QTY_DIGITS = 24
QTY_PLACES = 6
PCT_DIGITS = 7
PCT_PLACES = 4
CODE_MAX = 40
NAME_MAX = 150
LOT_CODE_MAX = 60
TEXT_MAX = 500
REFERENCE_MAX = 100
PLANNED_LOT_MAX = 60
PHASE_MAX = 40

PERMISSIONS = [
    ("view", "Consultar inventario, ubicaciones, lotes y movimientos"),
    ("move", "Registrar recepciones, entregas, traslados y devoluciones"),
    ("adjust", "Registrar ajustes y contramovimientos con motivo (supervisor)"),
    ("manage_locations", "Administrar ubicaciones y rutas de la planta"),
    ("manage_station_types", "Administrar tipos de estación de la empresa"),
    ("manage_policy", "Administrar la política de inventario de la planta"),
    ("record_consumption", "Registrar consumos contra una ejecución"),
    ("approve_exception", "Autorizar consumos excepcionales, validarlos y corregirlos"),
    ("view_traceability", "Consultar genealogía y conciliación teórico-real"),
    ("export_traceability", "Exportar la trazabilidad"),
]


class LocationKind(models.TextChoices):
    WAREHOUSE = "warehouse", "Bodega"
    LINE = "line", "Línea"
    PROCESS = "process", "Proceso"


class LotStatus(models.TextChoices):
    AVAILABLE = "available", "Disponible"
    QUARANTINE = "quarantine", "En cuarentena"
    BLOCKED = "blocked", "Bloqueado"


class MovementType(models.TextChoices):
    RECEIPT = "receipt", "Recepción"
    PRODUCTION = "production", "Entrada de producción"
    ISSUE = "issue", "Entrega a línea"
    TRANSFER = "transfer", "Traslado"
    RETURN = "return", "Devolución"
    CONSUMPTION = "consumption", "Consumo"
    ADJUST_IN = "adjust_in", "Ajuste positivo"
    ADJUST_OUT = "adjust_out", "Ajuste negativo"
    REVERSAL = "reversal", "Contramovimiento"


class Source(models.TextChoices):
    MANUAL = "manual", "Manual"
    HMI_LITE = "hmi_lite", "HMI Lite"
    EXISTING_SCADA = "existing_scada", "SCADA existente"


INBOUND = (MovementType.RECEIPT, MovementType.PRODUCTION, MovementType.ADJUST_IN)
OUTBOUND = (MovementType.CONSUMPTION, MovementType.ADJUST_OUT)
BETWEEN = (MovementType.ISSUE, MovementType.TRANSFER, MovementType.RETURN)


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


def _fk(model: type[models.Model], label: str, **kwargs: object) -> models.ForeignKey:  # type: ignore[type-arg]
    return models.ForeignKey(  # type: ignore[call-overload]
        model, verbose_name=label, on_delete=models.PROTECT, related_name="+", **kwargs
    )


CODE_CHECK = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$"
LOT_CHECK = r"^[A-Za-z0-9][A-Za-z0-9_./-]{0,59}$"


# --- Configuración ------------------------------------------------------------------------------


class InventoryPolicy(UUIDModel, TimestampedModel):
    """Política de inventario de una planta. Sin registro rigen los valores por defecto."""

    entity_type = "inventory_policy"

    company = _fk(Company, "empresa")
    plant = models.OneToOneField(
        Plant, verbose_name="planta", on_delete=models.PROTECT, related_name="+"
    )
    allow_negative_line = models.BooleanField(
        "permite saldo negativo en ubicaciones de línea", default=False
    )
    require_routes = models.BooleanField("exige rutas habilitadas en traslados", default=False)
    validate_automatic = models.BooleanField(
        "los consumos automáticos esperan validación", default=False
    )
    require_component_location = models.BooleanField(
        "bloquea la liberación si un componente no tiene ubicación", default=False
    )
    consumption_tolerance = models.DecimalField(
        "tolerancia de conciliación (%)",
        max_digits=PCT_DIGITS,
        decimal_places=PCT_PLACES,
        default=0,
    )
    updated_by = _actor("modificada por")

    class Meta:
        verbose_name = "política de inventario"
        verbose_name_plural = "políticas de inventario"
        default_permissions = ()
        permissions = PERMISSIONS
        constraints = [
            models.CheckConstraint(
                condition=Q(consumption_tolerance__gte=0, consumption_tolerance__lte=100),
                name="inv_policy_tolerance_range",
            ),
        ]


class StationType(UUIDModel, TimestampedModel):
    """Tipo de estación de dosificación configurable por empresa (macros, micros, líquidos...)."""

    entity_type = "station_type"

    company = _fk(Company, "empresa")
    code = models.CharField("código", max_length=CODE_MAX)
    name = models.CharField("nombre", max_length=NAME_MAX)
    is_active = models.BooleanField("activo", default=True)
    updated_by = _actor("modificado por")

    class Meta:
        verbose_name = "tipo de estación"
        verbose_name_plural = "tipos de estación"
        ordering = ["code"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint("company", Lower("code"), name="inv_station_code_uniq"),
            models.UniqueConstraint(fields=["id", "company"], name="inv_station_id_company_uniq"),
            models.CheckConstraint(condition=Q(code__regex=CODE_CHECK), name="inv_station_code"),
            models.CheckConstraint(condition=~Q(name=""), name="inv_station_name_required"),
        ]


class StorageLocation(UUIDModel, TimestampedModel):
    """Ubicación de inventario de una planta."""

    entity_type = "storage_location"

    company = _fk(Company, "empresa")
    plant = _fk(Plant, "planta")
    code = models.CharField("código", max_length=CODE_MAX)
    name = models.CharField("nombre", max_length=NAME_MAX)
    kind = models.CharField("tipo", max_length=20, choices=LocationKind.choices)
    line = _fk(ProductionLine, "línea", null=True, blank=True)
    equipment = models.OneToOneField(
        Equipment,
        verbose_name="recipiente",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    assigned_material = _fk(Material, "material asignado", null=True, blank=True)
    exclusive_material = models.BooleanField("solo recibe el material asignado", default=False)
    allow_negative = models.BooleanField("admite saldo negativo", default=False)
    is_active = models.BooleanField("activa", default=True)
    created_by = _actor("creada por")
    updated_by = _actor("modificada por")

    class Meta:
        verbose_name = "ubicación de inventario"
        verbose_name_plural = "ubicaciones de inventario"
        ordering = ["code"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint("plant", Lower("code"), name="inv_loc_code_uniq"),
            models.UniqueConstraint(fields=["id", "company"], name="inv_loc_id_company_uniq"),
            models.UniqueConstraint(fields=["id", "plant"], name="inv_loc_id_plant_uniq"),
            models.CheckConstraint(condition=Q(code__regex=CODE_CHECK), name="inv_loc_code"),
            models.CheckConstraint(condition=~Q(name=""), name="inv_loc_name_required"),
            _choices("inv_loc_kind_valid", "kind", LocationKind),
            models.CheckConstraint(
                condition=~Q(kind="line") | Q(line__isnull=False), name="inv_loc_line_required"
            ),
            models.CheckConstraint(
                condition=Q(kind="process") | Q(equipment__isnull=True),
                name="inv_loc_equipment_process",
            ),
            models.CheckConstraint(
                condition=Q(exclusive_material=False) | Q(assigned_material__isnull=False),
                name="inv_loc_exclusive_material",
            ),
            models.CheckConstraint(
                condition=Q(allow_negative=False) | Q(kind="line"),
                name="inv_loc_negative_line_only",
            ),
        ]
        indexes = [models.Index(fields=["plant", "kind"], name="inv_loc_plant_kind_idx")]


class TransferRoute(UUIDModel, TimestampedModel):
    """Ruta lógica entre dos ubicaciones. No guarda tags ni bits: su ejecución física es de
    HMI Lite o del SCADA."""

    entity_type = "transfer_route"

    company = _fk(Company, "empresa")
    plant = _fk(Plant, "planta")
    source = _fk(StorageLocation, "origen")
    target = _fk(StorageLocation, "destino")
    is_enabled = models.BooleanField("habilitada", default=True)
    updated_by = _actor("modificada por")

    class Meta:
        verbose_name = "ruta de traslado"
        verbose_name_plural = "rutas de traslado"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["source", "target"], name="inv_route_uniq"),
            models.CheckConstraint(condition=~Q(source=F("target")), name="inv_route_distinct"),
        ]


# --- Lotes y saldos -----------------------------------------------------------------------------


class InventoryLot(UUIDModel, TimestampedModel):
    """Lote de un material (o de un producto). ``source_batch`` enlaza un lote fabricado en
    planta para que la genealogía continúe a través de él."""

    entity_type = "inventory_lot"

    company = _fk(Company, "empresa")
    material = _fk(Material, "material", null=True, blank=True)
    product = _fk(Product, "producto", null=True, blank=True)
    lot_code = models.CharField("código de lote", max_length=LOT_CODE_MAX)
    owner = _fk(ThirdParty, "propietario", null=True, blank=True)
    expiry_date = models.DateField("vencimiento", null=True, blank=True)
    status = models.CharField(
        "estado", max_length=20, choices=LotStatus.choices, default=LotStatus.AVAILABLE
    )
    source_batch = _fk(Batch, "lote producido de origen", null=True, blank=True)
    created_by = _actor("creado por")
    updated_by = _actor("modificado por")

    class Meta:
        verbose_name = "lote de inventario"
        verbose_name_plural = "lotes de inventario"
        ordering = ["lot_code"]
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=Q(material__isnull=False, product__isnull=True)
                | Q(material__isnull=True, product__isnull=False),
                name="inv_lot_one_item",
            ),
            models.UniqueConstraint(
                "company",
                "material",
                Lower("lot_code"),
                condition=Q(material__isnull=False),
                name="inv_lot_material_code_uniq",
            ),
            models.UniqueConstraint(
                "company",
                "product",
                Lower("lot_code"),
                condition=Q(product__isnull=False),
                name="inv_lot_product_code_uniq",
            ),
            models.CheckConstraint(condition=Q(lot_code__regex=LOT_CHECK), name="inv_lot_code"),
            models.UniqueConstraint(fields=["id", "company"], name="inv_lot_id_company_uniq"),
            _choices("inv_lot_status_valid", "status", LotStatus),
        ]
        indexes = [models.Index(Lower("lot_code"), "company", name="inv_lot_code_idx")]


class InventoryBalance(UUIDModel):
    """Saldo de un lote en una ubicación, en la unidad base del material o producto. Solo lo
    escribe el disparador de ``InventoryMovement``."""

    company = _fk(Company, "empresa")
    plant = _fk(Plant, "planta")
    location = _fk(StorageLocation, "ubicación")
    lot = _fk(InventoryLot, "lote")
    quantity = _qty("cantidad", default=0)
    updated_at = models.DateTimeField("actualizado")

    class Meta:
        verbose_name = "saldo de inventario"
        verbose_name_plural = "saldos de inventario"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["location", "lot"], name="inv_balance_uniq"),
        ]
        indexes = [models.Index(fields=["plant", "lot"], name="inv_balance_plant_lot_idx")]


class InventoryMovement(UUIDModel):
    """Movimiento de solo inserción. ``quantity`` es positiva y está en la unidad base."""

    entity_type = "inventory_movement"

    company = _fk(Company, "empresa")
    plant = _fk(Plant, "planta")
    movement_type = models.CharField("tipo", max_length=20, choices=MovementType.choices)
    lot = _fk(InventoryLot, "lote")
    from_location = _fk(StorageLocation, "origen", null=True, blank=True)
    to_location = _fk(StorageLocation, "destino", null=True, blank=True)
    quantity = _qty("cantidad (unidad base)")
    entered_quantity = _qty("cantidad digitada")
    entered_uom = _fk(UnitOfMeasure, "unidad digitada")
    run = _fk(ProductionRun, "ejecución", null=True, blank=True)
    reverses = models.OneToOneField(
        "self",
        verbose_name="revierte a",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="reversed_by",
    )
    reason = models.CharField("motivo", max_length=TEXT_MAX, blank=True)
    reference = models.CharField("documento de referencia", max_length=REFERENCE_MAX, blank=True)
    source = models.CharField(
        "origen del registro", max_length=20, choices=Source.choices, default=Source.MANUAL
    )
    actor = _actor("registrado por")
    approved_by = _actor("autorizado por")
    created_at = models.DateTimeField("registrado", auto_now_add=True)

    class Meta:
        verbose_name = "movimiento de inventario"
        verbose_name_plural = "movimientos de inventario"
        ordering = ["-created_at"]
        default_permissions = ()
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name="inv_mov_qty_positive"),
            models.UniqueConstraint(fields=["id", "company"], name="inv_mov_id_company_uniq"),
            models.CheckConstraint(
                condition=Q(entered_quantity__gt=0), name="inv_mov_entered_positive"
            ),
            _choices("inv_mov_type_valid", "movement_type", MovementType),
            _choices("inv_mov_source_valid", "source", Source),
            models.CheckConstraint(
                condition=(
                    Q(
                        movement_type__in=[t.value for t in INBOUND],
                        from_location__isnull=True,
                        to_location__isnull=False,
                    )
                    | Q(
                        movement_type__in=[t.value for t in OUTBOUND],
                        from_location__isnull=False,
                        to_location__isnull=True,
                    )
                    | (
                        Q(
                            movement_type__in=[t.value for t in BETWEEN],
                            from_location__isnull=False,
                            to_location__isnull=False,
                        )
                        & ~Q(from_location=F("to_location"))
                    )
                    | Q(movement_type="reversal")
                ),
                name="inv_mov_locations",
            ),
            models.CheckConstraint(
                condition=~Q(movement_type="consumption") | Q(run__isnull=False),
                name="inv_mov_consumption_run",
            ),
            models.CheckConstraint(
                condition=Q(movement_type="reversal", reverses__isnull=False)
                | (~Q(movement_type="reversal") & Q(reverses__isnull=True)),
                name="inv_mov_reversal_target",
            ),
            models.CheckConstraint(
                condition=~Q(movement_type__in=["adjust_in", "adjust_out", "reversal"])
                | ~Q(reason=""),
                name="inv_mov_reason_required",
            ),
        ]
        indexes = [
            models.Index(fields=["plant", "created_at"], name="inv_mov_plant_created_idx"),
            models.Index(fields=["lot", "created_at"], name="inv_mov_lot_idx"),
            models.Index(fields=["run"], name="inv_mov_run_idx"),
        ]


# --- Consumos y genealogía ----------------------------------------------------------------------


class MaterialConsumption(UUIDModel):
    """Consumo de un lote contra una ejecución. Una corrección es otro consumo que lo revierte."""

    entity_type = "material_consumption"

    company = _fk(Company, "empresa")
    plant = _fk(Plant, "planta")
    run = models.ForeignKey(
        ProductionRun, verbose_name="ejecución", on_delete=models.PROTECT, related_name="+"
    )
    batch = _fk(Batch, "lote producido")
    requirement_line_no = models.PositiveIntegerField("línea del requerimiento", null=True)
    material = _fk(Material, "material")
    lot = _fk(InventoryLot, "lote consumido")
    location = _fk(StorageLocation, "ubicación")
    quantity = _qty("cantidad (unidad base)")
    entered_quantity = _qty("cantidad digitada")
    entered_uom = _fk(UnitOfMeasure, "unidad digitada")
    cycle_no = models.PositiveIntegerField("bache", null=True, blank=True)
    station_type = _fk(StationType, "tipo de estación", null=True, blank=True)
    source = models.CharField("origen", max_length=20, choices=Source.choices)
    requires_validation = models.BooleanField("espera validación", default=False)
    movement = models.OneToOneField(
        InventoryMovement, verbose_name="movimiento", on_delete=models.PROTECT, related_name="+"
    )
    reverses = models.OneToOneField(
        "self",
        verbose_name="revierte a",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="reversed_by",
    )
    exceptions = models.JSONField("excepciones autorizadas", default=list)
    exception_reason = models.CharField("motivo de la excepción", max_length=TEXT_MAX, blank=True)
    approved_by = _actor("autorizado por")
    reason = models.CharField("motivo de la corrección", max_length=TEXT_MAX, blank=True)
    recorded_by = _actor("registrado por")
    recorded_at = models.DateTimeField("registrado")

    class Meta:
        verbose_name = "consumo de material"
        verbose_name_plural = "consumos de material"
        ordering = ["recorded_at"]
        default_permissions = ()
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name="inv_cons_qty_positive"),
            models.UniqueConstraint(fields=["id", "company"], name="inv_cons_id_company_uniq"),
            _choices("inv_cons_source_valid", "source", Source),
            models.CheckConstraint(
                condition=Q(cycle_no__isnull=True) | Q(cycle_no__gte=1), name="inv_cons_cycle"
            ),
            models.CheckConstraint(
                condition=Q(exceptions=[])
                | (~Q(exception_reason="") & Q(approved_by__isnull=False)),
                name="inv_cons_exception_approved",
            ),
            models.CheckConstraint(
                condition=Q(reverses__isnull=True) | (~Q(reason="") & Q(approved_by__isnull=False)),
                name="inv_cons_reversal_reason",
            ),
        ]
        indexes = [
            models.Index(fields=["run", "recorded_at"], name="inv_cons_run_idx"),
            models.Index(fields=["lot"], name="inv_cons_lot_idx"),
        ]


class ConsumptionValidation(UUIDModel):
    """Validación de un consumo automático por un supervisor. No modifica el consumo."""

    company = _fk(Company, "empresa")
    consumption = models.OneToOneField(
        MaterialConsumption,
        verbose_name="consumo",
        on_delete=models.PROTECT,
        related_name="validation",
    )
    comment = models.CharField("comentario", max_length=TEXT_MAX, blank=True)
    validated_by = _actor("validado por", null=False, blank=False)
    validated_at = models.DateTimeField("validado")

    class Meta:
        verbose_name = "validación de consumo"
        verbose_name_plural = "validaciones de consumo"
        default_permissions = ()


class GenealogyLink(UUIDModel):
    """Vínculo lote consumido → lote producido. Una reversión agrega un vínculo con cantidad
    negativa; la cantidad neta es la suma."""

    company = _fk(Company, "empresa")
    source_lot = _fk(InventoryLot, "lote consumido")
    target_batch = _fk(Batch, "lote producido")
    quantity = _qty("cantidad (unidad base)")
    consumption = models.OneToOneField(
        MaterialConsumption, verbose_name="evento", on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField("registrado")

    class Meta:
        verbose_name = "vínculo de genealogía"
        verbose_name_plural = "vínculos de genealogía"
        default_permissions = ()
        constraints = [
            models.CheckConstraint(condition=~Q(quantity=0), name="inv_gen_qty_nonzero"),
        ]
        indexes = [
            models.Index(fields=["target_batch"], name="inv_gen_target_idx"),
            models.Index(fields=["source_lot"], name="inv_gen_source_idx"),
        ]
