"""API v1 del piloto y la aceptación (Sprint 17, decisiones 5, 6 y 10).

- ``GET /pilot/scenarios/``: catálogo por rol y componente.
- ``GET|POST /pilot/runs/``: rondas visibles; crear una en una planta (``pilot.record``).
- ``GET /pilot/runs/{id}/``: ronda con escenarios, último resultado, resumen y bloqueos de go.
- ``POST /pilot/results/``: resultado de un escenario (idempotente con ``Idempotency-Key``).
- ``GET /pilot/runs/{id}/results/``: historial de resultados.
- ``GET|POST /pilot/runs/{id}/incidents/`` y ``GET|POST /pilot/incidents/{id}/`` (eventos).
- ``GET|POST /pilot/known-issues/`` y ``PATCH /pilot/known-issues/{id}/`` (``release.manage``).
- ``GET|POST /pilot/runs/{id}/acceptance/``: actas; firmar exige ``pilot.approve`` corporativo.
"""

from __future__ import annotations

from typing import Any

from django.db import connection, transaction
from django.db.models import QuerySet
from django.http import Http404
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.request import Request
from rest_framework.response import Response

from apps.assets.serializers import LineField
from apps.audit.models import AuditEvent
from apps.audit.services import record
from apps.catalog.serializers import TextField
from apps.downtime.serializers import Strict
from apps.organization.models import Plant
from apps.release.access import MANAGE
from apps.release.views import ReleaseViewSet
from apps.security.serializers import user_ref

from . import services
from .models import (
    SHORT_MAX,
    TEXT_MAX,
    AcceptanceRecord,
    Component,
    Decision,
    Incident,
    IncidentStatus,
    KnownIssue,
    KnownIssueStatus,
    PilotResult,
    PilotRun,
    PilotScenario,
    ResultStatus,
    RunStatus,
    Severity,
)

PAGE = frozenset({"page", "page_size"})


# --- Representación --------------------------------------------------------------------------


def scenario_data(item: PilotScenario) -> dict[str, Any]:
    return {
        "id": str(item.id),
        "code": item.code,
        "role": item.role,
        "component": item.component,
        "component_label": Component(item.component).label,
        "title": item.title,
        "steps": item.steps,
        "expected": item.expected,
    }


def result_data(item: PilotResult) -> dict[str, Any]:
    return {
        "id": str(item.id),
        "scenario": str(item.scenario_id),
        "status": item.status,
        "status_label": ResultStatus(item.status).label,
        "evidence": item.evidence,
        "notes": item.notes,
        "incident": (
            {"id": str(item.incident_id), "code": item.incident.code} if item.incident_id else None
        ),
        "recorded_by": user_ref(item.recorded_by),
        "created_at": item.created_at.isoformat(),
    }


def run_data(item: PilotRun) -> dict[str, Any]:
    return {
        "id": str(item.id),
        "name": item.name,
        "version": item.version,
        "segment": item.segment,
        "status": item.status,
        "status_label": RunStatus(item.status).label,
        "company": {
            "id": str(item.company_id),
            "code": item.company.code,
            "name": item.company.trade_name,
        },
        "plant": {"id": str(item.plant_id), "code": item.plant.code, "name": item.plant.name},
        "created_by": user_ref(item.created_by),
        "created_at": item.created_at.isoformat(),
    }


def incident_data(item: Incident, events: bool = False) -> dict[str, Any]:
    body: dict[str, Any] = {
        "id": str(item.id),
        "code": item.code,
        "run": str(item.run_id),
        "severity": item.severity,
        "severity_label": Severity(item.severity).label,
        "component": item.component,
        "component_label": Component(item.component).label,
        "title": item.title,
        "description": item.description,
        "status": item.status,
        "status_label": IncidentStatus(item.status).label,
        "resolution": item.resolution,
        "opened_by": user_ref(item.opened_by),
        "opened_at": item.opened_at.isoformat(),
        "resolved_at": item.resolved_at.isoformat() if item.resolved_at else None,
    }
    if events:
        body["events"] = [
            {
                "id": str(e.id),
                "kind": e.kind,
                "text": e.text,
                "data": e.data,
                "actor": user_ref(e.actor),
                "created_at": e.created_at.isoformat(),
            }
            for e in item.events.select_related("actor").order_by("created_at")
        ]
    return body


