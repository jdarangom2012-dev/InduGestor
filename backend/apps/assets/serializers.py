"""Serializadores de recursos industriales: formato de entrada y salida (reglas en ``services``).

- Un campo no reconocido, de solo lectura o inmutable en el cuerpo responde 400: nunca se
  ignora. Así ningún ``host``, ``ip`` o ``password`` pasa inadvertido.
- Una referencia ajena o inexistente responde 400 con el mismo mensaje neutral.
- ``connection_profile_ref`` es solo de escritura; la lectura indica si está configurado.
"""

from decimal import Decimal
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Model
from rest_framework import serializers

from apps.catalog.models import DECIMAL_DIGITS, DECIMAL_PLACES, Dimension, UnitOfMeasure
from apps.catalog.serializers import CodeField, company_ref, ref, unit_ref, user_name
from apps.catalog.validators import clean_reason
from apps.organization.models import Area, Company, Plant, ProductionLine
from apps.organization.scope import get_scope

from . import access as perms
from .access import get_access
from .configuration import capability_value, decimal_text
from .models import (
    DESCRIPTION_MAX,
    NAME_MAX,
    RAW_VALUE_MAX,
    TEXT_VALUE_MAX,
    DeviceDefinition,
    EdgeNodeDefinition,
    Equipment,
    EquipmentCapabilityValue,
    EquipmentDeviceAssociation,
    EquipmentStateDefinition,
    EquipmentType,
    EquipmentTypeCapability,
    LogicalSignal,
    PlantConfigurationVersion,
    SignalStateMapping,
)
from .validators import clean_line, clean_paragraph, clean_profile_ref, redacted_profile

NOT_VISIBLE = "No existe o no tienes acceso."
UNKNOWN = "Campo no reconocido o no modificable."


def _django(error: DjangoValidationError) -> serializers.ValidationError:
    return serializers.ValidationError(list(error.messages))


class StrictMixin:
    """Rechaza todo campo del cuerpo que no se pueda escribir en esta operación."""

    def to_internal_value(self, data: Any) -> Any:
        if isinstance(data, dict):
            writable = {
                name
                for name, item in self.fields.items()  # type: ignore[attr-defined]
                if not item.read_only
            }
            unknown = sorted(str(name) for name in data if name not in writable)
            if unknown:
                raise serializers.ValidationError({name[:80]: [UNKNOWN] for name in unknown[:20]})
        return super().to_internal_value(data)  # type: ignore[misc]


class LineField(serializers.CharField):
    """Texto de una línea sin marcado, direcciones ni credenciales."""

    def __init__(self, max_text: int, **kwargs: Any) -> None:
        self.max_text = max_text
        kwargs.setdefault("allow_blank", not kwargs.get("required", True))
        super().__init__(**kwargs)

    def clean(self, text: str) -> str:
        return clean_line(text, self.max_text)

    def to_internal_value(self, data: Any) -> str:
        if not isinstance(data, str):
            raise serializers.ValidationError("Escribe un texto.")
        if self.allow_blank and not data.strip():
            return ""
        try:
            return self.clean(data)
        except DjangoValidationError as error:
            raise _django(error) from None


class ParagraphField(LineField):
    def clean(self, text: str) -> str:
        return clean_paragraph(text, self.max_text, required=not self.allow_blank)


class ProfileRefField(serializers.CharField):
    def to_internal_value(self, data: Any) -> str:
        if not isinstance(data, str):
            raise serializers.ValidationError("Escribe un texto.")
        try:
            return clean_profile_ref(data)
        except DjangoValidationError as error:
            raise _django(error) from None


class StrictBoolean(serializers.BooleanField):
    def to_internal_value(self, data: Any) -> bool:
        if not isinstance(data, bool):
            raise serializers.ValidationError("Usa true o false.")
        return data


