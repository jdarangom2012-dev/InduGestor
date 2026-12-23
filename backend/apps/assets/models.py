"""Recursos industriales: tipos, equipos, nodos edge, dispositivos, señales y publicaciones.

Todo es **configuración lógica**. Ningún modelo guarda direcciones, puertos, registros, NodeId,
credenciales, valores leídos ni estado de conexión: eso pertenece a HMI Lite (Sprint 11 y 12).

Reglas que garantiza PostgreSQL además de los servicios (migraciones 0001 y 0002):

- Códigos únicos sin distinguir mayúsculas: tipo por empresa; capacidad por tipo; equipo, nodo
  y dispositivo por planta; señal por equipo.
- FK compuestas: tipo y planta de la misma empresa; área, línea, padre, reemplazo, nodo,
  dispositivo y señal de la misma planta; la línea pertenece al área seleccionada; el valor de
  capacidad usa una definición del tipo del equipo.
- Disparadores: árbol sin ciclos y con 10 niveles como máximo, ``retired`` definitivo, valores
  de capacidad tipados con unidad y límites, dispositivo de la señal asociado al equipo, mapeos
  solo en señales de estado con valores compatibles, y versiones publicadas inmutables.
"""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Lower

from apps.catalog.models import DECIMAL_DIGITS, DECIMAL_PLACES, Dimension, UnitOfMeasure
from apps.common.models import TimestampedModel, UUIDModel
from apps.organization.models import Area, Company, Plant, ProductionLine

CODE_MAX = 50
NAME_MAX = 150
DESCRIPTION_MAX = 2000
TEXT_VALUE_MAX = 500
PROFILE_REF_MAX = 120
RAW_VALUE_MAX = 100
MAX_DEPTH = 10
SCHEMA_VERSION = 1

# Letras, números, punto, guion, guion bajo y barra; sin barra inicial ni «..».
PROFILE_REF_REGEX = r"^[A-Za-z0-9._-][A-Za-z0-9._/-]*$"

PERMISSIONS = [
    ("view_resources", "Consultar equipos, tipos usados, dispositivos y señales"),
    ("manage_equipment_types", "Administrar tipos de equipo y sus capacidades"),
    ("manage_equipment", "Administrar equipos y valores de capacidad"),
    ("manage_devices", "Administrar nodos edge, dispositivos lógicos y asociaciones"),
    ("manage_signals", "Administrar señales lógicas"),
    ("validate_configuration", "Validar la configuración de una planta"),
    ("publish_configuration", "Publicar la configuración de una planta"),
    ("view_configuration_history", "Consultar versiones publicadas e historial"),
    ("view_diagnostics", "Consultar el diagnóstico estático"),
]


class DataType(models.TextChoices):
    DECIMAL = "decimal", "Decimal"
    INTEGER = "integer", "Entero"
    BOOLEAN = "boolean", "Sí / No"
    TEXT = "text", "Texto"


class Criticality(models.TextChoices):
    LOW = "low", "Baja"
    MEDIUM = "medium", "Media"
    HIGH = "high", "Alta"
    CRITICAL = "critical", "Crítica"


class EquipmentStatus(models.TextChoices):
    DRAFT = "draft", "Borrador"
    ACTIVE = "active", "Activo"
    OUT_OF_SERVICE = "out_of_service", "Fuera de servicio"
    RETIRED = "retired", "Retirado"


class NodeStatus(models.TextChoices):
    PLANNED = "planned", "Planificado"
    INSTALLED = "installed", "Instalado"
    SUSPENDED = "suspended", "Suspendido"
    RETIRED = "retired", "Retirado"


class DeviceStatus(models.TextChoices):
    DRAFT = "draft", "Borrador"
    ACTIVE = "active", "Activo"
    SUSPENDED = "suspended", "Suspendido"
    RETIRED = "retired", "Retirado"


