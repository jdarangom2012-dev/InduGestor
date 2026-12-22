"""Serializadores de recetas: formato de entrada y salida (reglas en ``services``).

- Un campo no reconocido, de solo lectura o inmutable en el cuerpo responde 400: nunca se ignora.
- Una referencia ajena o inexistente en el cuerpo responde 400 con el mismo mensaje neutral.
- Las cantidades llegan como texto o entero decimal (nunca ``float``) con 6 decimales como máximo.
"""

from decimal import Decimal
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Model
from rest_framework import serializers

from apps.assets.configuration import decimal_text
from apps.assets.models import EquipmentType
from apps.assets.serializers import LineField, ParagraphField, StrictBoolean, StrictMixin
from apps.catalog.models import Material, Product, UnitOfMeasure
from apps.catalog.serializers import CodeField, company_ref, unit_ref, user_name
from apps.catalog.validators import clean_reason
from apps.organization.models import Company

from . import access as perms
from .access import get_access
from .hashing import fixed
from .models import (
    CODE_MAX,
    DESCRIPTION_MAX,
    MAX_LINES,
    MAX_PARAMETERS,
    NAME_MAX,
    PCT_DIGITS,
    PHASE_MAX,
    QTY_DIGITS,
    QTY_PLACES,
    ApprovalDecision,
    DocumentType,
    ProcessParameter,
    Recipe,
    RecipeAttachment,
    RecipeComponent,
    RecipeType,
    RecipeVersion,
    SumRule,
    ToleranceMode,
    VersionStatus,
)
from .scaling import line_percent

NOT_VISIBLE = "No existe o no tienes acceso."


def _django(error: DjangoValidationError) -> serializers.ValidationError:
    return serializers.ValidationError(list(error.messages))


class QuantityField(serializers.DecimalField):
    """Número exacto con 6 decimales como máximo. Nunca pasa por ``float``."""

    def __init__(self, digits: int = QTY_DIGITS, **kwargs: Any) -> None:
        super().__init__(max_digits=digits, decimal_places=QTY_PLACES, **kwargs)

    def to_internal_value(self, data: Any) -> Decimal:
        if isinstance(data, bool | float):
            raise serializers.ValidationError("Escribe el número como texto o entero.")
        return super().to_internal_value(data)  # type: ignore[no-any-return]

    def to_representation(self, value: Any) -> Any:
        return decimal_text(Decimal(value)) if value is not None else None


class Visible(serializers.PrimaryKeyRelatedField):  # type: ignore[type-arg]
    """Referencia por UUID limitada a lo que el usuario ve; lo demás responde el mismo 400."""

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
        if self.model is UnitOfMeasure:
            return queryset if access.can_view_any() else queryset.none()
        if self.model is Material:
            queryset = queryset.select_related("base_uom")
        companies = access.visible_companies()
        if self.model is Company:
            return queryset if companies is None else queryset.filter(pk__in=companies)
        if self.model is RecipeType:
            return queryset.filter(access.types_q())
        return queryset if companies is None else queryset.filter(company_id__in=companies)


def ref(obj: Any) -> dict[str, Any] | None:
    if obj is None:
        return None
    return {"id": str(obj.pk), "code": obj.code, "name": obj.name, "is_active": obj.is_active}


class RecipeTextMixin:
    def validate_reason(self, value: str) -> str:
        try:
            return clean_reason(value)
        except DjangoValidationError as error:
            raise _django(error) from None


class ReasonSerializer(RecipeTextMixin, StrictMixin, serializers.Serializer[None]):
    reason = serializers.CharField(allow_blank=True)


class CommentSerializer(StrictMixin, serializers.Serializer[None]):
    comment = ParagraphField(DESCRIPTION_MAX, required=False)


class PolicyWriteSerializer(RecipeTextMixin, StrictMixin, serializers.Serializer[None]):
    require_dual_control = StrictBoolean()
    reason = serializers.CharField(allow_blank=True)


