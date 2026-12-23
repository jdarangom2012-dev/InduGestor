"""Serializadores del catálogo: formato de entrada y salida (las reglas viven en ``services``).

Las referencias solo aceptan registros visibles para el usuario; uno de otra empresa se
responde como inexistente. Empresa y código no cambian por edición.
"""

import json
from decimal import Decimal
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Model
from rest_framework import serializers
from rest_framework.parsers import JSONParser

from apps.organization.models import Company

from .access import get_access
from .models import (
    DECIMAL_DIGITS,
    DECIMAL_PLACES,
    DISPLAY_DECIMALS_MAX,
    NAME_MAX,
    SHELF_LIFE_MAX,
    TAX_ID_MAX,
    AlternateCode,
    CatalogImport,
    Dimension,
    ImportRowResult,
    Material,
    MaterialCategory,
    MaterialType,
    PersonType,
    Product,
    ProductCategory,
    ThirdParty,
    UnitOfMeasure,
)
from .validators import clean_code, clean_reason, clean_single_line, clean_text

NOT_VISIBLE = "No existe o no tienes acceso."


class DecimalJSONParser(JSONParser):
    """JSON cuyos números con decimales llegan como ``Decimal``: nunca ``float``."""

    def parse(self, stream: Any, media_type: str | None = None, parser_context: Any = None) -> Any:
        parser_context = parser_context or {}
        encoding = parser_context.get("encoding", "utf-8")
        try:
            return json.loads(stream.read().decode(encoding), parse_float=Decimal)
        except ValueError as error:
            from rest_framework.exceptions import ParseError

            raise ParseError("El cuerpo de la solicitud no es JSON válido.") from error


def _django(errors: DjangoValidationError) -> serializers.ValidationError:
    return serializers.ValidationError(list(errors.messages))


class CodeField(serializers.CharField):
    def __init__(self, max_code: int = 50, **kwargs: Any) -> None:
        self.max_code = max_code
        kwargs.setdefault("trim_whitespace", True)
        super().__init__(**kwargs)

    def to_internal_value(self, data: Any) -> str:
        try:
            return clean_code(data, self.max_code)
        except DjangoValidationError as error:
            raise _django(error) from None


class TextField(serializers.CharField):
    def __init__(self, max_text: int, single_line: bool = True, **kwargs: Any) -> None:
        self.max_text = max_text
        self.single_line = single_line
        kwargs.setdefault("allow_blank", not kwargs.get("required", True))
        super().__init__(**kwargs)

    def to_internal_value(self, data: Any) -> str:
        try:
            if self.allow_blank and not str(data or "").strip():
                return ""
            if self.single_line:
                return clean_single_line(data, self.max_text, label="El campo")
            return clean_text(data, self.max_text, required=not self.allow_blank, label="El campo")
        except DjangoValidationError as error:
            raise _django(error) from None


class ReasonSerializer(serializers.Serializer[None]):
    reason = serializers.CharField(trim_whitespace=True, allow_blank=True)

    def validate_reason(self, value: str) -> str:
        try:
            return clean_reason(value)
        except DjangoValidationError as error:
            raise _django(error) from None


class ScopedRelated(serializers.PrimaryKeyRelatedField):  # type: ignore[type-arg]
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
        access = get_access(request)
        queryset = self.model._default_manager.all()
        if self.model is Company:
            companies = access.visible_companies()
            return queryset if companies is None else queryset.filter(pk__in=companies)
        if self.model is UnitOfMeasure:
            return queryset if access.can_view_units() else queryset.none()
        return queryset.filter(access.visible_q())


# --- Representaciones breves -------------------------------------------------------------------


def unit_ref(unit: UnitOfMeasure | None) -> dict[str, Any] | None:
    if unit is None:
        return None
    return {
        "id": str(unit.pk),
        "code": unit.code,
        "symbol": unit.symbol,
        "name": unit.name,
        "is_active": unit.is_active,
    }