class NumberField(serializers.DecimalField):
    """Número exacto: texto decimal o entero. Nunca pasa por ``float``."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(max_digits=DECIMAL_DIGITS, decimal_places=DECIMAL_PLACES, **kwargs)

    def to_internal_value(self, data: Any) -> Decimal:
        if isinstance(data, bool | float):
            raise serializers.ValidationError("Escribe un número.")
        return super().to_internal_value(data)

    def to_representation(self, value: Any) -> Any:
        return decimal_text(Decimal(value)) if value is not None else None


class Visible(serializers.PrimaryKeyRelatedField):  # type: ignore[type-arg]
    """Referencia por UUID limitada a lo visible para el usuario."""

    default_error_messages = {
        "does_not_exist": NOT_VISIBLE,
        "incorrect_type": "Identificador no válido.",
        "required": "Este campo es obligatorio.",
    }

    def __init__(self, model: type[Model], **kwargs: Any) -> None:
        self.model = model
        kwargs.setdefault("queryset", model._default_manager.none())
        kwargs.setdefault("pk_field", serializers.UUIDField())
        super().__init__(**kwargs)

    def get_queryset(self) -> Any:
        request = self.context.get("request")
        if request is None:
            return self.model._default_manager.none()
        if self.model in (Company, Plant, Area, ProductionLine):
            return get_scope(request).visible(self.model)
        access = get_access(request)
        queryset = self.model._default_manager.all()
        if self.model is UnitOfMeasure:
            return queryset if access.can_view_any() else queryset.none()
        if self.model is EquipmentType:
            return queryset.filter(access.types_q())
        return queryset.filter(access.visible_q())


class AssetSerializer(StrictMixin, serializers.ModelSerializer[Any]):
    """Base: código inmutable, textos revisados, responsables y capacidades de la fila."""

    created_by = serializers.SerializerMethodField()
    updated_by = serializers.SerializerMethodField()
    capabilities = serializers.SerializerMethodField()

    immutable: tuple[str, ...] = ("code", "plant")
    manage_perm: str = ""

    def get_fields(self) -> dict[str, Any]:
        fields = super().get_fields()
        if self.instance is not None and not isinstance(self.instance, list | tuple):
            for name in self.immutable:
                if name in fields:
                    fields[name].read_only = True
                    fields[name].required = False
        return fields

    def get_created_by(self, obj: Any) -> str:
        return user_name(obj.created_by)

    def get_updated_by(self, obj: Any) -> str:
        return user_name(obj.updated_by)

    def plant_of(self, obj: Any) -> Any:
        return obj.plant

    def can_manage(self, obj: Any) -> bool:
        return get_access(self.context["request"]).can_in_plant(
            self.manage_perm, self.plant_of(obj)
        )

    def can_view_history(self, obj: Any) -> bool:
        return get_access(self.context["request"]).can_in_plant(
            perms.VIEW_HISTORY, self.plant_of(obj)
        )

    def get_capabilities(self, obj: Any) -> dict[str, bool]:
        return {"change": self.can_manage(obj), "view_history": self.can_view_history(obj)}


COMMON = ["created_at", "updated_at", "created_by", "updated_by", "capabilities"]
READ_ONLY = ["id", "is_active", "lifecycle_status", "created_at", "updated_at"]


class ReasonSerializer(StrictMixin, serializers.Serializer[None]):
    reason = serializers.CharField(allow_blank=True)

    def validate_reason(self, value: str) -> str:
        try:
            return clean_paragraph(clean_reason(value), 500, required=True)
        except DjangoValidationError as error:
            raise _django(error) from None


class TransitionSerializer(ReasonSerializer):
    target_status = serializers.ChoiceField(choices=[])
    reason = serializers.CharField(allow_blank=True, required=False, default="")

    def __init__(self, *args: Any, choices: list[tuple[str, str]], **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["target_status"] = serializers.ChoiceField(choices=choices)

    def validate_reason(self, value: str) -> str:
        # Vacío: el servicio decide (solo «borrador → activo» lo permite).
        return super().validate_reason(value) if value.strip() else ""


class PublishSerializer(StrictMixin, serializers.Serializer[None]):
    change_summary = ParagraphField(1000)

    def validate_change_summary(self, value: str) -> str:
        if len(value) < 10:
            raise serializers.ValidationError("Resume los cambios (mínimo 10 caracteres).")
        return value


class EmptySerializer(StrictMixin, serializers.Serializer[None]):
    """Cuerpo vacío: cualquier campo se rechaza."""


# --- Tipos y capacidades ------------------------------------------------------------------------


class EquipmentTypeSerializer(AssetSerializer):
    code = CodeField()
    name = LineField(NAME_MAX)
    description = ParagraphField(DESCRIPTION_MAX, required=False)
    company = Visible(Company)
    company_detail = serializers.SerializerMethodField()
    immutable = ("code", "company")

    class Meta:
        model = EquipmentType
        fields = [
            "id",
            "company",
            "company_detail",
            "code",
            "name",
            "description",
            "is_active",
            *COMMON,
        ]
        read_only_fields = READ_ONLY

    def get_company_detail(self, obj: EquipmentType) -> dict[str, Any]:
        return company_ref(obj.company)

    def can_manage(self, obj: Any) -> bool:
        return get_access(self.context["request"]).can_in_company(
            perms.MANAGE_TYPES, obj.company_id
        )

    def can_view_history(self, obj: Any) -> bool:
        return get_access(self.context["request"]).can_view_type_history(obj.company_id)


class TypeCapabilitySerializer(AssetSerializer):
    code = CodeField()
    name = LineField(NAME_MAX)
    description = ParagraphField(DESCRIPTION_MAX, required=False)
    unit_dimension = serializers.SlugRelatedField(
        slug_field="code",
        queryset=Dimension.objects.all(),
        allow_null=True,
        required=False,
        error_messages={"does_not_exist": "Dimensión desconocida."},
    )
    required = StrictBoolean(required=False)
    minimum_value = NumberField(allow_null=True, required=False)
    maximum_value = NumberField(allow_null=True, required=False)
    sort_order = serializers.IntegerField(min_value=0, max_value=2_147_483_647, required=False)
    immutable = ("code",)

    class Meta:
        model = EquipmentTypeCapability
        fields = [
            "id",
            "equipment_type",
            "code",
            "name",
            "description",
            "data_type",
            "unit_dimension",
            "required",
            "minimum_value",
            "maximum_value",
            "sort_order",
            "is_active",
            *COMMON,
        ]
        read_only_fields = [*READ_ONLY, "equipment_type"]

    def can_manage(self, obj: Any) -> bool:
        return get_access(self.context["request"]).can_in_company(
            perms.MANAGE_TYPES, obj.equipment_type.company_id
        )

    def can_view_history(self, obj: Any) -> bool:
        return get_access(self.context["request"]).can_view_type_history(
            obj.equipment_type.company_id
        )


# --- Equipos ------------------------------------------------------------------------------------


def location(obj: Equipment) -> dict[str, Any]:
    return {"area": ref(obj.area), "line": ref(obj.line)}


def equipment_ref(obj: Equipment | None) -> dict[str, Any] | None:
    if obj is None:
        return None
    return {
        "id": str(obj.pk),
        "code": obj.code,
        "name": obj.name,
        "lifecycle_status": obj.lifecycle_status,
    }


class EquipmentSerializer(AssetSerializer):
    code = CodeField()
    name = LineField(NAME_MAX)
    description = ParagraphField(DESCRIPTION_MAX, required=False)
    plant = Visible(Plant)
    area = Visible(Area)
    line = Visible(ProductionLine, allow_null=True, required=False)
    parent = Visible(Equipment, allow_null=True, required=False)
    equipment_type = Visible(EquipmentType)
    replaced_by = Visible(Equipment, allow_null=True, required=False)
    manufacturer = LineField(120, required=False)
    model = LineField(120, required=False)
    serial_number = LineField(120, required=False)
    asset_tag = LineField(80, required=False)
    cycle_capacity = serializers.DecimalField(
        max_digits=DECIMAL_DIGITS,
        decimal_places=DECIMAL_PLACES,
        min_value=Decimal("0.000001"),
        allow_null=True,
        required=False,
    )
    cycle_capacity_uom = Visible(UnitOfMeasure, allow_null=True, required=False)
    storage_capacity = serializers.DecimalField(
        max_digits=DECIMAL_DIGITS,
        decimal_places=DECIMAL_PLACES,
        min_value=Decimal("0.000001"),
        allow_null=True,
        required=False,
    )
    storage_capacity_uom = Visible(UnitOfMeasure, allow_null=True, required=False)
    plant_detail = serializers.SerializerMethodField()
    area_detail = serializers.SerializerMethodField()
    line_detail = serializers.SerializerMethodField()
    parent_detail = serializers.SerializerMethodField()
    equipment_type_detail = serializers.SerializerMethodField()
    replaced_by_detail = serializers.SerializerMethodField()
    manage_perm = perms.MANAGE_EQUIPMENT

    class Meta:
        model = Equipment
        fields = [
            "id",
            "plant",
            "plant_detail",
            "area",
            "area_detail",
            "line",
            "line_detail",
            "parent",
            "parent_detail",
            "equipment_type",
            "equipment_type_detail",
            "code",
            "name",
            "description",
            "criticality",
            "lifecycle_status",
            "replaced_by",
            "replaced_by_detail",
            "manufacturer",
            "model",
            "serial_number",
            "asset_tag",
            "installation_date",
            "cycle_capacity",
            "cycle_capacity_uom",
            "storage_capacity",
            "storage_capacity_uom",
            *COMMON,
        ]
        read_only_fields = READ_ONLY

    def get_fields(self) -> dict[str, Any]:
        fields = super().get_fields()
        if self.instance is None:
            fields["replaced_by"].read_only = True
        return fields

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        attrs = super().validate(attrs)
        capacity = attrs.get("cycle_capacity", getattr(self.instance, "cycle_capacity", None))
        unit = attrs.get("cycle_capacity_uom", getattr(self.instance, "cycle_capacity_uom", None))
        if (capacity is None) != (unit is None):
            raise serializers.ValidationError(
                {"cycle_capacity": ["Indica la capacidad por ciclo junto con su unidad."]}
            )
        capacity = attrs.get("storage_capacity", getattr(self.instance, "storage_capacity", None))
        unit = attrs.get(
            "storage_capacity_uom", getattr(self.instance, "storage_capacity_uom", None)
        )
        if (capacity is None) != (unit is None):
            raise serializers.ValidationError(
                {"storage_capacity": ["Indica la capacidad de almacenamiento junto con su unidad."]}
            )
        return attrs

    def get_plant_detail(self, obj: Equipment) -> dict[str, Any] | None:
        return ref(obj.plant)

    def get_area_detail(self, obj: Equipment) -> dict[str, Any] | None:
        return ref(obj.area)

    def get_line_detail(self, obj: Equipment) -> dict[str, Any] | None:
        return ref(obj.line)

    def get_parent_detail(self, obj: Equipment) -> dict[str, Any] | None:
        detail = equipment_ref(obj.parent)
        # El padre puede estar en otra área o línea: se muestran ambas ubicaciones.
        if detail is not None and obj.parent is not None:
            detail.update(location(obj.parent))
        return detail

    def get_equipment_type_detail(self, obj: Equipment) -> dict[str, Any] | None:
        return ref(obj.equipment_type)

    def get_replaced_by_detail(self, obj: Equipment) -> dict[str, Any] | None:
        return equipment_ref(obj.replaced_by)

    def get_capabilities(self, obj: Equipment) -> dict[str, bool]:
        access = get_access(self.context["request"])
        return {
            **super().get_capabilities(obj),
            "manage_devices": access.can_in_plant(perms.MANAGE_DEVICES, obj.plant),
            "manage_signals": access.can_in_plant(perms.MANAGE_SIGNALS, obj.plant),
        }


class CapabilityRowSerializer(StrictMixin, serializers.Serializer[None]):
    definition = serializers.UUIDField()
    value = serializers.JSONField()
    uom = Visible(UnitOfMeasure, allow_null=True, required=False)


class CapabilitiesSerializer(StrictMixin, serializers.Serializer[None]):
    values = CapabilityRowSerializer(many=True, max_length=200)  # type: ignore[assignment]

    def validate_values(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Convierte cada valor según el tipo de dato de su definición."""
        types = dict(
            EquipmentTypeCapability.objects.filter(
                pk__in=[row["definition"] for row in rows]
            ).values_list("pk", "data_type")
        )
        errors: dict[int, str] = {}
        for index, row in enumerate(rows):
            kind = types.get(row["definition"])
            try:
                if kind in ("decimal", "integer"):
                    row["value"] = NumberField().run_validation(row["value"])
                elif kind == "boolean":
                    row["value"] = StrictBoolean().run_validation(row["value"])
                elif kind == "text":
                    row["value"] = LineField(TEXT_VALUE_MAX).run_validation(row["value"])
            except serializers.ValidationError as error:
                detail: Any = error.detail
                errors[index] = str(detail[0] if isinstance(detail, list) else detail)
        if errors:
            raise serializers.ValidationError(
                [f"Valor {index + 1}: {message}" for index, message in errors.items()]
            )
        return rows