def known_data(item: KnownIssue) -> dict[str, Any]:
    return {
        "id": str(item.id),
        "code": item.code,
        "title": item.title,
        "description": item.description,
        "workaround": item.workaround,
        "severity": item.severity,
        "severity_label": Severity(item.severity).label,
        "component": item.component,
        "component_label": Component(item.component).label,
        "status": item.status,
        "status_label": KnownIssueStatus(item.status).label,
        "fixed_in": item.fixed_in,
        "incident": {"id": str(item.incident_id), "code": item.incident.code}
        if item.incident_id
        else None,
        "created_by": user_ref(item.created_by),
        "created_at": item.created_at.isoformat(),
        "updated_at": item.updated_at.isoformat(),
    }


def acceptance_data(item: AcceptanceRecord) -> dict[str, Any]:
    return {
        "id": str(item.id),
        "decision": item.decision,
        "decision_label": Decision(item.decision).label,
        "reason": item.reason,
        "conditions": item.conditions,
        "summary": item.summary,
        "version": item.version,
        "manifest": (
            {"id": str(item.manifest_id), "sha256": item.manifest.sha256}
            if item.manifest_id
            else None
        ),
        "approved_by": user_ref(item.approved_by),
        "created_at": item.created_at.isoformat(),
    }


# --- Entradas --------------------------------------------------------------------------------


class RunIn(Strict):
    plant = serializers.UUIDField()
    name = LineField(120)
    version = LineField(40, required=False)
    segment = LineField(80, required=False)


class ResultIn(Strict):
    run = serializers.UUIDField()
    scenario = serializers.UUIDField()
    status = serializers.ChoiceField(choices=ResultStatus.choices)
    evidence = TextField(TEXT_MAX, single_line=False)
    notes = TextField(TEXT_MAX, single_line=False, required=False)
    incident = serializers.UUIDField(required=False, allow_null=True)


class IncidentIn(Strict):
    severity = serializers.ChoiceField(choices=Severity.choices)
    component = serializers.ChoiceField(choices=Component.choices)
    title = LineField(SHORT_MAX)
    description = TextField(TEXT_MAX, single_line=False)


class IncidentEventIn(Strict):
    action = serializers.ChoiceField(choices=["note", "status", "severity", "resolve", "reopen"])
    text = TextField(TEXT_MAX, single_line=False, required=False)
    status = serializers.ChoiceField(choices=IncidentStatus.choices, required=False)
    severity = serializers.ChoiceField(choices=Severity.choices, required=False)


class KnownIssueIn(Strict):
    title = LineField(SHORT_MAX)
    description = TextField(TEXT_MAX, single_line=False)
    workaround = TextField(TEXT_MAX, single_line=False, required=False)
    severity = serializers.ChoiceField(choices=Severity.choices)
    component = serializers.ChoiceField(choices=Component.choices)
    incident = serializers.UUIDField(required=False, allow_null=True)


class KnownIssuePatch(Strict):
    title = LineField(SHORT_MAX, required=False)
    description = TextField(TEXT_MAX, single_line=False, required=False)
    workaround = TextField(TEXT_MAX, single_line=False, required=False)
    severity = serializers.ChoiceField(choices=Severity.choices, required=False)
    status = serializers.ChoiceField(choices=KnownIssueStatus.choices, required=False)
    fixed_in = LineField(40, required=False)


class AcceptanceIn(Strict):
    decision = serializers.ChoiceField(choices=Decision.choices)
    reason = TextField(TEXT_MAX, single_line=False)
    conditions = TextField(TEXT_MAX, single_line=False, required=False)


# --- Vistas ----------------------------------------------------------------------------------


class PilotViewSet(ReleaseViewSet):
    entity = "pilot"
    gate = "view_pilot"
    denied_action = AuditEvent.Action.PILOT_DENIED
    http_method_names = ["get", "post", "patch", "head", "options"]

    def runs(self) -> QuerySet[PilotRun]:
        return PilotRun.objects.filter(self.access.pilot_plants_q()).select_related(
            "company", "plant", "created_by"
        )

    def run_for_write(self, pk: Any) -> PilotRun:
        run = self.find(self.runs(), str(pk))
        if not self.access.can_record(run.plant):
            raise PermissionDenied()
        return run

    def audit(
        self, action: str, entity: str, entity_id: Any, run: PilotRun, **details: Any
    ) -> None:
        record(
            self.request._request,
            action,
            actor=self.request.user,
            entity_type=entity,
            entity_id=str(entity_id),
            company_id=run.company_id,
            plant_id=run.plant_id,
            **details,
        )


class ScenarioViewSet(PilotViewSet):
    def list(self, request: Request) -> Response:
        items = PilotScenario.objects.filter(active=True).order_by("position", "code")
        return Response(
            {
                "items": [scenario_data(s) for s in items],
                "components": [{"code": c.value, "label": c.label} for c in Component],
                "severities": [{"code": s.value, "label": s.label} for s in Severity],
            }
        )