def policy_data(policy: Any, can_edit: bool) -> dict[str, Any]:
    """Política de la empresa; sin registro guardado, los valores por defecto."""
    saved = not policy._state.adding
    return {
        "company": str(policy.company_id),
        "require_dual_control": policy.require_dual_control,
        "is_default": not saved,
        "updated_at": policy.updated_at if saved else None,
        "updated_by": user_name(policy.updated_by) if saved else "",
        "capabilities": {"edit": can_edit},
    }


# --- Tipos de receta ----------------------------------------------------------------------------


class RecipeTypeSerializer(StrictMixin, serializers.ModelSerializer[RecipeType]):
    code = CodeField()
    name = LineField(NAME_MAX)
    description = ParagraphField(DESCRIPTION_MAX, required=False)
    company = Visible(Company)
    company_detail = serializers.SerializerMethodField()
    sum_rule = serializers.ChoiceField(choices=SumRule.choices, required=False)
    sum_tolerance_percent = QuantityField(digits=PCT_DIGITS, required=False)
    allow_repeated_materials = StrictBoolean(required=False)
    created_by = serializers.SerializerMethodField()
    updated_by = serializers.SerializerMethodField()
    capabilities = serializers.SerializerMethodField()

    class Meta:
        model = RecipeType
        fields = [
            "id",
            "company",
            "company_detail",
            "code",
            "name",
            "description",
            "is_active",
            "sum_rule",
            "sum_tolerance_percent",
            "allow_repeated_materials",
            "created_at",
            "updated_at",
            "created_by",
            "updated_by",
            "capabilities",
        ]
        read_only_fields = ["id", "is_active", "created_at", "updated_at"]

    def get_fields(self) -> dict[str, Any]:
        fields = super().get_fields()
        if self.instance is not None and not isinstance(self.instance, list | tuple):
            for name in ("code", "company"):
                fields[name].read_only = True
                fields[name].required = False
        return fields

    def validate_sum_tolerance_percent(self, value: Decimal) -> Decimal:
        if not 0 <= value <= 100:
            raise serializers.ValidationError("Usa un porcentaje de 0 a 100.")
        return value

    def get_company_detail(self, obj: RecipeType) -> dict[str, Any]:
        return company_ref(obj.company)

    def get_created_by(self, obj: RecipeType) -> str:
        return user_name(obj.created_by)

    def get_updated_by(self, obj: RecipeType) -> str:
        return user_name(obj.updated_by)

    def get_capabilities(self, obj: RecipeType) -> dict[str, bool]:
        access = get_access(self.context["request"])
        return {"change": access.can(perms.MANAGE_TYPES, obj.company_id)}


# --- Recetas ------------------------------------------------------------------------------------


