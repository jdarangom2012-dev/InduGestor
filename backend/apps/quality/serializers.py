"""Entradas validadas y representaciones de la API de calidad.

Las entradas rechazan campos desconocidos. Los valores numéricos llegan como ``Decimal`` y se
devuelven como texto con 6 decimales.
"""

from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from apps.assets.serializers import LineField, StrictBoolean, StrictMixin
from apps.catalog.validators import clean_reason
from apps.security.serializers import user_ref

from .models import (
    CODE_MAX,
    LONG_TEXT_MAX,
    NAME_MAX,
    SAMPLE_MAX,
    TEXT_MAX,
    VALUE_DIGITS,
    VALUE_PLACES,
    CleaningRecord,
    DataType,
    DecisionStatus,
    Disposition,
    Frequency,
    Inspection,
    InspectionEvidence,
    InspectionResult,
    NonConformance,
    QualityDecision,
    QualityPlan,
    QualityPlanVersion,
    QualityPolicy,
    RuleAction,
    SequenceRule,
    Severity,
    Stage,
)
from .services import fixed, parameter_data


def _reason_text(value: str) -> str:
    try:
        return clean_reason(value)
    except DjangoValidationError as error:
        raise serializers.ValidationError(list(error.messages)) from None


class Strict(StrictMixin, serializers.Serializer[None]):
    pass


def _value(**kwargs: Any) -> serializers.DecimalField:
    return serializers.DecimalField(
        max_digits=VALUE_DIGITS, decimal_places=VALUE_PLACES, allow_null=True, **kwargs
    )


class ReasonSerializer(Strict):
    reason = serializers.CharField(max_length=TEXT_MAX)

    def validate_reason(self, value: str) -> str:
        return _reason_text(value)


class CommentSerializer(Strict):
    comment = LineField(TEXT_MAX, required=False)


class PolicySerializer(Strict):
    allow_pending_consumption = StrictBoolean(required=False)


class PlanCreateSerializer(Strict):
    company = serializers.UUIDField()
    product = serializers.UUIDField()
    stage = serializers.ChoiceField(choices=Stage.choices)
    code = serializers.CharField(max_length=CODE_MAX)
    name = LineField(NAME_MAX)


class PlanUpdateSerializer(Strict):
    name = LineField(NAME_MAX, required=False)
    is_active = StrictBoolean(required=False)


class OptionSerializer(Strict):
    value = LineField(100)
    conforming = StrictBoolean()