def value_body(
    definition: EquipmentTypeCapability, value: EquipmentCapabilityValue | None
) -> dict[str, Any]:
    return {
        "definition": str(definition.pk),
        "code": definition.code,
        "name": definition.name,
        "data_type": definition.data_type,
        "unit_dimension": definition.unit_dimension.code if definition.unit_dimension else None,
        "required": definition.required,
        "minimum_value": decimal_text(definition.minimum_value),
        "maximum_value": decimal_text(definition.maximum_value),
        "is_active": definition.is_active,
        "value": capability_value(value) if value is not None else None,
        "uom": str(value.uom_id) if value is not None and value.uom_id else None,
        "uom_detail": unit_ref(value.uom) if value is not None else None,
    }


# --- Nodos, dispositivos y asociaciones ----------------------------------------------------------


class StateDefinitionSerializer(serializers.ModelSerializer[EquipmentStateDefinition]):
    category_label = serializers.CharField(source="get_category_display", read_only=True)

    class Meta:
        model = EquipmentStateDefinition
        fields = ["code", "name", "category", "category_label", "sort_order"]


class EdgeNodeSerializer(AssetSerializer):
    code = CodeField()
    name = LineField(NAME_MAX)
    description = ParagraphField(DESCRIPTION_MAX, required=False)
    location_description = LineField(250, required=False)
    plant = Visible(Plant)
    plant_detail = serializers.SerializerMethodField()
    manage_perm = perms.MANAGE_DEVICES

    class Meta:
        model = EdgeNodeDefinition
        fields = [
            "id",
            "plant",
            "plant_detail",
            "code",
            "name",
            "description",
            "installation_key",
            "location_description",
            "lifecycle_status",
            *COMMON,
        ]
        read_only_fields = [*READ_ONLY, "installation_key"]

    def get_plant_detail(self, obj: Any) -> dict[str, Any] | None:
        return ref(obj.plant)


