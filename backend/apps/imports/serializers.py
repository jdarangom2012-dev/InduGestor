"""Serializadores de importación: formato de entrada y salida (reglas en ``services``)."""

from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Model
from rest_framework import serializers

from apps.assets.serializers import LineField, ParagraphField, StrictBoolean, StrictMixin
from apps.catalog.serializers import company_ref, user_name
from apps.catalog.validators import clean_reason
from apps.organization.models import Plant

from .access import get_access
from .models import (
    CODE_MAX,
    EXTERNAL_MAX,
    NAME_MAX,
    SYSTEM_MAX,
    TEXT_MAX,
    CodeMapping,
    ImportBatch,
    ImportPolicy,
    ImportProfile,
    ImportProfileVersion,
    MappingKind,
    ProfileVersionStatus,
)

NOT_VISIBLE = "No existe o no tienes acceso."
CODE_RE = r"^[A-Za-z0-9_./-]{1,50}$"


class ReasonSerializer(StrictMixin, serializers.Serializer[None]):
    reason = serializers.CharField()

    def validate_reason(self, value: str) -> str:
        try:
            return clean_reason(value)
        except DjangoValidationError as error:
            raise serializers.ValidationError(list(error.messages)) from None


class DefinitionField(serializers.JSONField):
    def to_internal_value(self, data: Any) -> Any:
        if not isinstance(data, dict):
            raise serializers.ValidationError("La definición debe ser un objeto JSON.")
        return data


class ProfileCreateSerializer(StrictMixin, serializers.Serializer[None]):
    company = serializers.UUIDField()
    code = serializers.RegexField(CODE_RE, max_length=CODE_MAX)
    name = LineField(NAME_MAX)
    description = ParagraphField(2000, required=False)
    source_system = serializers.RegexField(CODE_RE, max_length=SYSTEM_MAX)
    definition = DefinitionField()


class ProfileUpdateSerializer(StrictMixin, serializers.Serializer[None]):
    name = LineField(NAME_MAX, required=False)
    description = ParagraphField(2000, required=False)
    is_active = StrictBoolean(required=False)


class VersionWriteSerializer(StrictMixin, serializers.Serializer[None]):
    definition = DefinitionField(required=False)
    change_summary = LineField(TEXT_MAX, required=False)


class CloneSerializer(StrictMixin, serializers.Serializer[None]):
    change_summary = LineField(TEXT_MAX, required=False)


class ValidateSerializer(StrictMixin, serializers.Serializer[None]):
    definition = DefinitionField()


class MappingSerializer(StrictMixin, serializers.Serializer[None]):
    company = serializers.UUIDField(required=False)
    system = serializers.RegexField(CODE_RE, max_length=SYSTEM_MAX, required=False)
    kind = serializers.ChoiceField(choices=MappingKind.choices, required=False)
    external_code = LineField(EXTERNAL_MAX, required=False)
    internal_id = serializers.UUIDField(required=False, allow_null=True)
    internal_value = LineField(EXTERNAL_MAX, required=False)
    is_active = StrictBoolean(required=False)


class PolicySerializer(StrictMixin, serializers.Serializer[None]):
    require_dual_control = StrictBoolean(required=False)
    retention_days = serializers.IntegerField(required=False, min_value=1, max_value=3650)


class VisibleRef(serializers.PrimaryKeyRelatedField):  # type: ignore[type-arg]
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
        manager = self.model._default_manager
        if self.model is Plant:
            return manager.select_related("company").filter(access.plants_q("imports.upload"))
        if self.model is ImportProfileVersion:
            return manager.select_related("profile").filter(access.profiles_q())
        if self.model is ImportBatch:
            return manager.filter(access.batches_q())
        return manager.none()


class UploadSerializer(StrictMixin, serializers.Serializer[None]):
    plant = VisibleRef(Plant)
    profile_version = VisibleRef(ImportProfileVersion)
    file = serializers.FileField(required=False, allow_empty_file=True)
    header_file = serializers.FileField(required=False, allow_empty_file=True)
    detail_file = serializers.FileField(required=False, allow_empty_file=True)
    duplicate_reason = LineField(TEXT_MAX, required=False)
    reprocess_of = VisibleRef(ImportBatch, required=False, allow_null=True)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if attrs["profile_version"].company_id != attrs["plant"].company_id:
            raise serializers.ValidationError({"profile_version": [NOT_VISIBLE]})
        return attrs


# --- Salida ---------------------------------------------------------------------------------------


def profile_data(profile: ImportProfile, access: Any, *, versions: bool = False) -> dict[str, Any]:
    manage = access.can_company("imports.manage_profiles", profile.company_id)
    data: dict[str, Any] = {
        "id": str(profile.pk),
        "company": company_ref(profile.company),
        "code": profile.code,
        "name": profile.name,
        "description": profile.description,
        "source_system": profile.source_system,
        "is_active": profile.is_active,
        "approved_version": None,
        "created_at": profile.created_at.isoformat(),
        "updated_at": profile.updated_at.isoformat(),
        "capabilities": {"edit": manage, "create_version": manage},
    }
    approved = next(
        (v for v in profile.versions.all() if v.status == ProfileVersionStatus.APPROVED), None
    )
    if approved is not None:
        data["approved_version"] = {"id": str(approved.pk), "version_no": approved.version_no}
    if versions:
        data["versions"] = [
            version_data(v, access, definition=False)
            for v in sorted(profile.versions.all(), key=lambda v: -v.version_no)
        ]
    return data