class RunViewSet(PilotViewSet):
    list_params = PAGE | {"status"}
    action_params = {"retrieve": frozenset(), "create": frozenset(), "results": PAGE}

    def list(self, request: Request) -> Response:
        queryset = self.runs().order_by("-created_at")
        status = self.choice_param("status", RunStatus.values)
        if status:
            queryset = queryset.filter(status=status)
        return self.page(queryset, run_data)

    def create(self, request: Request) -> Response:
        def perform() -> Response:
            data = self.parse(RunIn)
            plant = Plant.objects.filter(pk=data["plant"], is_active=True).first()
            if plant is None or not self.access.can_record(plant):
                raise services._neutral("plant")
            run = services.create_run(
                request.user, plant, data["name"], data.get("version", ""), data.get("segment", "")
            )
            run = self.runs().get(pk=run.pk)
            self.audit(AuditEvent.Action.PILOT_RUN_CREATED, "pilot_run", run.id, run, name=run.name)
            return Response(run_data(run), status=201)

        return self.mutate("run_create", "-", perform)

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        run = self.find(self.runs(), pk or "")
        latest = services.latest_results(run)
        data = services.summary(run)
        scenarios = PilotScenario.objects.filter(active=True).order_by("position", "code")
        return Response(
            {
                **run_data(run),
                "summary": data,
                "go_blockers": services.go_blockers(data),
                "can_record": run.status == RunStatus.OPEN and self.access.can_record(run.plant),
                "can_approve": run.status == RunStatus.OPEN
                and self.access.can_approve(run.company_id),
                "scenarios": [
                    {
                        **scenario_data(s),
                        "result": result_data(latest[s.id]) if s.id in latest else None,
                    }
                    for s in scenarios
                ],
            }
        )

    def results(self, request: Request, pk: str | None = None) -> Response:
        run = self.find(self.runs(), pk or "")
        queryset = PilotResult.objects.filter(run=run).select_related(
            "recorded_by", "incident", "scenario"
        )
        return self.page(queryset.order_by("-created_at"), result_data)


class ResultViewSet(PilotViewSet):
    action_params = {"create": frozenset()}

    def create(self, request: Request) -> Response:
        def perform() -> Response:
            data = self.parse(ResultIn)
            try:
                run = self.run_for_write(data["run"])
            except Http404:  # referencia en el cuerpo fuera del alcance: 400 neutral
                raise services._neutral("run") from None
            item = services.record_result(
                request.user,
                run,
                data["scenario"],
                data["status"],
                data["evidence"],
                data.get("notes", ""),
                data.get("incident"),
            )
            self.audit(
                AuditEvent.Action.PILOT_RESULT_RECORDED,
                "pilot_result",
                item.id,
                run,
                scenario=item.scenario.code,
                status=item.status,
            )
            return Response(result_data(item), status=201)

        return self.mutate("result", "-", perform)


class IncidentViewSet(PilotViewSet):
    list_params = PAGE | {"status"}
    action_params = {
        "run_list": PAGE | {"status"},
        "run_create": frozenset(),
        "retrieve": frozenset(),
        "event": frozenset(),
    }

    def incidents(self) -> QuerySet[Incident]:
        return Incident.objects.filter(self.access.pilot_plants_q("run__")).select_related(
            "run", "opened_by"
        )

    def run_list(self, request: Request, pk: str | None = None) -> Response:
        run = self.find(self.runs(), pk or "")
        queryset = Incident.objects.filter(run=run).select_related("run", "opened_by")
        status = self.choice_param("status", IncidentStatus.values)
        if status:
            queryset = queryset.filter(status=status)
        return self.page(queryset.order_by("-opened_at"), incident_data)

    def run_create(self, request: Request, pk: str | None = None) -> Response:
        run = self.run_for_write(pk)

        def perform() -> Response:
            data = self.parse(IncidentIn)
            item = services.open_incident(
                request.user,
                run,
                data["severity"],
                data["component"],
                data["title"],
                data["description"],
            )
            self.audit(
                AuditEvent.Action.INCIDENT_OPENED,
                "incident",
                item.id,
                run,
                code=item.code,
                severity=item.severity,
            )
            return Response(incident_data(item, events=True), status=201)

        return self.mutate("incident", str(run.id), perform)

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        return Response(incident_data(self.find(self.incidents(), pk or ""), events=True))

    def event(self, request: Request, pk: str | None = None) -> Response:
        incident = self.find(self.incidents(), pk or "")
        if not self.access.can_record(incident.run.plant):
            raise PermissionDenied()

        def perform() -> Response:
            data = self.parse(IncidentEventIn)
            item = services.update_incident(
                request.user,
                incident,
                data["action"],
                data.get("text", ""),
                data.get("status"),
                data.get("severity"),
            )
            action = {
                "resolve": AuditEvent.Action.INCIDENT_RESOLVED,
            }.get(data["action"], AuditEvent.Action.INCIDENT_UPDATED)
            self.audit(
                action, "incident", item.id, incident.run, code=item.code, change=data["action"]
            )
            return Response(incident_data(item, events=True))

        return self.mutate("incident_event", str(incident.id), perform)