class RecipeSerializer(StrictMixin, serializers.ModelSerializer[Recipe]):
    code = CodeField()
    name = LineField(NAME_MAX)
    description = ParagraphField(DESCRIPTION_MAX, required=False)
    company = Visible(Company)
    product = Visible(Product)
    recipe_type = Visible(RecipeType)
    company_detail = serializers.SerializerMethodField()
    product_detail = serializers.SerializerMethodField()
    recipe_type_detail = serializers.SerializerMethodField()
    versions_count = serializers.SerializerMethodField()
    approved_count = serializers.SerializerMethodField()
    latest_version = serializers.SerializerMethodField()
    created_by = serializers.SerializerMethodField()
    updated_by = serializers.SerializerMethodField()
    capabilities = serializers.SerializerMethodField()

    class Meta:
        model = Recipe
        fields = [
            "id",
            "company",
            "company_detail",
            "code",
            "name",
            "description",
            "product",
            "product_detail",
            "recipe_type",
            "recipe_type_detail",
            "is_active",
            "versions_count",
            "approved_count",
            "latest_version",
            "created_at",
            "updated_at",
            "created_by",
            "updated_by",
            "capabilities",
        ]
        read_only_fields = ["id", "is_active", "created_at", "updated_at"]

    def get_fields(self) -> dict[str, Any]:
        fields = super().get_fields()
        if self.instance is not None and not isinstance(self.instance, list | tuple):
            for name in ("code", "company", "product", "recipe_type"):
                fields[name].read_only = True
                fields[name].required = False
        return fields

    def get_company_detail(self, obj: Recipe) -> dict[str, Any]:
        return company_ref(obj.company)

    def get_product_detail(self, obj: Recipe) -> dict[str, Any] | None:
        return ref(obj.product)

    def get_recipe_type_detail(self, obj: Recipe) -> dict[str, Any] | None:
        return ref(obj.recipe_type)

    def _visible_versions(self, obj: Recipe) -> list[RecipeVersion]:
        cache = getattr(obj, "_visible_versions", None)
        if cache is None:
            access = get_access(self.context["request"])
            cache = list(obj.versions.filter(access.versions_q()).order_by("-version_no"))
            obj._visible_versions = cache  # type: ignore[attr-defined]
        return cache

    def get_versions_count(self, obj: Recipe) -> int:
        return len(self._visible_versions(obj))

    def get_approved_count(self, obj: Recipe) -> int:
        return sum(
            1 for item in self._visible_versions(obj) if item.status == VersionStatus.APPROVED
        )

    def get_latest_version(self, obj: Recipe) -> dict[str, Any] | None:
        versions = self._visible_versions(obj)
        if not versions:
            return None
        latest = versions[0]
        return {"id": str(latest.pk), "version_no": latest.version_no, "status": latest.status}

    def get_created_by(self, obj: Recipe) -> str:
        return user_name(obj.created_by)

    def get_updated_by(self, obj: Recipe) -> str:
        return user_name(obj.updated_by)

    def get_capabilities(self, obj: Recipe) -> dict[str, bool]:
        access = get_access(self.context["request"])
        can = access.can(perms.CREATE, obj.company_id)
        return {"change": can, "create_version": can and obj.is_active}


# --- Versiones ----------------------------------------------------------------------------------


def _version_ref(version: RecipeVersion | None) -> dict[str, Any] | None:
    if version is None:
        return None
    return {"id": str(version.pk), "version_no": version.version_no, "status": version.status}


class VersionSerializer(serializers.ModelSerializer[RecipeVersion]):
    recipe = serializers.SerializerMethodField()
    product = serializers.SerializerMethodField()
    status_label = serializers.CharField(source="get_status_display", read_only=True)
    base_quantity = QuantityField()
    base_uom = serializers.SerializerMethodField()
    expected_yield_percent = QuantityField(digits=PCT_DIGITS)
    min_scale_quantity = QuantityField()
    max_scale_quantity = QuantityField()
    cloned_from = serializers.SerializerMethodField()
    created_by = serializers.SerializerMethodField()
    submitted_by = serializers.SerializerMethodField()
    approved_by = serializers.SerializerMethodField()
    obsoleted_by = serializers.SerializerMethodField()

    class Meta:
        model = RecipeVersion
        fields = [
            "id",
            "recipe",
            "product",
            "version_no",
            "status",
            "status_label",
            "base_quantity",
            "base_uom",
            "expected_yield_percent",
            "min_scale_quantity",
            "max_scale_quantity",
            "effective_from",
            "effective_to",
            "change_summary",
            "content_hash",
            "hash_schema",
            "cloned_from",
            "created_at",
            "updated_at",
            "created_by",
            "submitted_by",
            "submitted_at",
            "approved_by",
            "approved_at",
            "obsoleted_by",
            "obsoleted_at",
        ]
        read_only_fields = fields

    def get_recipe(self, obj: RecipeVersion) -> dict[str, Any]:
        recipe = obj.recipe
        return {
            "id": str(recipe.pk),
            "code": recipe.code,
            "name": recipe.name,
            "is_active": recipe.is_active,
            "recipe_type": ref(recipe.recipe_type),
            "company": company_ref(recipe.company),
        }

    def get_product(self, obj: RecipeVersion) -> dict[str, Any] | None:
        return ref(obj.recipe.product)

    def get_base_uom(self, obj: RecipeVersion) -> dict[str, Any] | None:
        return unit_ref(obj.base_uom)

    def get_cloned_from(self, obj: RecipeVersion) -> dict[str, Any] | None:
        return _version_ref(obj.cloned_from)

    def get_created_by(self, obj: RecipeVersion) -> str:
        return user_name(obj.created_by)

    def get_submitted_by(self, obj: RecipeVersion) -> str:
        return user_name(obj.submitted_by)

    def get_approved_by(self, obj: RecipeVersion) -> str:
        return user_name(obj.approved_by)

    def get_obsoleted_by(self, obj: RecipeVersion) -> str:
        return user_name(obj.obsoleted_by)