def version_data(
    version: ImportProfileVersion, access: Any, *, definition: bool = True
) -> dict[str, Any]:
    manage = access.can_company("imports.manage_profiles", version.company_id)
    approve = access.can_company("imports.approve_profiles", version.company_id)
    data = {
        "id": str(version.pk),
        "profile": str(version.profile_id),
        "version_no": version.version_no,
        "status": version.status,
        "change_summary": version.change_summary,
        "format": version.definition.get("format"),
        "layout": version.definition.get("layout"),
        "mode": version.definition.get("mode", "atomic"),
        "cloned_from": str(version.cloned_from_id) if version.cloned_from_id else None,
        "approved_by": user_name(version.approved_by),
        "approved_at": version.approved_at.isoformat() if version.approved_at else None,
        "retired_at": version.retired_at.isoformat() if version.retired_at else None,
        "retire_reason": version.retire_reason,
        "created_by": user_name(version.created_by),
        "created_at": version.created_at.isoformat(),
        "capabilities": {
            "edit": manage and version.status == ProfileVersionStatus.DRAFT,
            "approve": approve and version.status == ProfileVersionStatus.DRAFT,
            "retire": approve and version.status == ProfileVersionStatus.APPROVED,
            "clone": manage,
        },
    }
    if definition:
        data["definition"] = version.definition
    return data


def mapping_data(mapping: CodeMapping) -> dict[str, Any]:
    return {
        "id": str(mapping.pk),
        "company": str(mapping.company_id),
        "system": mapping.system,
        "kind": mapping.kind,
        "external_code": mapping.external_code,
        "internal_id": str(mapping.internal_id) if mapping.internal_id else None,
        "internal_value": mapping.internal_value,
        "is_active": mapping.is_active,
        "updated_at": mapping.updated_at.isoformat(),
    }


def policy_data(policy: ImportPolicy) -> dict[str, Any]:
    return {
        "company": str(policy.company_id),
        "require_dual_control": policy.require_dual_control,
        "retention_days": policy.retention_days,
        "is_default": policy.pk is None or policy._state.adding,
    }


def batch_data(batch: ImportBatch, access: Any, *, detail: bool = False) -> dict[str, Any]:
    plant = (batch.plant_id, batch.company_id)
    open_state = batch.status in ("preview", "with_errors")
    data: dict[str, Any] = {
        "id": str(batch.pk),
        "company": str(batch.company_id),
        "plant": {"id": str(batch.plant_id), "code": batch.plant.code, "name": batch.plant.name},
        "profile": {
            "id": str(batch.profile_version.profile_id),
            "code": batch.profile_version.profile.code,
            "version_id": str(batch.profile_version_id),
            "version_no": batch.profile_version.version_no,
        },
        "source_system": batch.source_system,
        "mode": batch.mode,
        "status": batch.status,
        "counts": batch.counts,
        "expires_at": batch.expires_at.isoformat(),
        "created_by": user_name(batch.created_by),
        "created_at": batch.created_at.isoformat(),
        "confirmed_by": user_name(batch.confirmed_by),
        "confirmed_at": batch.confirmed_at.isoformat() if batch.confirmed_at else None,
        "capabilities": {
            "confirm": batch.status == "preview" and access.can("imports.confirm", plant),
            "cancel": open_state
            and (access.can("imports.upload", plant) or access.can("imports.confirm", plant)),
        },
    }
    if detail:
        data.update(
            {
                "reprocess_of": str(batch.reprocess_of_id) if batch.reprocess_of_id else None,
                "duplicate_reason": batch.duplicate_reason,
                "cancel_reason": batch.cancel_reason,
                "failure_code": batch.failure_code,
                "failure_message": batch.failure_message,
                "correlation_id": batch.correlation_id,
                "files": [
                    {
                        "id": str(f.pk),
                        "role": f.role,
                        "original_name": f.original_name,
                        "size": f.size,
                        "sha256": f.sha256,
                        "encoding": f.encoding,
                        "retained": f.stored.purged_at is None,
                    }
                    for f in batch.files.select_related("stored").order_by("role")
                ],
            }
        )
    return data


def staged_data(item: Any) -> dict[str, Any]:
    return {
        "id": str(item.pk),
        "external_no": item.external_no,
        "status": item.status,
        "comparison": item.comparison,
        "result": item.result,
        "target_order": str(item.target_order_id) if item.target_order_id else None,
        "result_order": str(item.result_order_id) if item.result_order_id else None,
        "source_row": item.source_row,
        "data": item.data,
        "raw": item.raw,
    }


def line_data(item: Any) -> dict[str, Any]:
    return {
        "id": str(item.pk),
        "staged_order": str(item.staged_order_id) if item.staged_order_id else None,
        "source_file": str(item.source_file_id),
        "source_row": item.source_row,
        "status": item.status,
        "data": item.data,
        "raw": item.raw,
    }


def message_data(item: Any) -> dict[str, Any]:
    return {
        "id": str(item.pk),
        "severity": item.severity,
        "code": item.code,
        "field": item.field,
        "message": item.message,
        "row": item.row,
        "file": str(item.file_id) if item.file_id else None,
        "staged_order": str(item.staged_order_id) if item.staged_order_id else None,
    }
