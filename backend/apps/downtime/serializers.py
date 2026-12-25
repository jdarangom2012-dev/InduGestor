"""Entradas validadas y representaciones de la API de paros y calendario.

Las entradas rechazan campos desconocidos. Las horas llegan y salen en ISO 8601 con zona; se
guardan en UTC.
"""

from typing import Any

from rest_framework import serializers

from apps.assets.serializers import LineField, StrictBoolean, StrictMixin
from apps.security.serializers import user_ref

from .models import (
    CODE_CHECK,
    CODE_MAX,
    MAX_BREAK_MINUTES,
    NAME_MAX,
    TEXT_MAX,
    CalendarException,
    DowntimeEvent,
    DowntimeReason,
    ExceptionKind,
    LossCategory,
    ShiftBreak,
)
from .services import seconds


class Strict(StrictMixin, serializers.Serializer[None]):
    pass


class ReasonCreateSerializer(Strict):
    company = serializers.UUIDField()
    parent = serializers.UUIDField(required=False, allow_null=True)
    code = serializers.RegexField(CODE_CHECK, max_length=CODE_MAX)
    name = LineField(NAME_MAX)
    planned = StrictBoolean(required=False, default=False)
    category = serializers.ChoiceField(choices=LossCategory.choices)
    equipment_types = serializers.ListField(
        child=serializers.UUIDField(), required=False, max_length=50
    )


class ReasonUpdateSerializer(Strict):
    name = LineField(NAME_MAX, required=False)
    planned = StrictBoolean(required=False)
    category = serializers.ChoiceField(choices=LossCategory.choices, required=False)
    is_active = StrictBoolean(required=False)
    equipment_types = serializers.ListField(
        child=serializers.UUIDField(), required=False, max_length=50
    )


class PauseLinkSerializer(Strict):
    execution_reason = serializers.UUIDField()
    reason = serializers.UUIDField(allow_null=True)


class ManualEventSerializer(Strict):
    line = serializers.UUIDField()
    equipment = serializers.UUIDField(required=False, allow_null=True)
    started_at = serializers.DateTimeField()
    ended_at = serializers.DateTimeField(required=False, allow_null=True)
    reason = serializers.UUIDField(required=False, allow_null=True)
    comment = LineField(TEXT_MAX, required=False)


class EndSerializer(Strict):
    ended_at = serializers.DateTimeField()


class ClassifySerializer(Strict):
    reason = serializers.UUIDField()
    comment = LineField(TEXT_MAX, required=False)


class CorrectSerializer(Strict):
    reason = serializers.UUIDField(required=False, allow_null=True)
    started_at = serializers.DateTimeField(required=False, allow_null=True)
    ended_at = serializers.DateTimeField(required=False, allow_null=True)
    correction_reason = serializers.CharField(max_length=TEXT_MAX, allow_blank=True)


class BreakSerializer(Strict):
    shift = serializers.UUIDField()
    name = LineField(NAME_MAX)
    start_time = serializers.TimeField()
    minutes = serializers.IntegerField(min_value=1, max_value=MAX_BREAK_MINUTES)


class ExceptionSerializer(Strict):
    date = serializers.DateField()
    kind = serializers.ChoiceField(choices=ExceptionKind.choices)
    shift = serializers.UUIDField(required=False, allow_null=True)
    start_time = serializers.TimeField(required=False, allow_null=True)
    end_time = serializers.TimeField(required=False, allow_null=True)
    name = LineField(NAME_MAX)


# --- Representaciones -----------------------------------------------------------------------------


def _ref(obj: Any, *fields: str) -> dict[str, Any] | None:
    if obj is None:
        return None
    return {"id": str(obj.pk), **{name: getattr(obj, name) for name in fields}}


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


def reason_ref(reason: DowntimeReason | None) -> dict[str, Any] | None:
    if reason is None:
        return None
    return {
        "id": str(reason.pk),
        "code": reason.code,
        "name": reason.name,
        "planned": reason.planned,
        "category": reason.category,
    }


def reason_data(reason: DowntimeReason, *, children: int | None = None) -> dict[str, Any]:
    return {
        "id": str(reason.pk),
        "company": str(reason.company_id),
        "parent": str(reason.parent_id) if reason.parent_id else None,
        "level": reason.level,
        "code": reason.code,
        "name": reason.name,
        "planned": reason.planned,
        "category": reason.category,
        "equipment_types": [
            _ref(t, "code", "name") for t in reason.equipment_types.all().order_by("code")
        ],
        "is_active": reason.is_active,
        "active_children": children,
        "created_at": reason.created_at.isoformat(),
    }


def event_data(event: DowntimeEvent, *, conflict: bool = False) -> dict[str, Any]:
    return {
        "id": str(event.pk),
        "plant": str(event.plant_id),
        "line": _ref(event.line, "code", "name"),
        "equipment": _ref(event.equipment, "code", "name"),
        "run": (
            {"id": str(event.run_id), "batch": event.run.batch.code if event.run else None}
            if event.run_id
            else None
        ),
        "source": event.source,
        "reason": reason_ref(event.reason),
        "status": "unclassified" if event.reason_id is None else "classified",
        "started_at": event.started_at.isoformat(),
        "ended_at": _iso(event.ended_at),
        "duration_seconds": seconds(event.started_at, event.ended_at),
        "comment": event.comment,
        "corrects": str(event.corrects_id) if event.corrects_id else None,
        "correction_reason": event.correction_reason,
        "superseded_by": str(event.superseded_by_id) if event.superseded_by_id else None,
        "conflict": conflict,
        "classified_by": user_ref(event.classified_by),
        "classified_at": _iso(event.classified_at),
        "created_by": user_ref(event.created_by),
        "created_at": event.created_at.isoformat(),
    }


def break_data(brk: ShiftBreak) -> dict[str, Any]:
    return {
        "id": str(brk.pk),
        "shift": _ref(brk.shift, "code", "name"),
        "name": brk.name,
        "start_time": brk.start_time.strftime("%H:%M"),
        "minutes": brk.minutes,
        "added_in": brk.added_in,
        "removed_in": brk.removed_in,
    }


def exception_data(exc: CalendarException) -> dict[str, Any]:
    return {
        "id": str(exc.pk),
        "date": exc.date.isoformat(),
        "kind": exc.kind,
        "shift": _ref(exc.shift, "code", "name"),
        "start_time": exc.start_time.strftime("%H:%M") if exc.start_time else None,
        "end_time": exc.end_time.strftime("%H:%M") if exc.end_time else None,
        "name": exc.name,
        "added_in": exc.added_in,
        "removed_in": exc.removed_in,
    }
