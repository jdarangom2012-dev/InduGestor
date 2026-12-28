"""Serializadores de los maestros organizacionales.

Las referencias a padres solo aceptan objetos visibles para el usuario; un padre de otra
empresa se responde como inexistente. El padre de un maestro no cambia después de crearlo,
salvo el área superior de un área y el área de una línea (siempre dentro de la misma planta).
"""

from typing import Any

from django.db import transaction
from django.db.models import Model
from rest_framework import serializers

from .countries import COUNTRY_CODES
from .logos import logo_url
from .models import (
    Area,
    Company,
    OrganizationalModel,
    Plant,
    ProductionLine,
    Shift,
    ShiftBreak,
    Site,
    available_timezones,
)
from .rules import (
    creates_cycle,
    first_inactive_ancestor,
    inactive_message,
    overlapping_shifts,
    validate_breaks,
    window,
)
from .scope import get_scope

TIME_FORMAT = "%H:%M"
NOT_VISIBLE = "No existe o no tienes acceso."


class ScopedRelatedField(serializers.PrimaryKeyRelatedField):  # type: ignore[type-arg]
    """Clave foránea limitada a los objetos visibles para el usuario de la solicitud."""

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
        return get_scope(request).visible(self.model)


class OrganizationalSerializer(serializers.ModelSerializer):  # type: ignore[type-arg]
    created_by = serializers.SlugRelatedField(slug_field="username", read_only=True)
    updated_by = serializers.SlugRelatedField(slug_field="username", read_only=True)
    deactivated_by = serializers.SlugRelatedField(slug_field="username", read_only=True)
    capabilities = serializers.SerializerMethodField()

    # Campos de padre que no se pueden cambiar en una edición.
    immutable_parents: tuple[str, ...] = ()
    # Ámbito del código único: nombre del campo padre (None = global).
    code_scope: str | None = None

    common_read_only = [
        "id",
        "is_active",
        "created_at",
        "updated_at",
        "created_by",
        "updated_by",
        "deactivated_at",
        "deactivated_by",
        "deactivation_reason",
        "capabilities",
    ]

    def get_capabilities(self, obj: Model) -> dict[str, bool]:
        request = self.context.get("request")
        if request is None:
            return {"change": False, "change_status": False, "delete": False}
        return get_scope(request).capabilities(obj)

    def validate_code(self, value: str) -> str:
        return value.strip()

    def _code_scope_filter(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if self.code_scope is None:
            return {}
        parent = attrs.get(self.code_scope) or getattr(self.instance, self.code_scope, None)
        return {self.code_scope: parent}

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        attrs = super().validate(attrs)
        if self.instance is not None:
            for name in self.immutable_parents:
                if name in attrs and attrs[name] != getattr(self.instance, name):
                    raise serializers.ValidationError(
                        {name: ["No se puede cambiar después de crear el registro."]}
                    )
        code = attrs.get("code")
        if code is not None:
            model = self.Meta.model
            duplicates = model._default_manager.filter(
                code__iexact=code, **self._code_scope_filter(attrs)
            )
            if self.instance is not None:
                duplicates = duplicates.exclude(pk=self.instance.pk)
            if duplicates.exists():
                raise serializers.ValidationError({"code": [self.duplicate_message()]})
        return attrs

    def duplicate_message(self) -> str:
        return "Ya existe un registro con este código."

    def check_parent_active(self, candidate: OrganizationalModel, field: str) -> None:
        """Un padre (o ancestro) inactivo no acepta configuraciones nuevas ni cambios."""
        blocker = first_inactive_ancestor(candidate)
        if blocker is not None:
            raise serializers.ValidationError({field: [inactive_message(blocker)]})


class TimezoneField(serializers.CharField):
    def to_internal_value(self, data: Any) -> str:
        value = super().to_internal_value(data)
        if value not in available_timezones():
            raise serializers.ValidationError(
                "Zona horaria desconocida. Usa un nombre IANA, p. ej. America/Bogota."
            )
        return value


class CountryField(serializers.CharField):
    def to_internal_value(self, data: Any) -> str:
        value = super().to_internal_value(data).strip().upper()
        if value not in COUNTRY_CODES:
            raise serializers.ValidationError(
                "País desconocido. Usa el código ISO 3166-1 de dos letras."
            )
        return value


class CompanySerializer(OrganizationalSerializer):
    timezone = TimezoneField(max_length=64)
    country = CountryField(max_length=2)
    logo_url = serializers.SerializerMethodField()

    class Meta:
        model = Company
        fields = [
            "id",
            "code",
            "legal_name",
            "trade_name",
            "tax_id",
            "country",
            "timezone",
            "logo_url",
            *OrganizationalSerializer.common_read_only[1:],
        ]
        read_only_fields = OrganizationalSerializer.common_read_only

    def get_logo_url(self, obj: Company) -> str | None:
        return logo_url(obj)

    def duplicate_message(self) -> str:
        return "Ya existe una empresa con este código."

    def validate_tax_id(self, value: str) -> str:
        return value.strip()


class SiteSerializer(OrganizationalSerializer):
    company = ScopedRelatedField(Company)
    company_name = serializers.CharField(source="company.trade_name", read_only=True)
    country = CountryField(max_length=2, required=False)
    timezone = TimezoneField(max_length=64, required=False)
    immutable_parents = ("company",)
    code_scope = "company"

    class Meta:
        model = Site
        fields = [
            "id",
            "company",
            "company_name",
            "code",
            "name",
            "address",
            "city",
            "country",
            "timezone",
            *OrganizationalSerializer.common_read_only[1:],
        ]
        read_only_fields = OrganizationalSerializer.common_read_only

    def duplicate_message(self) -> str:
        return "Ya existe una sede con este código en la empresa."

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        attrs = super().validate(attrs)
        if self.instance is None:
            company: Company = attrs["company"]
            if not company.is_active:
                raise serializers.ValidationError({"company": [inactive_message(company)]})
            # Valores iniciales heredados de la empresa.
            attrs.setdefault("country", company.country)
            attrs.setdefault("timezone", company.timezone)
        else:
            self.check_parent_active(self.instance, "company")
        return attrs


class PlantSerializer(OrganizationalSerializer):
    site = ScopedRelatedField(Site)
    site_name = serializers.CharField(source="site.name", read_only=True)
    company = serializers.UUIDField(source="site.company_id", read_only=True)
    company_name = serializers.CharField(source="site.company.trade_name", read_only=True)
    timezone = TimezoneField(max_length=64, required=False)
    immutable_parents = ("site",)
    code_scope = "site"

    class Meta:
        model = Plant
        fields = [
            "id",
            "site",
            "site_name",
            "company",
            "company_name",
            "code",
            "name",
            "description",
            "timezone",
            *OrganizationalSerializer.common_read_only[1:],
        ]
        read_only_fields = OrganizationalSerializer.common_read_only

    def duplicate_message(self) -> str:
        return "Ya existe una planta con este código en la sede."

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        attrs = super().validate(attrs)
        if self.instance is None:
            site: Site = attrs["site"]
            self.check_parent_active(Plant(site=site), "site")
            # Zona horaria obligatoria; hereda la de la sede solo como valor inicial.
            attrs.setdefault("timezone", site.timezone)
        else:
            self.check_parent_active(self.instance, "site")
        return attrs


class AreaSerializer(OrganizationalSerializer):
    plant = ScopedRelatedField(Plant)
    plant_name = serializers.CharField(source="plant.name", read_only=True)
    parent = ScopedRelatedField(Area, allow_null=True, required=False)
    parent_name = serializers.CharField(source="parent.name", read_only=True, default=None)
    company = serializers.UUIDField(source="plant.site.company_id", read_only=True)
    immutable_parents = ("plant",)
    code_scope = "plant"

    class Meta:
        model = Area
        fields = [
            "id",
            "plant",
            "plant_name",
            "company",
            "parent",
            "parent_name",
            "code",
            "name",
            "sort_order",
            *OrganizationalSerializer.common_read_only[1:],
        ]
        read_only_fields = OrganizationalSerializer.common_read_only

    def duplicate_message(self) -> str:
        return "Ya existe un área con este código en la planta."

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        attrs = super().validate(attrs)
        plant: Plant = attrs.get("plant") or self.instance.plant  # type: ignore[union-attr]
        parent: Area | None = (
            attrs["parent"] if "parent" in attrs else getattr(self.instance, "parent", None)
        )
        if parent is not None and parent.plant_id != plant.id:
            raise serializers.ValidationError(
                {"parent": ["El área superior debe pertenecer a la misma planta."]}
            )
        if "parent" in attrs and self.instance is not None:
            # Serializa los cambios de jerarquía de la planta para evitar ciclos concurrentes.
            Plant.objects.select_for_update().filter(pk=plant.pk).first()
            if parent is not None:
                parent.refresh_from_db()
            if creates_cycle(self.instance.pk, parent):
                raise serializers.ValidationError(
                    {
                        "parent": [
                            "El área superior no puede ser la misma área ni una de sus subáreas."
                        ]
                    }
                )
        candidate = Area(plant=plant, parent=parent)
        self.check_parent_active(candidate, "parent" if parent is not None else "plant")
        return attrs


class ProductionLineSerializer(OrganizationalSerializer):
    area = ScopedRelatedField(Area)
    area_name = serializers.CharField(source="area.name", read_only=True)
    plant = serializers.UUIDField(source="plant_id", read_only=True)
    plant_name = serializers.CharField(source="plant.name", read_only=True)
    company = serializers.UUIDField(source="plant.site.company_id", read_only=True)
    nominal_capacity = serializers.DecimalField(
        max_digits=14, decimal_places=4, required=False, allow_null=True, coerce_to_string=True
    )

    class Meta:
        model = ProductionLine
        fields = [
            "id",
            "area",
            "area_name",
            "plant",
            "plant_name",
            "company",
            "code",
            "name",
            "description",
            "nominal_capacity",
            "capacity_unit",
            "sort_order",
            *OrganizationalSerializer.common_read_only[1:],
        ]
        read_only_fields = OrganizationalSerializer.common_read_only

    def duplicate_message(self) -> str:
        return "Ya existe una línea con este código en la planta."

    def _code_scope_filter(self, attrs: dict[str, Any]) -> dict[str, Any]:
        area: Area | None = attrs.get("area") or getattr(self.instance, "area", None)
        return {"plant_id": area.plant_id} if area is not None else {}

    def validate_nominal_capacity(self, value: Any) -> Any:
        if value is not None and value <= 0:
            raise serializers.ValidationError("La capacidad nominal debe ser mayor que cero.")
        return value

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        attrs = super().validate(attrs)
        area: Area = attrs.get("area") or self.instance.area  # type: ignore[union-attr]
        if self.instance is not None and area.plant_id != self.instance.plant_id:
            raise serializers.ValidationError(
                {"area": ["La línea solo puede moverse a otra área de la misma planta."]}
            )
        capacity = attrs.get("nominal_capacity", getattr(self.instance, "nominal_capacity", None))
        unit = attrs.get("capacity_unit", getattr(self.instance, "capacity_unit", "")).strip()
        if "capacity_unit" in attrs:
            attrs["capacity_unit"] = unit
        if capacity is not None and not unit:
            raise serializers.ValidationError(
                {"capacity_unit": ["Indica la unidad de la capacidad nominal."]}
            )
        attrs["plant"] = area.plant
        self.check_parent_active(ProductionLine(area=area, plant=area.plant), "area")
        return attrs


class ShiftBreakSerializer(serializers.ModelSerializer):  # type: ignore[type-arg]
    start_time = serializers.TimeField(format=TIME_FORMAT, input_formats=[TIME_FORMAT])
    end_time = serializers.TimeField(format=TIME_FORMAT, input_formats=[TIME_FORMAT])

    class Meta:
        model = ShiftBreak
        fields = ["name", "start_time", "end_time"]


class ShiftSerializer(OrganizationalSerializer):
    plant = ScopedRelatedField(Plant)
    plant_name = serializers.CharField(source="plant.name", read_only=True)
    plant_timezone = serializers.CharField(source="plant.timezone", read_only=True)
    company = serializers.UUIDField(source="plant.site.company_id", read_only=True)
    start_time = serializers.TimeField(format=TIME_FORMAT, input_formats=[TIME_FORMAT])
    end_time = serializers.TimeField(format=TIME_FORMAT, input_formats=[TIME_FORMAT])
    duration_minutes = serializers.SerializerMethodField()
    breaks = ShiftBreakSerializer(many=True, required=False)
    immutable_parents = ("plant",)
    code_scope = "plant"

    class Meta:
        model = Shift
        fields = [
            "id",
            "plant",
            "plant_name",
            "plant_timezone",
            "company",
            "code",
            "name",
            "start_time",
            "end_time",
            "crosses_midnight",
            "duration_minutes",
            "effective_from",
            "effective_to",
            "breaks",
            *OrganizationalSerializer.common_read_only[1:],
        ]
        read_only_fields = [*OrganizationalSerializer.common_read_only, "crosses_midnight"]

    def duplicate_message(self) -> str:
        return "Ya existe un turno con este código en la planta."

    def get_duration_minutes(self, obj: Shift) -> int:
        begin, end = window(obj.start_time, obj.end_time)
        return end - begin

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        attrs = super().validate(attrs)
        current = self.instance
        plant: Plant = attrs.get("plant") or current.plant  # type: ignore[union-attr]
        start = attrs.get("start_time", getattr(current, "start_time", None))
        end = attrs.get("end_time", getattr(current, "end_time", None))
        effective_from = attrs.get("effective_from", getattr(current, "effective_from", None))
        effective_to = attrs.get("effective_to", getattr(current, "effective_to", None))
        errors: dict[str, list[str]] = {}
        if start is not None and start == end:
            errors["end_time"] = ["La hora de finalización debe ser distinta de la de inicio."]
        if effective_from and effective_to and effective_to < effective_from:
            errors["effective_to"] = ["La vigencia final no puede ser anterior a la inicial."]
        if errors:
            raise serializers.ValidationError(errors)

        self.check_parent_active(Shift(plant=plant), "plant")

        breaks = attrs.get("breaks")
        if breaks is not None:
            break_errors = validate_breaks(start, end, breaks)
            if break_errors:
                raise serializers.ValidationError(
                    {"breaks": [f"Descanso {e.index + 1}: {e.message}" for e in break_errors]}
                )

        is_active = getattr(current, "is_active", True)
        if is_active:
            # Bloquea la planta: dos solicitudes simultáneas no pueden crear turnos solapados.
            Plant.objects.select_for_update().filter(pk=plant.pk).first()
            clashes = overlapping_shifts(
                plant,
                start,
                end,
                effective_from,
                effective_to,
                exclude_id=getattr(current, "pk", None),
            )
            if clashes:
                names = ", ".join(
                    f"{s.code} ({s.start_time:%H:%M}-{s.end_time:%H:%M})" for s in clashes
                )
                message = f"Se solapa con turnos vigentes de la planta: {names}."
                raise serializers.ValidationError({"start_time": [message], "end_time": [message]})
        return attrs

    @transaction.atomic
    def create(self, validated_data: dict[str, Any]) -> Shift:
        breaks = validated_data.pop("breaks", [])
        shift = super().create(validated_data)
        ShiftBreak.objects.bulk_create(ShiftBreak(shift=shift, **item) for item in breaks)
        return shift

    @transaction.atomic
    def update(self, instance: Shift, validated_data: dict[str, Any]) -> Shift:
        breaks = validated_data.pop("breaks", None)
        shift = super().update(instance, validated_data)
        if breaks is not None:
            shift.breaks.all().delete()
            ShiftBreak.objects.bulk_create(ShiftBreak(shift=shift, **item) for item in breaks)
        return shift


SERIALIZERS: dict[type[Model], type[OrganizationalSerializer]] = {
    Company: CompanySerializer,
    Site: SiteSerializer,
    Plant: PlantSerializer,
    Area: AreaSerializer,
    ProductionLine: ProductionLineSerializer,
    Shift: ShiftSerializer,
}