def ref(obj: Any) -> dict[str, Any] | None:
    if obj is None:
        return None
    return {"id": str(obj.pk), "code": obj.code, "name": obj.name, "is_active": obj.is_active}


def company_ref(company: Company) -> dict[str, Any]:
    return {"id": str(company.pk), "code": company.code, "name": company.trade_name}


def user_name(user: Any) -> str:
    return user.get_username() if user is not None else ""


# --- Unidades ----------------------------------------------------------------------------------


class DimensionSerializer(serializers.ModelSerializer[Dimension]):
    class Meta:
        model = Dimension
        fields = ["code", "name", "minimum_base_value"]


class UnitSerializer(serializers.ModelSerializer[UnitOfMeasure]):
    code = CodeField(max_code=20)
    name = TextField(100)
    symbol = TextField(20)
    dimension = serializers.SlugRelatedField(
        slug_field="code",
        queryset=Dimension.objects.all(),
        error_messages={"does_not_exist": "Dimensión desconocida."},
    )
    dimension_name = serializers.CharField(source="dimension.name", read_only=True)
    factor = serializers.DecimalField(
        max_digits=DECIMAL_DIGITS,
        decimal_places=DECIMAL_PLACES,
        min_value=Decimal("0.000000000001"),
    )
    offset = serializers.DecimalField(
        max_digits=DECIMAL_DIGITS, decimal_places=DECIMAL_PLACES, required=False, default=Decimal(0)
    )
    display_decimals = serializers.IntegerField(min_value=0, max_value=DISPLAY_DECIMALS_MAX)
    is_base = serializers.BooleanField(required=False, default=False)
    capabilities = serializers.SerializerMethodField()

    class Meta:
        model = UnitOfMeasure
        fields = [
            "id",
            "code",
            "name",
            "symbol",
            "dimension",
            "dimension_name",
            "factor",
            "offset",
            "display_decimals",
            "is_base",
            "is_active",
            "created_at",
            "updated_at",
            "capabilities",
        ]
        read_only_fields = ["id", "is_active", "created_at", "updated_at"]

    def get_capabilities(self, unit: UnitOfMeasure) -> dict[str, bool]:
        access = get_access(self.context["request"])
        manage = access.can_manage_units()
        return {
            "change": manage,
            "change_status": manage and not unit.is_base,
            "view_history": access.can_view_history(None),
        }


class ConvertSerializer(serializers.Serializer[None]):
    value = serializers.JSONField()
    from_uom = serializers.CharField()
    to_uom = serializers.CharField()


# --- Categorías ---------------------------------------------------------------------------------


class CategorySerializer(serializers.ModelSerializer[Any]):
    code = CodeField()
    name = TextField(150)
    description = TextField(1000, single_line=False, required=False)
    sort_order = serializers.IntegerField(min_value=0, max_value=2_147_483_647, required=False)
    company = ScopedRelated(Company)
    company_detail = serializers.SerializerMethodField()
    parent_detail = serializers.SerializerMethodField()
    capabilities = serializers.SerializerMethodField()

    class Meta:
        fields = [
            "id",
            "company",
            "company_detail",
            "code",
            "name",
            "description",
            "parent",
            "parent_detail",
            "sort_order",
            "is_active",
            "created_at",
            "updated_at",
            "capabilities",
        ]
        read_only_fields = ["id", "is_active", "created_at", "updated_at"]

    def get_fields(self) -> dict[str, Any]:
        fields = super().get_fields()
        fields["parent"] = ScopedRelated(self.Meta.model, allow_null=True, required=False)
        if self.instance is not None and not isinstance(self.instance, list | tuple):
            fields["company"].read_only = True
            fields["code"].read_only = True
        return fields

    def get_company_detail(self, obj: Any) -> dict[str, Any]:
        return company_ref(obj.company)

    def get_parent_detail(self, obj: Any) -> dict[str, Any] | None:
        return ref(obj.parent)

    def get_capabilities(self, obj: Any) -> dict[str, bool]:
        from .access import MANAGE_CATEGORIES

        access = get_access(self.context["request"])
        manage = access.can(MANAGE_CATEGORIES, obj.company_id)
        return {
            "change": manage,
            "change_status": manage,
            "view_history": access.can_view_history(obj.company_id),
        }