def component_data(item: RecipeComponent, version: RecipeVersion) -> dict[str, Any]:
    return {
        "id": str(item.pk),
        "line_no": item.line_no,
        "sequence": item.sequence,
        "phase": item.phase,
        "material": {**(ref(item.material) or {}), "base_uom": item.material.base_uom.code},
        "quantity": decimal_text(item.quantity),
        "uom": unit_ref(item.uom),
        "percent": decimal_text(line_percent(item, version))
        if item.uom.dimension_id == version.base_uom.dimension_id
        else None,
        "tolerance_mode": item.tolerance_mode,
        "lower_tolerance": decimal_text(item.lower_tolerance),
        "upper_tolerance": decimal_text(item.upper_tolerance),
        "optional": item.optional,
        "is_balance": item.is_balance,
    }


def parameter_data(item: ProcessParameter) -> dict[str, Any]:
    return {
        "id": str(item.pk),
        "code": item.code,
        "name": item.name,
        "equipment_type": ref(item.equipment_type),
        "target": decimal_text(item.target),
        "min_value": decimal_text(item.min_value),
        "max_value": decimal_text(item.max_value),
        "uom": unit_ref(item.uom),
    }


def attachment_data(item: RecipeAttachment) -> dict[str, Any]:
    return {
        "id": str(item.pk),
        "file_name": item.file_name,
        "document_type": item.document_type,
        "document_type_label": item.get_document_type_display(),
        "content_type": item.content_type,
        "size": item.size,
        "sha256": item.sha256,
        "is_binding": item.is_binding,
        "created_at": item.created_at,
        "created_by": user_name(item.created_by),
    }


def decision_data(item: ApprovalDecision) -> dict[str, Any]:
    return {
        "id": str(item.pk),
        "decision": item.decision,
        "decision_label": item.get_decision_display(),
        "actor": user_name(item.actor),
        "comment": item.comment,
        "content_hash": item.content_hash,
        "created_at": item.created_at,
    }