class PlannedDriver(models.TextChoices):
    UNASSIGNED = "unassigned", "Sin asignar"
    SIMULATOR = "simulator", "Simulador"
    MODBUS_TCP = "modbus_tcp", "Modbus TCP"
    OPCUA = "opcua", "OPC UA"


class AssociationRole(models.TextChoices):
    PRIMARY = "primary", "Principal"
    SECONDARY = "secondary", "Secundario"
    MONITORING = "monitoring", "Monitoreo"


class SignalPurpose(models.TextChoices):
    MEASUREMENT = "measurement", "Medición"
    STATE = "state", "Estado"
    COUNTER = "counter", "Contador"
    SETPOINT = "setpoint", "Consigna"
    COMMAND_REQUEST = "command_request", "Solicitud de comando"
    ALARM_SOURCE = "alarm_source", "Fuente de alarma"
    QUALITY = "quality", "Calidad"
    OTHER = "other", "Otro"


class SignalType(models.TextChoices):
    BOOLEAN = "boolean", "Sí / No"
    INTEGER = "integer", "Entero"
    DECIMAL = "decimal", "Decimal"
    STRING = "string", "Texto"
    DATETIME = "datetime", "Fecha y hora"


class StateCategory(models.TextChoices):
    UNKNOWN = "unknown", "Desconocido"
    AVAILABLE = "available", "Disponible"
    PRODUCTIVE = "productive", "Productivo"
    UNAVAILABLE = "unavailable", "No disponible"
    FAULT = "fault", "Falla"
    PLANNED = "planned", "Planificado"


class VersionStatus(models.TextChoices):
    PUBLISHED = "published", "Publicada"
    SUPERSEDED = "superseded", "Reemplazada"


NUMERIC_TYPES = ("decimal", "integer")
STATE_TYPES = ("boolean", "integer", "string")
UOM_PURPOSES = ("measurement", "counter", "setpoint")


# --- Restricciones reutilizables ---------------------------------------------------------------


def _choices(name: str, field: str, choices: type[models.TextChoices]) -> models.CheckConstraint:
    return models.CheckConstraint(condition=Q(**{f"{field}__in": list(choices.values)}), name=name)


def _code(prefix: str) -> models.CheckConstraint:
    """Mismo juego de caracteres que ``catalog.validators.clean_code``."""
    return models.CheckConstraint(
        condition=Q(code__regex=rf"^[[:alnum:]_./-]{{1,{CODE_MAX}}}$"),
        name=f"{prefix}_code_valid",
    )