class ParameterSerializer(Strict):
    code = serializers.RegexField(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$", max_length=CODE_MAX)
    name = LineField(NAME_MAX)
    method = LineField(NAME_MAX, required=False)
    data_type = serializers.ChoiceField(choices=DataType.choices)
    uom = serializers.UUIDField(required=False, allow_null=True)
    target = _value(required=False)
    min_value = _value(required=False)
    max_value = _value(required=False)
    min_inclusive = StrictBoolean(required=False)
    max_inclusive = StrictBoolean(required=False)
    expected_boolean = serializers.BooleanField(required=False, allow_null=True)
    options = OptionSerializer(many=True, required=False)
    required = StrictBoolean(required=False)
    critical = StrictBoolean(required=False)


class VersionSerializer(Strict):
    frequency = serializers.ChoiceField(choices=Frequency.choices, required=False)
    frequency_value = serializers.IntegerField(
        min_value=1, max_value=100000, required=False, allow_null=True
    )
    effective_from = serializers.DateField(required=False)
    effective_to = serializers.DateField(required=False, allow_null=True)
    change_summary = LineField(TEXT_MAX, required=False)
    parameters = ParameterSerializer(many=True, required=False)


class InspectionCreateSerializer(Strict):
    batch = serializers.UUIDField()
    stage = serializers.ChoiceField(choices=Stage.choices)
    sample_code = LineField(SAMPLE_MAX, required=False)
    cycle_no = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    sampling_time = serializers.DateTimeField(required=False, allow_null=True)
    comment = LineField(TEXT_MAX, required=False)


class ResultSerializer(Strict):
    parameter = serializers.CharField(max_length=CODE_MAX)
    value = serializers.JSONField()


class ResultsSerializer(Strict):
    results = ResultSerializer(many=True, allow_empty=False, max_length=100)


class EvidenceSerializer(StrictMixin, serializers.Serializer[None]):
    file = serializers.FileField(allow_empty_file=False)


class DecisionSerializer(Strict):
    status = serializers.ChoiceField(choices=DecisionStatus.choices)
    reason = serializers.CharField(max_length=TEXT_MAX, required=False, allow_blank=True)
    expected_status = serializers.CharField(max_length=30, required=False)
    inspection = serializers.UUIDField(required=False, allow_null=True)


class NonConformanceCreateSerializer(Strict):
    plant = serializers.UUIDField()
    severity = serializers.ChoiceField(choices=Severity.choices)
    description = serializers.CharField(max_length=LONG_TEXT_MAX)
    batch = serializers.UUIDField(required=False, allow_null=True)
    inspection = serializers.UUIDField(required=False, allow_null=True)


class TreatSerializer(Strict):
    disposition = serializers.ChoiceField(choices=Disposition.choices)
    treatment = serializers.CharField(max_length=LONG_TEXT_MAX, required=False, allow_blank=True)


class CloseSerializer(Strict):
    comment = serializers.CharField(max_length=TEXT_MAX)
    disposition = serializers.ChoiceField(choices=Disposition.choices, required=False)


class RuleSerializer(Strict):
    company = serializers.UUIDField()
    code = serializers.RegexField(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$", max_length=CODE_MAX)
    line = serializers.UUIDField(required=False, allow_null=True)
    source_recipe = serializers.UUIDField(required=False, allow_null=True)
    source_material = serializers.UUIDField(required=False, allow_null=True)
    target_recipe = serializers.UUIDField()
    action = serializers.ChoiceField(choices=RuleAction.choices)
    cleaning_valid_hours = serializers.IntegerField(
        min_value=1, max_value=8760, required=False, allow_null=True
    )
    description = LineField(TEXT_MAX, required=False)


class CleaningSerializer(Strict):
    line = serializers.UUIDField()
    cleaning_type = LineField(NAME_MAX)
    started_at = serializers.DateTimeField()
    ended_at = serializers.DateTimeField()
    responsible = serializers.UUIDField(required=False, allow_null=True)
    observation = LineField(TEXT_MAX, required=False)


# --- Representaciones ------------------------------------------------------------------------------


def _ref(obj: Any, *fields: str) -> dict[str, Any] | None:
    if obj is None:
        return None
    return {"id": str(obj.pk), **{name: getattr(obj, name) for name in fields}}


def policy_data(policy: QualityPolicy) -> dict[str, Any]:
    return {
        "plant": str(policy.plant_id),
        "allow_pending_consumption": policy.allow_pending_consumption,
        "updated_at": policy.updated_at.isoformat() if policy.updated_at else None,
    }


def version_summary(version: QualityPlanVersion) -> dict[str, Any]:
    return {
        "id": str(version.pk),
        "version_no": version.version_no,
        "status": version.status,
        "frequency": version.frequency,
        "frequency_value": version.frequency_value,
        "effective_from": version.effective_from.isoformat(),
        "effective_to": version.effective_to.isoformat() if version.effective_to else None,
        "approved_at": version.approved_at.isoformat() if version.approved_at else None,
    }


def plan_data(plan: QualityPlan, capabilities: dict[str, bool] | None = None) -> dict[str, Any]:
    versions = list(plan.versions.order_by("-version_no"))
    approved = next((v for v in versions if v.status == "approved"), None)
    open_version = next((v for v in versions if v.status in ("draft", "submitted")), None)
    data = {
        "id": str(plan.pk),
        "company": str(plan.company_id),
        "product": _ref(plan.product, "code", "name"),
        "stage": plan.stage,
        "code": plan.code,
        "name": plan.name,
        "is_active": plan.is_active,
        "approved_version": version_summary(approved) if approved else None,
        "open_version": version_summary(open_version) if open_version else None,
        "versions": [version_summary(v) for v in versions],
        "created_at": plan.created_at.isoformat(),
        "updated_at": plan.updated_at.isoformat(),
    }
    if capabilities is not None:
        data["capabilities"] = capabilities
    return data


def version_data(
    version: QualityPlanVersion, capabilities: dict[str, bool] | None = None
) -> dict[str, Any]:
    plan = version.plan
    data = version_summary(version) | {
        "plan": {"id": str(plan.pk), "code": plan.code, "name": plan.name, "stage": plan.stage},
        "product": _ref(plan.product, "code", "name"),
        "change_summary": version.change_summary,
        "content_hash": version.content_hash,
        "parameters": [
            parameter_data(p) for p in version.parameters.select_related("uom").order_by("position")
        ],
        "created_by": user_ref(version.created_by),
        "submitted_by": user_ref(version.submitted_by),
        "submitted_at": version.submitted_at.isoformat() if version.submitted_at else None,
        "approved_by": user_ref(version.approved_by),
        "obsoleted_at": version.obsoleted_at.isoformat() if version.obsoleted_at else None,
    }
    if capabilities is not None:
        data["capabilities"] = capabilities
    return data


def result_data(result: InspectionResult) -> dict[str, Any]:
    kind = result.parameter.get("data_type")
    value: Any
    if kind == DataType.NUMERIC:
        value = fixed(result.value_numeric)
    elif kind == DataType.BOOLEAN:
        value = result.value_boolean
    else:
        value = result.value_text
    return {
        "parameter": result.parameter_code,
        "name": result.parameter.get("name"),
        "data_type": kind,
        "value": value,
        "uom": (result.parameter.get("uom") or {}).get("symbol"),
        "conformity": result.conformity,
        "recorded_by": user_ref(result.recorded_by),
        "recorded_at": result.recorded_at.isoformat(),
    }


def evidence_data(item: InspectionEvidence) -> dict[str, Any]:
    return {
        "id": str(item.pk),
        "file_name": item.file_name,
        "content_type": item.content_type,
        "size": item.size,
        "sha256": item.sha256,
        "uploaded_by": user_ref(item.uploaded_by),
        "uploaded_at": item.uploaded_at.isoformat(),
    }


def batch_ref(batch: Any) -> dict[str, Any]:
    return {
        "id": str(batch.pk),
        "code": batch.code,
        "quality_status": batch.quality_status,
        "product": _ref(batch.product, "code", "name"),
    }


def inspection_data(
    inspection: Inspection, *, detail: bool = False, capabilities: dict[str, bool] | None = None
) -> dict[str, Any]:
    snapshot = inspection.plan_snapshot
    data: dict[str, Any] = {
        "id": str(inspection.pk),
        "plant": str(inspection.plant_id),
        "batch": batch_ref(inspection.batch),
        "run": str(inspection.run_id) if inspection.run_id else None,
        "stage": inspection.stage,
        "plan": snapshot.get("plan"),
        "version": snapshot.get("version"),
        "sample_code": inspection.sample_code,
        "cycle_no": inspection.cycle_no,
        "sampling_time": inspection.sampling_time.isoformat(),
        "inspector": user_ref(inspection.inspector),
        "status": inspection.status,
        "conformity": inspection.conformity,
        "comment": inspection.comment,
        "completed_at": inspection.completed_at.isoformat() if inspection.completed_at else None,
    }
    if detail:
        results = {
            r.parameter_code.lower(): r for r in inspection.results.select_related("recorded_by")
        }
        data["parameters"] = [
            p
            | {
                "result": result_data(results[p["code"].lower()])
                if p["code"].lower() in results
                else None
            }
            for p in snapshot.get("parameters", [])
        ]
        data["evidences"] = [
            evidence_data(e)
            for e in inspection.evidences.select_related("uploaded_by").defer("content")
        ]
    if capabilities is not None:
        data["capabilities"] = capabilities
    return data


def decision_data(decision: QualityDecision) -> dict[str, Any]:
    return {
        "id": str(decision.pk),
        "batch": str(decision.batch_id),
        "status": decision.status,
        "previous_status": decision.previous_status,
        "reason": decision.reason,
        "override": decision.override,
        "automatic": decision.automatic,
        "inspection": str(decision.inspection_id) if decision.inspection_id else None,
        "actor": user_ref(decision.actor),
        "created_at": decision.created_at.isoformat(),
    }


def nonconformance_data(
    nc: NonConformance, capabilities: dict[str, bool] | None = None
) -> dict[str, Any]:
    data = {
        "id": str(nc.pk),
        "plant": str(nc.plant_id),
        "code": nc.code,
        "batch": _ref(nc.batch, "code"),
        "inspection": str(nc.inspection_id) if nc.inspection_id else None,
        "severity": nc.severity,
        "description": nc.description,
        "disposition": nc.disposition or None,
        "status": nc.status,
        "treatment": nc.treatment,
        "closing_comment": nc.closing_comment,
        "opened_by": user_ref(nc.opened_by),
        "created_at": nc.created_at.isoformat(),
        "treated_at": nc.treated_at.isoformat() if nc.treated_at else None,
        "closed_by": user_ref(nc.closed_by),
        "closed_at": nc.closed_at.isoformat() if nc.closed_at else None,
    }
    if capabilities is not None:
        data["capabilities"] = capabilities
    return data


def rule_data(rule: SequenceRule) -> dict[str, Any]:
    return {
        "id": str(rule.pk),
        "company": str(rule.company_id),
        "code": rule.code,
        "version_no": rule.version_no,
        "line": _ref(rule.line, "code", "name"),
        "source_recipe": _ref(rule.source_recipe, "code", "name"),
        "source_material": _ref(rule.source_material, "code", "name"),
        "target_recipe": _ref(rule.target_recipe, "code", "name"),
        "action": rule.action,
        "cleaning_valid_hours": rule.cleaning_valid_hours,
        "description": rule.description,
        "is_active": rule.is_active,
        "created_by": user_ref(rule.created_by),
        "created_at": rule.created_at.isoformat(),
        "deactivated_at": rule.deactivated_at.isoformat() if rule.deactivated_at else None,
    }


def cleaning_data(record: CleaningRecord) -> dict[str, Any]:
    return {
        "id": str(record.pk),
        "plant": str(record.plant_id),
        "line": _ref(record.line, "code", "name"),
        "cleaning_type": record.cleaning_type,
        "started_at": record.started_at.isoformat(),
        "ended_at": record.ended_at.isoformat(),
        "responsible": user_ref(record.responsible),
        "observation": record.observation,
        "recorded_by": user_ref(record.recorded_by),
        "created_at": record.created_at.isoformat(),
    }


def pending_data(item: dict[str, Any]) -> dict[str, Any]:
    run = item["run"]
    return {
        "kind": item["kind"],
        "stage": item["stage"],
        "due": item["due"],
        "plan": item["plan"],
        "batch": batch_ref(item["batch"]),
        "run": {"id": str(run.pk), "status": run.status, "started_at": run.started_at.isoformat()},
        "line": {"id": str(run.line_id), "code": run.line.code, "name": run.line.name},
        "order": {"id": str(run.order_id), "order_no": run.order.order_no},
    }