class VersionDetailSerializer(VersionSerializer):
    components = serializers.SerializerMethodField()
    parameters = serializers.SerializerMethodField()
    attachments = serializers.SerializerMethodField()
    decisions = serializers.SerializerMethodField()
    policy = serializers.SerializerMethodField()
    total = serializers.SerializerMethodField()
    issues = serializers.SerializerMethodField()
    capabilities = serializers.SerializerMethodField()

    class Meta(VersionSerializer.Meta):
        fields = [
            *VersionSerializer.Meta.fields,
            "policy",
            "total",
            "components",
            "parameters",
            "attachments",
            "decisions",
            "issues",
            "capabilities",
        ]
        read_only_fields = fields

    def _components(self, obj: RecipeVersion) -> list[RecipeComponent]:
        cache = getattr(obj, "_component_rows", None)
        if cache is None:
            cache = list(
                obj.components.select_related("material__base_uom", "uom").order_by("line_no")
            )
            obj._component_rows = cache  # type: ignore[attr-defined]
        return cache

    def get_components(self, obj: RecipeVersion) -> list[dict[str, Any]]:
        return [component_data(item, obj) for item in self._components(obj)]

    def get_parameters(self, obj: RecipeVersion) -> list[dict[str, Any]]:
        rows = obj.parameters.select_related("equipment_type", "uom").order_by("code")
        return [parameter_data(item) for item in rows]

    def get_attachments(self, obj: RecipeVersion) -> list[dict[str, Any]]:
        rows = obj.attachments.defer("content").select_related("created_by").order_by("file_name")
        return [attachment_data(item) for item in rows]

    def get_decisions(self, obj: RecipeVersion) -> list[dict[str, Any]]:
        rows = obj.decisions.select_related("actor").order_by("created_at")
        return [decision_data(item) for item in rows]

    def get_policy(self, obj: RecipeVersion) -> dict[str, Any]:
        """Productiva copiada al aprobar más el control dual aplicado; antes, la vigente del tipo y
        de la empresa (puede cambiar). Solo la productiva entra en el hash."""
        from .models import RecipePolicy

        if obj.policy_snapshot:
            return {
                **obj.policy_snapshot,
                "require_dual_control": obj.dual_control_applied,
                "source": "snapshot",
            }
        return {
            **obj.recipe.recipe_type.policy(),
            "require_dual_control": RecipePolicy.dual_control_for(obj.company_id),
            "source": "current",
        }

    def get_total(self, obj: RecipeVersion) -> str | None:
        from .validation import total

        return decimal_text(total(obj, self._components(obj)))

    def get_issues(self, obj: RecipeVersion) -> list[dict[str, Any]]:
        if obj.status not in (VersionStatus.DRAFT, VersionStatus.IN_REVIEW):
            return []
        from .validation import issues

        policy = obj.recipe.recipe_type.policy()
        return [issue.as_dict() for issue in issues(obj, self._components(obj), policy)]

    def get_capabilities(self, obj: RecipeVersion) -> dict[str, bool]:
        access = get_access(self.context["request"])
        company = obj.company_id
        draft = obj.status == VersionStatus.DRAFT
        review = obj.status == VersionStatus.IN_REVIEW
        active = obj.recipe.is_active
        return {
            "edit": draft and access.can(perms.EDIT_DRAFT, company),
            "submit": draft and access.can(perms.SUBMIT, company),
            "approve": review and access.can(perms.APPROVE, company),
            "return": review and access.can(perms.APPROVE, company),
            "reject": review and access.can(perms.APPROVE, company),
            "obsolete": obj.status == VersionStatus.APPROVED
            and access.can(perms.OBSOLETE, company),
            "clone": active and access.can(perms.CREATE, company),
            "compare": access.can_compare(company),
        }


# --- Escritura de versiones ---------------------------------------------------------------------


class VersionWriteSerializer(StrictMixin, serializers.Serializer[None]):
    base_quantity = QuantityField()
    base_uom = Visible(UnitOfMeasure)
    expected_yield_percent = QuantityField(digits=PCT_DIGITS, required=False, allow_null=True)
    min_scale_quantity = QuantityField(required=False, allow_null=True)
    max_scale_quantity = QuantityField(required=False, allow_null=True)
    effective_from = serializers.DateField()
    effective_to = serializers.DateField(required=False, allow_null=True)
    change_summary = ParagraphField(DESCRIPTION_MAX, required=False)

    def validate_base_quantity(self, value: Decimal) -> Decimal:
        if value <= 0:
            raise serializers.ValidationError("Debe ser mayor que cero.")
        return value

    def validate_expected_yield_percent(self, value: Decimal | None) -> Decimal | None:
        if value is not None and not 0 < value <= 100:
            raise serializers.ValidationError("Usa un porcentaje mayor que 0 y hasta 100.")
        return value

    def validate_min_scale_quantity(self, value: Decimal | None) -> Decimal | None:
        if value is not None and value <= 0:
            raise serializers.ValidationError("Debe ser mayor que cero.")
        return value

    def validate_max_scale_quantity(self, value: Decimal | None) -> Decimal | None:
        return self.validate_min_scale_quantity(value)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        current: RecipeVersion | None = self.context.get("version")

        def value(name: str) -> Any:
            if name in attrs:
                return attrs[name]
            return getattr(current, name, None) if current is not None else None

        low, high = value("min_scale_quantity"), value("max_scale_quantity")
        if low is not None and high is not None and low > high:
            raise serializers.ValidationError(
                {"max_scale_quantity": ["No puede ser menor que la cantidad mínima."]}
            )
        start, end = value("effective_from"), value("effective_to")
        if start is not None and end is not None and end < start:
            raise serializers.ValidationError(
                {"effective_to": ["No puede ser anterior a la fecha inicial."]}
            )
        return attrs