class KnownIssueViewSet(PilotViewSet):
    list_params = PAGE | {"status"}
    action_params = {"create": frozenset(), "partial_update": frozenset()}

    def _manage(self) -> None:
        if not self.access.companies(MANAGE):
            raise PermissionDenied()

    def list(self, request: Request) -> Response:
        queryset = KnownIssue.objects.select_related("incident", "created_by")
        status = self.choice_param("status", KnownIssueStatus.values)
        if status:
            queryset = queryset.filter(status=status)
        response = self.page(queryset.order_by("-number"), known_data)
        response.data["can_manage"] = bool(self.access.companies(MANAGE))
        return response

    def create(self, request: Request) -> Response:
        self._manage()

        def perform() -> Response:
            data = self.parse(KnownIssueIn)
            incident = None
            if data.get("incident"):
                incident = (
                    Incident.objects.filter(self.access.pilot_plants_q("run__"))
                    .filter(pk=data["incident"])
                    .first()
                )
                if incident is None:
                    raise services._neutral("incident")
            with transaction.atomic():
                # Numeración consecutiva sin huecos ni duplicados entre solicitudes simultáneas.
                with connection.cursor() as cursor:
                    cursor.execute("LOCK TABLE pilot_knownissue IN SHARE ROW EXCLUSIVE MODE")
                item = KnownIssue.objects.create(
                    number=services.next_known_number(),
                    title=data["title"],
                    description=data["description"],
                    workaround=data.get("workaround", ""),
                    severity=data["severity"],
                    component=data["component"],
                    incident=incident,
                    created_by=request.user,
                )
            record(
                request._request,
                AuditEvent.Action.KNOWN_ISSUE_SAVED,
                actor=request.user,
                entity_type="known_issue",
                entity_id=str(item.id),
                code=item.code,
                created=True,
            )
            return Response(known_data(item), status=201)

        return self.mutate("known_issue", "-", perform)

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        self._manage()
        item = self.find(KnownIssue.objects.select_related("incident", "created_by"), pk or "")

        def perform() -> Response:
            data = self.parse(KnownIssuePatch)
            status = data.get("status", item.status)
            fixed_in = data.get("fixed_in", item.fixed_in if status == "fixed" else "")
            if status == KnownIssueStatus.FIXED and not fixed_in:
                raise serializers.ValidationError(
                    {"fixed_in": ["Indica en qué versión se corrigió."]}
                )
            changes = {}
            for field in ("title", "description", "workaround", "severity"):
                if field in data and data[field] != getattr(item, field):
                    changes[field] = data[field]
                    setattr(item, field, data[field])
            if status != item.status or fixed_in != item.fixed_in:
                changes["status"] = status
                changes["fixed_in"] = fixed_in
                item.status = status
                item.fixed_in = fixed_in
            item.save()
            record(
                request._request,
                AuditEvent.Action.KNOWN_ISSUE_SAVED,
                actor=request.user,
                entity_type="known_issue",
                entity_id=str(item.id),
                changes=changes,
                code=item.code,
            )
            return Response(known_data(item))

        return self.mutate("known_issue_update", str(item.id), perform)


class AcceptanceViewSet(PilotViewSet):
    action_params = {"run_list": frozenset(), "run_create": frozenset()}

    def run_list(self, request: Request, pk: str | None = None) -> Response:
        run = self.find(self.runs(), pk or "")
        items = AcceptanceRecord.objects.filter(run=run).select_related("approved_by", "manifest")
        return Response({"items": [acceptance_data(a) for a in items.order_by("-created_at")]})

    def run_create(self, request: Request, pk: str | None = None) -> Response:
        run = self.find(self.runs(), pk or "")
        if not self.access.can_approve(run.company_id):
            raise PermissionDenied()

        def perform() -> Response:
            data = self.parse(AcceptanceIn)
            item = services.accept(
                request.user,
                self.access,
                run,
                data["decision"],
                data["reason"],
                data.get("conditions", ""),
            )
            self.audit(
                AuditEvent.Action.ACCEPTANCE_RECORDED,
                "acceptance",
                item.id,
                run,
                decision=item.decision,
                version=item.version,
            )
            return Response(acceptance_data(item), status=201)

        return self.mutate("acceptance", str(run.id), perform)