def _name(prefix: str) -> models.CheckConstraint:
    return models.CheckConstraint(
        condition=Q(name__regex=rf"^[^\s](.{{0,{NAME_MAX - 2}}}[^\s])?$"),
        name=f"{prefix}_name_valid",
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


class AssetModel(UUIDModel, TimestampedModel):
    created_by = _actor("creado por")
    updated_by = _actor("modificado por")

    entity_type: str = ""

    class Meta:
        abstract = True


class NamedAsset(AssetModel):
    code = models.CharField("código", max_length=CODE_MAX)
    name = models.CharField("nombre", max_length=NAME_MAX)
    description = models.TextField("descripción", max_length=DESCRIPTION_MAX, blank=True)

    class Meta:
        abstract = True

    def __str__(self) -> str:
        return f"{self.code} · {self.name}"


# --- Tipos y definiciones de capacidad ----------------------------------------------------------


class EquipmentType(NamedAsset):
    entity_type = "equipment_type"

    company = models.ForeignKey(
        Company, verbose_name="empresa", on_delete=models.PROTECT, related_name="+"
    )
    is_active = models.BooleanField("activo", default=True)

    class Meta:
        verbose_name = "tipo de equipo"
        verbose_name_plural = "tipos de equipo"
        ordering = ["code"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint("company", Lower("code"), name="ast_type_code_ci_uniq"),
            models.UniqueConstraint(fields=["id", "company"], name="ast_type_id_company_uniq"),
            _code("ast_type"),
            _name("ast_type"),
        ]
        indexes = [models.Index(fields=["company", "is_active"], name="ast_type_company_idx")]


class EquipmentTypeCapability(NamedAsset):
    """Qué se captura en los equipos de un tipo. Definición relacional, nunca JSON Schema."""

    entity_type = "type_capability"

    equipment_type = models.ForeignKey(
        EquipmentType,
        verbose_name="tipo de equipo",
        on_delete=models.PROTECT,
        related_name="capabilities",
    )
    data_type = models.CharField("tipo de dato", max_length=10, choices=DataType.choices)
    unit_dimension = models.ForeignKey(
        Dimension,
        verbose_name="dimensión",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    required = models.BooleanField("obligatoria", default=False)
    minimum_value = models.DecimalField(
        "mínimo", max_digits=DECIMAL_DIGITS, decimal_places=DECIMAL_PLACES, null=True, blank=True
    )
    maximum_value = models.DecimalField(
        "máximo", max_digits=DECIMAL_DIGITS, decimal_places=DECIMAL_PLACES, null=True, blank=True
    )
    sort_order = models.PositiveIntegerField("orden", default=0)
    is_active = models.BooleanField("activa", default=True)

    class Meta:
        verbose_name = "definición de capacidad"
        verbose_name_plural = "definiciones de capacidad"
        ordering = ["sort_order", "code"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint("equipment_type", Lower("code"), name="ast_cap_code_ci_uniq"),
            # Destino de la FK compuesta de los valores.
            models.UniqueConstraint(fields=["id", "equipment_type"], name="ast_cap_id_type_uniq"),
            _code("ast_cap"),
            _name("ast_cap"),
            _choices("ast_cap_data_type_valid", "data_type", DataType),
            models.CheckConstraint(
                condition=Q(data_type__in=NUMERIC_TYPES)
                | Q(
                    unit_dimension__isnull=True,
                    minimum_value__isnull=True,
                    maximum_value__isnull=True,
                ),
                name="ast_cap_numeric_only",
            ),
            models.CheckConstraint(
                condition=Q(minimum_value__isnull=True)
                | Q(maximum_value__isnull=True)
                | Q(minimum_value__lte=F("maximum_value")),
                name="ast_cap_range_valid",
            ),
        ]


# --- Equipos ------------------------------------------------------------------------------------


class Equipment(NamedAsset):
    entity_type = "equipment"

    plant = models.ForeignKey(
        Plant, verbose_name="planta", on_delete=models.PROTECT, related_name="+"
    )
    # Copia de plant.company verificada por FK compuesta: exige un tipo de la misma empresa.
    company = models.ForeignKey(
        Company, verbose_name="empresa", on_delete=models.PROTECT, related_name="+", editable=False
    )
    area = models.ForeignKey(
        Area, verbose_name="área", on_delete=models.PROTECT, related_name="equipment"
    )
    line = models.ForeignKey(
        ProductionLine,
        verbose_name="línea",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="equipment",
    )
    parent = models.ForeignKey(
        "self",
        verbose_name="equipo padre",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="children",
    )
    equipment_type = models.ForeignKey(
        EquipmentType, verbose_name="tipo", on_delete=models.PROTECT, related_name="equipment"
    )
    criticality = models.CharField(
        "criticidad", max_length=10, choices=Criticality.choices, default=Criticality.MEDIUM
    )
    lifecycle_status = models.CharField(
        "estado administrativo",
        max_length=20,
        choices=EquipmentStatus.choices,
        default=EquipmentStatus.DRAFT,
    )
    replaced_by = models.ForeignKey(
        "self",
        verbose_name="reemplazado por",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="replaces",
    )
    manufacturer = models.CharField("fabricante", max_length=120, blank=True)
    model = models.CharField("modelo", max_length=120, blank=True)
    serial_number = models.CharField("número de serie", max_length=120, blank=True)
    asset_tag = models.CharField("placa de activo", max_length=80, blank=True)
    installation_date = models.DateField("fecha de instalación", null=True, blank=True)
    # Sprint 07 (ADR-0005): capacidad nominal por ciclo de un equipo de proceso por lotes.
    cycle_capacity = models.DecimalField(
        "capacidad por ciclo",
        max_digits=DECIMAL_DIGITS,
        decimal_places=DECIMAL_PLACES,
        null=True,
        blank=True,
    )
    cycle_capacity_uom = models.ForeignKey(
        UnitOfMeasure,
        verbose_name="unidad de la capacidad por ciclo",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    # Sprint 08 (ADR-0005): recipiente de almacenamiento (tolva, silo, tanque) y su capacidad
    # máxima. Lo usa el inventario como ubicación de proceso.
    storage_capacity = models.DecimalField(
        "capacidad de almacenamiento",
        max_digits=DECIMAL_DIGITS,
        decimal_places=DECIMAL_PLACES,
        null=True,
        blank=True,
    )
    storage_capacity_uom = models.ForeignKey(
        UnitOfMeasure,
        verbose_name="unidad de la capacidad de almacenamiento",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )

    class Meta:
        verbose_name = "equipo"
        verbose_name_plural = "equipos"
        ordering = ["code"]
        default_permissions = ()
        permissions = PERMISSIONS
        constraints = [
            models.UniqueConstraint("plant", Lower("code"), name="ast_eq_code_ci_uniq"),
            models.UniqueConstraint(fields=["id", "plant"], name="ast_eq_id_plant_uniq"),
            models.UniqueConstraint(fields=["id", "equipment_type"], name="ast_eq_id_type_uniq"),
            models.UniqueConstraint(
                "plant",
                Lower("serial_number"),
                condition=~Q(serial_number=""),
                name="ast_eq_serial_ci_uniq",
            ),
            models.UniqueConstraint(
                "plant",
                Lower("asset_tag"),
                condition=~Q(asset_tag=""),
                name="ast_eq_asset_tag_ci_uniq",
            ),
            _code("ast_eq"),
            _name("ast_eq"),
            _choices("ast_eq_criticality_valid", "criticality", Criticality),
            _choices("ast_eq_status_valid", "lifecycle_status", EquipmentStatus),
            models.CheckConstraint(
                condition=Q(parent__isnull=True) | ~Q(parent=F("id")), name="ast_eq_not_own_parent"
            ),
            models.CheckConstraint(
                condition=Q(replaced_by__isnull=True)
                | (Q(lifecycle_status="retired") & ~Q(replaced_by=F("id"))),
                name="ast_eq_replaced_only_retired",
            ),
            models.CheckConstraint(
                condition=Q(cycle_capacity__isnull=True, cycle_capacity_uom__isnull=True)
                | Q(cycle_capacity__gt=0, cycle_capacity_uom__isnull=False),
                name="ast_eq_cycle_capacity",
            ),
            models.CheckConstraint(
                condition=Q(storage_capacity__isnull=True, storage_capacity_uom__isnull=True)
                | Q(storage_capacity__gt=0, storage_capacity_uom__isnull=False),
                name="ast_eq_storage_capacity",
            ),
        ]
        indexes = [
            models.Index(fields=["plant", "lifecycle_status"], name="ast_eq_plant_status_idx"),
            models.Index(fields=["plant", "name"], name="ast_eq_plant_name_idx"),
            models.Index(fields=["plant", "area", "line"], name="ast_eq_location_idx"),
        ]

    def save(self, *args: object, **kwargs: object) -> None:
        if self.plant_id:
            self.company_id = self.plant.company_id
        super().save(*args, **kwargs)  # type: ignore[arg-type]


class EquipmentCapabilityValue(AssetModel):
    """Valor de una capacidad, en la columna que corresponde al tipo de dato de la definición."""

    entity_type = "equipment_capability"

    equipment = models.ForeignKey(
        Equipment, verbose_name="equipo", on_delete=models.PROTECT, related_name="capability_values"
    )
    definition = models.ForeignKey(
        EquipmentTypeCapability,
        verbose_name="definición",
        on_delete=models.PROTECT,
        related_name="values",
    )
    # Tipo común del equipo y de la definición (dos FK compuestas lo verifican).
    equipment_type = models.ForeignKey(
        EquipmentType, verbose_name="tipo de equipo", on_delete=models.PROTECT, related_name="+"
    )
    value_number = models.DecimalField(
        "valor numérico",
        max_digits=DECIMAL_DIGITS,
        decimal_places=DECIMAL_PLACES,
        null=True,
        blank=True,
    )
    value_boolean = models.BooleanField("valor sí/no", null=True, blank=True)
    value_text = models.CharField(
        "valor de texto", max_length=TEXT_VALUE_MAX, null=True, blank=True
    )
    uom = models.ForeignKey(
        UnitOfMeasure,
        verbose_name="unidad",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )

    class Meta:
        verbose_name = "valor de capacidad"
        verbose_name_plural = "valores de capacidad"
        ordering = ["definition__sort_order", "definition__code"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["equipment", "definition"], name="ast_val_one_per_definition"
            ),
            models.CheckConstraint(
                condition=Q(
                    value_number__isnull=False, value_boolean__isnull=True, value_text__isnull=True
                )
                | Q(
                    value_number__isnull=True,
                    value_boolean__isnull=False,
                    value_text__isnull=True,
                    uom__isnull=True,
                )
                | Q(
                    value_number__isnull=True,
                    value_boolean__isnull=True,
                    value_text__isnull=False,
                    uom__isnull=True,
                ),
                name="ast_val_exactly_one",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.equipment_id} · {self.definition_id}"


class EquipmentStateDefinition(UUIDModel):
    """Significado normalizado de un estado. Catálogo global; no es el estado actual."""

    entity_type = "equipment_state"

    code = models.CharField("código", max_length=30, unique=True)
    name = models.CharField("nombre", max_length=100)
    category = models.CharField("categoría", max_length=20, choices=StateCategory.choices)
    sort_order = models.PositiveSmallIntegerField("orden", default=0)

    class Meta:
        verbose_name = "estado normalizado"
        verbose_name_plural = "estados normalizados"
        ordering = ["sort_order", "code"]
        default_permissions = ()
        constraints = [_choices("ast_state_category_valid", "category", StateCategory)]

    def __str__(self) -> str:
        return self.name


# --- Nodos, dispositivos y asociaciones ----------------------------------------------------------


class EdgeNodeDefinition(NamedAsset):
    """Lugar lógico donde se instalará HMI Lite. Sin host, IP, puerto ni credenciales."""

    entity_type = "edge_node"

    plant = models.ForeignKey(
        Plant, verbose_name="planta", on_delete=models.PROTECT, related_name="+"
    )
    # Identificador público y aleatorio; no autentica nada.
    installation_key = models.UUIDField(
        "identificador de instalación", default=uuid.uuid4, unique=True, editable=False
    )
    location_description = models.CharField("ubicación física", max_length=250, blank=True)
    lifecycle_status = models.CharField(
        "estado administrativo",
        max_length=20,
        choices=NodeStatus.choices,
        default=NodeStatus.PLANNED,
    )

    class Meta:
        verbose_name = "nodo edge lógico"
        verbose_name_plural = "nodos edge lógicos"
        ordering = ["code"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint("plant", Lower("code"), name="ast_node_code_ci_uniq"),
            models.UniqueConstraint(fields=["id", "plant"], name="ast_node_id_plant_uniq"),
            _code("ast_node"),
            _name("ast_node"),
            _choices("ast_node_status_valid", "lifecycle_status", NodeStatus),
        ]


class DeviceDefinition(NamedAsset):
    """Dispositivo previsto. ``planned_driver`` es una intención: no instala ni prueba nada."""

    entity_type = "device"

    plant = models.ForeignKey(
        Plant, verbose_name="planta", on_delete=models.PROTECT, related_name="+"
    )
    edge_node = models.ForeignKey(
        EdgeNodeDefinition,
        verbose_name="nodo edge",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="devices",
    )
    planned_driver = models.CharField(
        "driver previsto",
        max_length=20,
        choices=PlannedDriver.choices,
        default=PlannedDriver.UNASSIGNED,
    )
    # Referencia opaca a un perfil local de HMI Lite. Nunca sale completa de la API.
    connection_profile_ref = models.CharField(
        "referencia de perfil", max_length=PROFILE_REF_MAX, blank=True
    )
    # Aumenta al cambiar la referencia: permite detectar el cambio sin revelar el valor.
    profile_revision = models.PositiveIntegerField("revisión del perfil", default=0)
    enabled_requested = models.BooleanField("habilitación solicitada", default=False)
    lifecycle_status = models.CharField(
        "estado administrativo",
        max_length=20,
        choices=DeviceStatus.choices,
        default=DeviceStatus.DRAFT,
    )

    class Meta:
        verbose_name = "dispositivo lógico"
        verbose_name_plural = "dispositivos lógicos"
        ordering = ["code"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint("plant", Lower("code"), name="ast_dev_code_ci_uniq"),
            models.UniqueConstraint(fields=["id", "plant"], name="ast_dev_id_plant_uniq"),
            _code("ast_dev"),
            _name("ast_dev"),
            _choices("ast_dev_driver_valid", "planned_driver", PlannedDriver),
            _choices("ast_dev_status_valid", "lifecycle_status", DeviceStatus),
            models.CheckConstraint(
                condition=Q(connection_profile_ref="")
                | (
                    Q(connection_profile_ref__regex=PROFILE_REF_REGEX)
                    & ~Q(connection_profile_ref__contains="..")
                ),
                name="ast_dev_profile_ref_valid",
            ),
        ]
        indexes = [
            models.Index(fields=["plant", "lifecycle_status"], name="ast_dev_plant_status_idx")
        ]


class EquipmentDeviceAssociation(AssetModel):
    entity_type = "device_association"

    plant = models.ForeignKey(
        Plant, verbose_name="planta", on_delete=models.PROTECT, related_name="+"
    )
    equipment = models.ForeignKey(
        Equipment,
        verbose_name="equipo",
        on_delete=models.PROTECT,
        related_name="device_associations",
    )
    device = models.ForeignKey(
        DeviceDefinition,
        verbose_name="dispositivo",
        on_delete=models.PROTECT,
        related_name="equipment_associations",
    )
    role = models.CharField("rol", max_length=20, choices=AssociationRole.choices)
    is_active = models.BooleanField("activa", default=True)

    class Meta:
        verbose_name = "asociación equipo-dispositivo"
        verbose_name_plural = "asociaciones equipo-dispositivo"
        ordering = ["equipment", "role", "created_at"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["equipment", "device", "role"],
                condition=Q(is_active=True),
                name="ast_assoc_active_uniq",
            ),
            models.UniqueConstraint(
                fields=["equipment"],
                condition=Q(is_active=True, role="primary"),
                name="ast_assoc_one_primary",
            ),
            _choices("ast_assoc_role_valid", "role", AssociationRole),
        ]

    def __str__(self) -> str:
        return f"{self.equipment_id} ↔ {self.device_id} ({self.role})"


# --- Señales lógicas ----------------------------------------------------------------------------


class LogicalSignal(NamedAsset):
    """Intención de una señal. Sin dirección, registro, NodeId, protocolo ni valor actual."""

    entity_type = "logical_signal"

    plant = models.ForeignKey(
        Plant, verbose_name="planta", on_delete=models.PROTECT, related_name="+"
    )
    equipment = models.ForeignKey(
        Equipment, verbose_name="equipo", on_delete=models.PROTECT, related_name="signals"
    )
    purpose = models.CharField("propósito", max_length=20, choices=SignalPurpose.choices)
    data_type = models.CharField("tipo de dato", max_length=10, choices=SignalType.choices)
    uom = models.ForeignKey(
        UnitOfMeasure,
        verbose_name="unidad",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    dimensionless_reason = models.CharField(
        "justificación de magnitud adimensional", max_length=250, blank=True
    )
    device_definition = models.ForeignKey(
        DeviceDefinition,
        verbose_name="dispositivo previsto",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="signals",
    )
    # Necesidad futura documentada. Ninguna versión del Sprint 04 habilita escritura.
    writable_requested = models.BooleanField("escritura solicitada", default=False)
    is_required_for_operation = models.BooleanField("requerida para operar", default=False)
    is_active = models.BooleanField("activa", default=True)

    class Meta:
        verbose_name = "señal lógica"
        verbose_name_plural = "señales lógicas"
        ordering = ["code"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint("equipment", Lower("code"), name="ast_sig_code_ci_uniq"),
            _code("ast_sig"),
            _name("ast_sig"),
            _choices("ast_sig_purpose_valid", "purpose", SignalPurpose),
            _choices("ast_sig_data_type_valid", "data_type", SignalType),
            models.CheckConstraint(
                condition=~Q(purpose="state") | Q(data_type__in=STATE_TYPES),
                name="ast_sig_state_data_type",
            ),
            models.CheckConstraint(
                condition=~Q(purpose="command_request") | Q(writable_requested=True),
                name="ast_sig_command_writable",
            ),
            models.CheckConstraint(
                condition=Q(uom__isnull=True)
                | Q(data_type__in=NUMERIC_TYPES, dimensionless_reason=""),
                name="ast_sig_uom_numeric",
            ),
            models.CheckConstraint(
                condition=~Q(purpose__in=UOM_PURPOSES)
                | ~Q(data_type__in=NUMERIC_TYPES)
                | Q(uom__isnull=False)
                | ~Q(dimensionless_reason=""),
                name="ast_sig_uom_required",
            ),
        ]
        indexes = [
            models.Index(fields=["plant", "is_active"], name="ast_sig_plant_active_idx"),
            models.Index(fields=["plant", "purpose"], name="ast_sig_plant_purpose_idx"),
        ]

    @property
    def effective_writable(self) -> bool:
        """Siempre falso: el Sprint 04 no habilita escrituras."""
        return False


class SignalStateMapping(AssetModel):
    entity_type = "state_mapping"

    logical_signal = models.ForeignKey(
        LogicalSignal,
        verbose_name="señal",
        on_delete=models.PROTECT,
        related_name="state_mappings",
    )
    raw_value = models.CharField("valor lógico", max_length=RAW_VALUE_MAX)
    state_definition = models.ForeignKey(
        EquipmentStateDefinition,
        verbose_name="estado normalizado",
        on_delete=models.PROTECT,
        related_name="+",
    )
    label = models.CharField("etiqueta", max_length=100, blank=True)
    is_active = models.BooleanField("activo", default=True)

    class Meta:
        verbose_name = "mapeo de estado"
        verbose_name_plural = "mapeos de estado"
        ordering = ["logical_signal", "raw_value"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                "logical_signal",
                Lower("raw_value"),
                condition=Q(is_active=True),
                name="ast_map_raw_value_uniq",
            ),
            models.CheckConstraint(condition=~Q(raw_value=""), name="ast_map_raw_value_present"),
        ]

    def __str__(self) -> str:
        return f"{self.raw_value} → {self.state_definition_id}"


# --- Configuración publicable --------------------------------------------------------------------


class PlantConfiguration(AssetModel):
    """Estado del borrador de una planta. Su fila serializa todas las escrituras de la planta."""

    entity_type = "plant_configuration"

    plant = models.OneToOneField(
        Plant, verbose_name="planta", on_delete=models.PROTECT, related_name="+"
    )
    draft_revision = models.PositiveBigIntegerField("revisión del borrador", default=0)
    dirty = models.BooleanField("con cambios sin publicar", default=False)
    last_published_version = models.ForeignKey(
        "PlantConfigurationVersion",
        verbose_name="última versión publicada",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )

    class Meta:
        verbose_name = "configuración de planta"
        verbose_name_plural = "configuraciones de planta"
        default_permissions = ()

    def __str__(self) -> str:
        return f"Borrador r{self.draft_revision} de {self.plant_id}"


class VersionQuerySet(models.QuerySet["PlantConfigurationVersion"]):
    def update(self, **kwargs: object) -> int:
        raise PermissionError("Las versiones publicadas son inmutables.")

    def delete(self) -> tuple[int, dict[str, int]]:
        raise PermissionError("Las versiones publicadas son inmutables.")

    def supersede(self) -> int:
        """Única transición permitida (también por el disparador de PostgreSQL)."""
        return super().update(status=VersionStatus.SUPERSEDED)


class PlantConfigurationVersion(UUIDModel):
    """Snapshot lógico inmutable. Publicar no sincroniza ni activa ningún dispositivo."""

    entity_type = "configuration_version"

    plant = models.ForeignKey(
        Plant, verbose_name="planta", on_delete=models.PROTECT, related_name="+"
    )
    version_number = models.PositiveIntegerField("versión")
    schema_version = models.PositiveSmallIntegerField("versión del esquema", default=SCHEMA_VERSION)
    status = models.CharField(
        "estado",
        max_length=12,
        choices=VersionStatus.choices,
        default=VersionStatus.PUBLISHED,
    )
    snapshot = models.JSONField("snapshot")
    sha256 = models.CharField("SHA-256", max_length=64)
    change_summary = models.TextField("resumen de cambios", max_length=1000)
    published_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="publicada por",
        on_delete=models.PROTECT,
        related_name="+",
    )
    published_at = models.DateTimeField("publicada el")
    source_draft_revision = models.PositiveBigIntegerField("revisión de origen")
    correlation_id = models.CharField("id de correlación", max_length=64, blank=True)

    objects = VersionQuerySet.as_manager()

    class Meta:
        verbose_name = "versión publicada"
        verbose_name_plural = "versiones publicadas"
        ordering = ["-version_number"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["plant", "version_number"], name="ast_ver_number_uniq"),
            models.UniqueConstraint(fields=["id", "plant"], name="ast_ver_id_plant_uniq"),
            models.UniqueConstraint(
                fields=["plant"], condition=Q(status="published"), name="ast_ver_one_published"
            ),
            _choices("ast_ver_status_valid", "status", VersionStatus),
            models.CheckConstraint(
                condition=Q(version_number__gte=1), name="ast_ver_number_positive"
            ),
            models.CheckConstraint(
                condition=Q(sha256__regex=r"^[0-9a-f]{64}$"), name="ast_ver_sha256_valid"
            ),
            models.CheckConstraint(
                condition=Q(change_summary__regex=r"^.{10,}$"), name="ast_ver_summary_length"
            ),
        ]

    def __str__(self) -> str:
        return f"v{self.version_number} ({self.status})"

    def save(self, *args: object, **kwargs: object) -> None:
        if not self._state.adding:
            raise PermissionError("Las versiones publicadas son inmutables.")
        super().save(*args, **kwargs)  # type: ignore[arg-type]

    def delete(self, *args: object, **kwargs: object) -> tuple[int, dict[str, int]]:
        raise PermissionError("Las versiones publicadas son inmutables.")