class MaterialCategorySerializer(CategorySerializer):
    class Meta(CategorySerializer.Meta):
        model = MaterialCategory


class ProductCategorySerializer(CategorySerializer):
    class Meta(CategorySerializer.Meta):
        model = ProductCategory


# --- Materiales y productos ---------------------------------------------------------------------

ITEM_FIELDS = [
    "id",
    "company",
    "company_detail",
    "code",
    "name",
    "description",
    "category",
    "category_detail",
    "base_uom",
    "base_uom_detail",
    "lot_control",
    "expiry_control",
    "shelf_life_days",
    "is_active",
    "created_at",
    "updated_at",
    "created_by",
    "updated_by",
    "capabilities",
]


class ItemSerializer(serializers.ModelSerializer[Any]):
    code = CodeField()
    name = TextField(200)
    description = TextField(2000, single_line=False, required=False)
    company = ScopedRelated(Company)
    company_detail = serializers.SerializerMethodField()
    base_uom = ScopedRelated(UnitOfMeasure)
    base_uom_detail = serializers.SerializerMethodField()
    category_detail = serializers.SerializerMethodField()
    lot_control = serializers.BooleanField(required=False, default=False)
    expiry_control = serializers.BooleanField(required=False, default=False)
    shelf_life_days = serializers.IntegerField(
        min_value=1, max_value=SHELF_LIFE_MAX, allow_null=True, required=False
    )
    created_by = serializers.SerializerMethodField()
    updated_by = serializers.SerializerMethodField()
    capabilities = serializers.SerializerMethodField()

    category_model: type[Model]
    manage_perm: str

    def get_fields(self) -> dict[str, Any]:
        fields = super().get_fields()
        fields["category"] = ScopedRelated(self.category_model, allow_null=True, required=False)
        if self.instance is not None and not isinstance(self.instance, list | tuple):
            fields["company"].read_only = True
            fields["code"].read_only = True
            # En edición parcial nada es obligatorio.
            for name in ("lot_control", "expiry_control"):
                fields[name].default = serializers.empty
        return fields

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        instance = self.instance
        expiry = attrs.get("expiry_control", getattr(instance, "expiry_control", False))
        shelf = attrs.get("shelf_life_days", getattr(instance, "shelf_life_days", None))
        if expiry and shelf is None:
            raise serializers.ValidationError(
                {"shelf_life_days": ["Con control de vencimiento, la vida útil es obligatoria."]}
            )
        if not expiry and shelf is not None:
            if "shelf_life_days" in attrs:
                raise serializers.ValidationError(
                    {"shelf_life_days": ["Sin control de vencimiento, la vida útil va vacía."]}
                )
            attrs["shelf_life_days"] = None
        return attrs

    def get_company_detail(self, obj: Any) -> dict[str, Any]:
        return company_ref(obj.company)

    def get_category_detail(self, obj: Any) -> dict[str, Any] | None:
        return ref(obj.category)

    def get_base_uom_detail(self, obj: Any) -> dict[str, Any] | None:
        return unit_ref(obj.base_uom)

    def get_created_by(self, obj: Any) -> str:
        return user_name(obj.created_by)

    def get_updated_by(self, obj: Any) -> str:
        return user_name(obj.updated_by)

    def get_capabilities(self, obj: Any) -> dict[str, bool]:
        access = get_access(self.context["request"])
        manage = access.can(self.manage_perm, obj.company_id)
        return {
            "change": manage,
            "change_status": manage,
            "manage_alternate_codes": manage,
            "view_history": access.can_view_history(obj.company_id),
        }