def lifecycle_ref(obj: Any) -> dict[str, Any] | None:
    if obj is None:
        return None
    return {
        "id": str(obj.pk),
        "code": obj.code,
        "name": obj.name,
        "lifecycle_status": obj.lifecycle_status,
    }


class DeviceSerializer(AssetSerializer):
    code = CodeField()
    name = LineField(NAME_MAX)
    description = ParagraphField(DESCRIPTION_MAX, required=False)
    plant = Visible(Plant)
    plant_detail = serializers.SerializerMethodField()
    edge_node = Visible(EdgeNodeDefinition, allow_null=True, required=False)
    edge_node_detail = serializers.SerializerMethodField()
    connection_profile_ref = ProfileRefField(write_only=True, required=False, allow_blank=True)
    connection_profile = serializers.SerializerMethodField()
    enabled_requested = StrictBoolean(required=False)
    manage_perm = perms.MANAGE_DEVICES

    class Meta:
        model = DeviceDefinition
        fields = [
            "id",
            "plant",
            "plant_detail",
            "edge_node",
            "edge_node_detail",
            "code",
            "name",
            "description",
            "planned_driver",
            "connection_profile_ref",
            "connection_profile",
            "enabled_requested",
            "lifecycle_status",
            *COMMON,
        ]
        read_only_fields = READ_ONLY

    def get_plant_detail(self, obj: Any) -> dict[str, Any] | None:
        return ref(obj.plant)

    def get_edge_node_detail(self, obj: DeviceDefinition) -> dict[str, Any] | None:
        return lifecycle_ref(obj.edge_node)

    def get_connection_profile(self, obj: DeviceDefinition) -> dict[str, Any]:
        return {
            "configured": bool(obj.connection_profile_ref),
            "reference": redacted_profile(obj.connection_profile_ref),
            "revision": obj.profile_revision,
        }