class CloneSerializer(StrictMixin, serializers.Serializer[None]):
    effective_from = serializers.DateField(required=False)
    effective_to = serializers.DateField(required=False, allow_null=True)
    change_summary = ParagraphField(DESCRIPTION_MAX, required=False)


class ComponentRowSerializer(StrictMixin, serializers.Serializer[None]):
    line_no = serializers.IntegerField(min_value=1, max_value=99999)
    sequence = serializers.IntegerField(min_value=1, max_value=99999, required=False)
    phase = LineField(PHASE_MAX, required=False)
    material = Visible(Material)
    quantity = QuantityField()
    uom = Visible(UnitOfMeasure)
    tolerance_mode = serializers.ChoiceField(choices=ToleranceMode.choices, required=False)
    lower_tolerance = QuantityField(required=False)
    upper_tolerance = QuantityField(required=False)
    optional = StrictBoolean(required=False)
    is_balance = StrictBoolean(required=False)

    def validate_quantity(self, value: Decimal) -> Decimal:
        if value <= 0:
            raise serializers.ValidationError("Debe ser mayor que cero.")
        return value

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        attrs.setdefault("sequence", attrs["line_no"])
        attrs.setdefault("phase", "")
        attrs.setdefault("tolerance_mode", ToleranceMode.PERCENTAGE)
        attrs.setdefault("lower_tolerance", Decimal(0))
        attrs.setdefault("upper_tolerance", Decimal(0))
        attrs.setdefault("optional", False)
        attrs.setdefault("is_balance", False)
        return attrs


class ComponentsSerializer(StrictMixin, serializers.Serializer[None]):
    components = ComponentRowSerializer(many=True, max_length=MAX_LINES, allow_empty=True)


class ParameterRowSerializer(StrictMixin, serializers.Serializer[None]):
    code = CodeField(max_code=CODE_MAX)
    name = LineField(NAME_MAX)
    equipment_type = Visible(EquipmentType, required=False, allow_null=True)
    target = QuantityField()
    min_value = QuantityField()
    max_value = QuantityField()
    uom = Visible(UnitOfMeasure, required=False, allow_null=True)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if not attrs["min_value"] <= attrs["target"] <= attrs["max_value"]:
            raise serializers.ValidationError(
                {"target": ["Se requiere mínimo ≤ objetivo ≤ máximo."]}
            )
        attrs.setdefault("equipment_type", None)
        attrs.setdefault("uom", None)
        return attrs


class ParametersSerializer(StrictMixin, serializers.Serializer[None]):
    parameters = ParameterRowSerializer(many=True, max_length=MAX_PARAMETERS, allow_empty=True)


class AttachmentSerializer(StrictMixin, serializers.Serializer[None]):
    file = serializers.FileField(allow_empty_file=False)
    document_type = serializers.ChoiceField(choices=DocumentType.choices)
    is_binding = serializers.ChoiceField(choices=["true", "false"], required=False, default="false")


__all__ = [
    "AttachmentSerializer",
    "CloneSerializer",
    "CommentSerializer",
    "ComponentsSerializer",
    "ParametersSerializer",
    "ReasonSerializer",
    "RecipeSerializer",
    "RecipeTypeSerializer",
    "VersionDetailSerializer",
    "VersionSerializer",
    "VersionWriteSerializer",
    "fixed",
]