class MaterialSerializer(ItemSerializer):
    category_model = MaterialCategory
    manage_perm = "catalog.manage_materials"
    material_type = serializers.ChoiceField(
        choices=MaterialType.choices,
        error_messages={"invalid_choice": "Tipo de material no válido."},
    )
    material_type_label = serializers.CharField(source="get_material_type_display", read_only=True)

    class Meta:
        model = Material
        fields = [*ITEM_FIELDS, "material_type", "material_type_label"]
        read_only_fields = ["id", "is_active", "created_at", "updated_at"]


class ProductSerializer(ItemSerializer):
    category_model = ProductCategory
    manage_perm = "catalog.manage_products"
    presentation_description = TextField(200, required=False)
    presentation_quantity = serializers.DecimalField(
        max_digits=DECIMAL_DIGITS,
        decimal_places=DECIMAL_PLACES,
        min_value=Decimal("0.000000000001"),
        allow_null=True,
        required=False,
    )
    presentation_uom = ScopedRelated(UnitOfMeasure, allow_null=True, required=False)
    presentation_uom_detail = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = [
            *ITEM_FIELDS,
            "presentation_description",
            "presentation_quantity",
            "presentation_uom",
            "presentation_uom_detail",
        ]
        read_only_fields = ["id", "is_active", "created_at", "updated_at"]

    def get_presentation_uom_detail(self, obj: Product) -> dict[str, Any] | None:
        return unit_ref(obj.presentation_uom)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        attrs = super().validate(attrs)
        instance = self.instance
        quantity = attrs.get(
            "presentation_quantity", getattr(instance, "presentation_quantity", None)
        )
        unit = attrs.get("presentation_uom", getattr(instance, "presentation_uom", None))
        if (quantity is None) != (unit is None):
            field = "presentation_uom" if quantity is not None else "presentation_quantity"
            raise serializers.ValidationError(
                {field: ["La cantidad y la unidad de presentación van juntas."]}
            )
        return attrs


# --- Códigos alternos ---------------------------------------------------------------------------


class AlternateCodeSerializer(serializers.ModelSerializer[AlternateCode]):
    system = TextField(50)
    code = TextField(100)
    valid_from = serializers.DateTimeField(required=False, allow_null=True)
    valid_until = serializers.DateTimeField(required=False, allow_null=True)
    owner = serializers.SerializerMethodField()
    is_current = serializers.SerializerMethodField()
    capabilities = serializers.SerializerMethodField()

    class Meta:
        model = AlternateCode
        fields = [
            "id",
            "catalog_type",
            "owner",
            "system",
            "code",
            "valid_from",
            "valid_until",
            "is_active",
            "is_current",
            "created_at",
            "updated_at",
            "capabilities",
        ]
        read_only_fields = ["id", "catalog_type", "is_active", "created_at", "updated_at"]

    def get_owner(self, obj: AlternateCode) -> dict[str, Any] | None:
        return ref(obj.owner)

    def get_is_current(self, obj: AlternateCode) -> bool:
        from django.utils import timezone

        now = timezone.now()
        start = obj.valid_from or obj.created_at
        return bool(
            obj.is_active and start <= now and (obj.valid_until is None or obj.valid_until > now)
        )

    def get_capabilities(self, obj: AlternateCode) -> dict[str, bool]:
        access = get_access(self.context["request"])
        perm = "catalog.manage_materials" if obj.material_id else "catalog.manage_products"
        manage = access.can(perm, obj.company_id) and obj.is_active
        return {"change": manage, "change_status": manage}


# --- Importaciones ------------------------------------------------------------------------------