class AssociationSerializer(AssetSerializer):
    device = Visible(DeviceDefinition)
    device_detail = serializers.SerializerMethodField()
    equipment_detail = serializers.SerializerMethodField()
    immutable = ("device",)
    manage_perm = perms.MANAGE_DEVICES

    class Meta:
        model = EquipmentDeviceAssociation
        fields = [
            "id",
            "equipment",
            "equipment_detail",
            "device",
            "device_detail",
            "role",
            "is_active",
            *COMMON,
        ]
        read_only_fields = [*READ_ONLY, "equipment"]

    def get_device_detail(self, obj: EquipmentDeviceAssociation) -> dict[str, Any]:
        return {
            **(lifecycle_ref(obj.device) or {}),
            "planned_driver": obj.device.planned_driver,
            "edge_node": lifecycle_ref(obj.device.edge_node),
        }

    def get_equipment_detail(self, obj: EquipmentDeviceAssociation) -> dict[str, Any] | None:
        return equipment_ref(obj.equipment)


# --- Señales ------------------------------------------------------------------------------------


class LogicalSignalSerializer(AssetSerializer):
    code = CodeField()
    name = LineField(NAME_MAX)
    description = ParagraphField(DESCRIPTION_MAX, required=False)
    equipment = Visible(Equipment)
    equipment_detail = serializers.SerializerMethodField()
    uom = Visible(UnitOfMeasure, allow_null=True, required=False)
    uom_detail = serializers.SerializerMethodField()
    dimensionless_reason = LineField(250, required=False)
    device_definition = Visible(DeviceDefinition, allow_null=True, required=False)
    device_detail = serializers.SerializerMethodField()
    writable_requested = StrictBoolean(required=False)
    effective_writable = serializers.BooleanField(read_only=True)
    is_required_for_operation = StrictBoolean(required=False)
    immutable = ("code", "equipment")
    manage_perm = perms.MANAGE_SIGNALS

    class Meta:
        model = LogicalSignal
        fields = [
            "id",
            "plant",
            "equipment",
            "equipment_detail",
            "code",
            "name",
            "description",
            "purpose",
            "data_type",
            "uom",
            "uom_detail",
            "dimensionless_reason",
            "device_definition",
            "device_detail",
            "writable_requested",
            "effective_writable",
            "is_required_for_operation",
            "is_active",
            *COMMON,
        ]
        read_only_fields = [*READ_ONLY, "plant"]

    def get_equipment_detail(self, obj: LogicalSignal) -> dict[str, Any] | None:
        return equipment_ref(obj.equipment)

    def get_uom_detail(self, obj: LogicalSignal) -> dict[str, Any] | None:
        return unit_ref(obj.uom)

    def get_device_detail(self, obj: LogicalSignal) -> dict[str, Any] | None:
        return lifecycle_ref(obj.device_definition)


class StateMappingSerializer(AssetSerializer):
    raw_value = LineField(RAW_VALUE_MAX)
    label = LineField(100, required=False)
    state_definition = serializers.SlugRelatedField(
        slug_field="code",
        queryset=EquipmentStateDefinition.objects.all(),
        error_messages={"does_not_exist": "Estado desconocido."},
    )
    state_detail = StateDefinitionSerializer(source="state_definition", read_only=True)
    immutable = ()
    manage_perm = perms.MANAGE_SIGNALS

    class Meta:
        model = SignalStateMapping
        fields = [
            "id",
            "logical_signal",
            "raw_value",
            "state_definition",
            "state_detail",
            "label",
            "is_active",
            *COMMON,
        ]
        read_only_fields = [*READ_ONLY, "logical_signal"]

    def plant_of(self, obj: Any) -> Any:
        return obj.logical_signal.plant


# --- Versiones ----------------------------------------------------------------------------------


class VersionSerializer(serializers.ModelSerializer[PlantConfigurationVersion]):
    published_by = serializers.SerializerMethodField()

    class Meta:
        model = PlantConfigurationVersion
        fields = [
            "id",
            "plant",
            "version_number",
            "schema_version",
            "status",
            "sha256",
            "change_summary",
            "published_by",
            "published_at",
            "source_draft_revision",
            "correlation_id",
        ]

    def get_published_by(self, obj: PlantConfigurationVersion) -> str:
        return user_name(obj.published_by)


class VersionDetailSerializer(VersionSerializer):
    class Meta(VersionSerializer.Meta):
        fields = [*VersionSerializer.Meta.fields, "snapshot"]