class ImportSerializer(serializers.ModelSerializer[CatalogImport]):
    company_detail = serializers.SerializerMethodField()
    created_by = serializers.SerializerMethodField()
    executed_by = serializers.SerializerMethodField()
    status_label = serializers.CharField(source="get_status_display", read_only=True)
    planned_creates = serializers.SerializerMethodField()
    planned_updates = serializers.SerializerMethodField()
    capabilities = serializers.SerializerMethodField()

    class Meta:
        model = CatalogImport
        fields = [
            "id",
            "company",
            "company_detail",
            "catalog_type",
            "original_name",
            "size",
            "sha256",
            "status",
            "status_label",
            "total_rows",
            "valid_rows",
            "invalid_rows",
            "created_rows",
            "updated_rows",
            "planned_creates",
            "planned_updates",
            "validated_at",
            "executed_at",
            "expires_at",
            "created_by",
            "executed_by",
            "correlation_id",
            "failure_code",
            "failure_message",
            "created_at",
            "capabilities",
        ]
        read_only_fields = fields

    def get_company_detail(self, obj: CatalogImport) -> dict[str, Any]:
        return company_ref(obj.company)

    def get_created_by(self, obj: CatalogImport) -> str:
        return user_name(obj.created_by)

    def get_executed_by(self, obj: CatalogImport) -> str:
        return user_name(obj.executed_by)

    def _planned(self, obj: CatalogImport, operation: str) -> int:
        cache = getattr(obj, "_planned", None)
        if cache is None:
            from django.db.models import Count

            cache = dict(
                obj.rows.filter(status=ImportRowResult.Status.VALID)
                .values_list("operation")
                .annotate(total=Count("id"))
            )
            obj._planned = cache  # type: ignore[attr-defined]
        return int(cache.get(operation, 0))

    def get_planned_creates(self, obj: CatalogImport) -> int:
        return self._planned(obj, ImportRowResult.Operation.CREATE)

    def get_planned_updates(self, obj: CatalogImport) -> int:
        return self._planned(obj, ImportRowResult.Operation.UPDATE)

    def get_capabilities(self, obj: CatalogImport) -> dict[str, bool]:
        return {"execute": obj.status == CatalogImport.Status.VALIDATED}


class ImportRowSerializer(serializers.ModelSerializer[ImportRowResult]):
    class Meta:
        model = ImportRowResult
        fields = ["id", "row_number", "identifier", "status", "operation", "data", "errors"]
        read_only_fields = fields


# --- Terceros (Sprint 08) -------------------------------------------------------------------------


class ThirdPartySerializer(serializers.ModelSerializer[ThirdParty]):
    code = CodeField()
    name = TextField(NAME_MAX)
    person_type = serializers.ChoiceField(choices=PersonType.choices)
    tax_id = serializers.RegexField(
        r"^[A-Za-z0-9][A-Za-z0-9.-]{0,29}$",
        max_length=TAX_ID_MAX,
        required=False,
        allow_blank=True,
        error_messages={"invalid": "Solo letras, dígitos, punto y guion."},
    )
    country = serializers.RegexField(
        r"^[A-Z]{2}$",
        required=False,
        allow_blank=True,
        error_messages={"invalid": "Código ISO de dos letras mayúsculas, por ejemplo CO."},
    )
    company = ScopedRelated(Company)
    company_detail = serializers.SerializerMethodField()
    capabilities = serializers.SerializerMethodField()

    class Meta:
        model = ThirdParty
        fields = [
            "id",
            "company",
            "company_detail",
            "code",
            "name",
            "person_type",
            "tax_id",
            "country",
            "is_active",
            "created_at",
            "updated_at",
            "capabilities",
        ]
        read_only_fields = ["id", "is_active", "created_at", "updated_at"]

    def get_fields(self) -> dict[str, Any]:
        fields = super().get_fields()
        if self.instance is not None and not isinstance(self.instance, list | tuple):
            fields["company"].read_only = True
            fields["code"].read_only = True
        return fields

    def get_company_detail(self, obj: ThirdParty) -> dict[str, Any]:
        return company_ref(obj.company)

    def get_capabilities(self, obj: ThirdParty) -> dict[str, bool]:
        from .access import MANAGE_THIRD_PARTIES

        access = get_access(self.context["request"])
        manage = access.can(MANAGE_THIRD_PARTIES, obj.company_id)
        return {
            "change": manage,
            "change_status": manage,
            "view_history": access.can_view_history(obj.company_id),
        }
