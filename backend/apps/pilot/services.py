"""Reglas del piloto (Sprint 17, decisiones 5 y 10).

- Un resultado es de solo inserción; vale el último de cada escenario en la ronda.
- Fallido o bloqueado exige observaciones; toda anotación lleva evidencia (qué se vio y dónde
  quedó la captura o el archivo).
- La incidencia lleva severidad S1 a S4 y una línea de tiempo de solo inserción; resolverla
  exige la resolución.
- **Go** exige todos los escenarios activos aprobados y ninguna incidencia S1 o S2 abierta.
  No-go y aplazar se pueden firmar siempre, con motivo. Un go cierra la ronda.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from django.db import transaction
from django.db.models import Max
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.release import manifest as release_manifest
from apps.release.models import ReleaseManifest

from .models import (
    BLOCKING_SEVERITIES,
    AcceptanceRecord,
    Decision,
    EventKind,
    Incident,
    IncidentEvent,
    IncidentStatus,
    KnownIssue,
    KnownIssueStatus,
    PilotResult,
    PilotRun,
    PilotScenario,
    ResultStatus,
    RunStatus,
)

NOT_VISIBLE = "No existe o no tienes acceso."


def _neutral(field: str) -> ValidationError:
    return ValidationError({field: [NOT_VISIBLE]})


def _ensure_open(run: PilotRun) -> None:
    if run.status != RunStatus.OPEN:
        raise ValidationError({"non_field_errors": ["La ronda ya fue aceptada (go)."]})


def latest_results(run: PilotRun) -> dict[Any, PilotResult]:
    latest: dict[Any, PilotResult] = {}
    for item in (
        PilotResult.objects.filter(run=run)
        .select_related("recorded_by", "incident")
        .order_by("created_at")
    ):  # El último de cada escenario queda en el diccionario.
        latest[item.scenario_id] = item
    return latest


def summary(run: PilotRun) -> dict[str, Any]:
    scenarios = list(PilotScenario.objects.filter(active=True))
    latest = latest_results(run)
    counts = Counter(latest[s.id].status if s.id in latest else "pending" for s in scenarios)
    by_role: dict[str, Counter[str]] = {}
    for s in scenarios:
        status = latest[s.id].status if s.id in latest else "pending"
        by_role.setdefault(s.role, Counter())[status] += 1
    open_incidents = Incident.objects.filter(run=run).exclude(status=IncidentStatus.RESOLVED)
    severity = Counter(open_incidents.values_list("severity", flat=True))
    return {
        "scenarios": len(scenarios),
        "passed": counts.get(ResultStatus.PASSED, 0),
        "failed": counts.get(ResultStatus.FAILED, 0),
        "blocked": counts.get(ResultStatus.BLOCKED, 0),
        "pending": counts.get("pending", 0),
        "open_incidents": {s: severity.get(s, 0) for s in ("S1", "S2", "S3", "S4")},
        "blocking_incidents": sum(severity.get(s, 0) for s in BLOCKING_SEVERITIES),
        "known_issues_open": KnownIssue.objects.filter(status=KnownIssueStatus.OPEN).count(),
        "by_role": {
            role: {k: c.get(k, 0) for k in ("passed", "failed", "blocked", "pending")}
            for role, c in sorted(by_role.items())
        },
    }


def go_blockers(data: dict[str, Any]) -> list[str]:
    reasons = []
    if data["pending"]:
        reasons.append(f"{data['pending']} escenario(s) sin ejecutar")
    if data["failed"]:
        reasons.append(f"{data['failed']} escenario(s) fallido(s)")
    if data["blocked"]:
        reasons.append(f"{data['blocked']} escenario(s) bloqueado(s)")
    if data["blocking_incidents"]:
        reasons.append(f"{data['blocking_incidents']} incidencia(s) S1/S2 abierta(s)")
    return reasons


def create_run(user: Any, plant: Any, name: str, version: str, segment: str) -> PilotRun:
    if PilotRun.objects.filter(plant=plant, name=name).exists():
        raise ValidationError({"name": ["Ya existe una ronda con ese nombre en la planta."]})
    return PilotRun.objects.create(
        company_id=plant.company_id,
        plant=plant,
        name=name,
        version=version or release_manifest.app_version_label(),
        segment=segment,
        created_by=user,
    )


def record_result(
    user: Any,
    run: PilotRun,
    scenario_id: Any,
    status: str,
    evidence: str,
    notes: str,
    incident_id: Any = None,
) -> PilotResult:
    with transaction.atomic():
        run = PilotRun.objects.select_for_update().get(pk=run.pk)
        _ensure_open(run)
        scenario = PilotScenario.objects.filter(pk=scenario_id, active=True).first()
        if scenario is None:
            raise _neutral("scenario")
        incident = None
        if incident_id:
            incident = Incident.objects.filter(pk=incident_id, run=run).first()
            if incident is None:
                raise _neutral("incident")
        if status != ResultStatus.PASSED and not notes:
            raise ValidationError({"notes": ["Explica qué falló o qué lo bloqueó."]})
        return PilotResult.objects.create(
            run=run,
            scenario=scenario,
            status=status,
            evidence=evidence,
            notes=notes,
            incident=incident,
            recorded_by=user,
        )


def open_incident(
    user: Any, run: PilotRun, severity: str, component: str, title: str, description: str
) -> Incident:
    with transaction.atomic():
        run = PilotRun.objects.select_for_update().get(pk=run.pk)
        _ensure_open(run)
        number = (Incident.objects.filter(run=run).aggregate(n=Max("number"))["n"] or 0) + 1
        incident = Incident.objects.create(
            run=run,
            number=number,
            severity=severity,
            component=component,
            title=title,
            description=description,
            opened_by=user,
        )
        IncidentEvent.objects.create(
            incident=incident,
            kind=EventKind.OPENED,
            text=description[:500],
            data={"severity": severity, "component": component},
            actor=user,
        )
        return incident


def update_incident(
    user: Any,
    incident: Incident,
    action: str,
    text: str,
    status: str | None = None,
    severity: str | None = None,
) -> Incident:
    with transaction.atomic():
        incident = Incident.objects.select_for_update().get(pk=incident.pk)
        data: dict[str, Any] = {}
        if action == "note":
            if not text:
                raise ValidationError({"text": ["Escribe la nota."]})
            kind = EventKind.NOTE
        elif action == "status":
            if status not in (IncidentStatus.OPEN, IncidentStatus.IN_PROGRESS):
                raise ValidationError({"status": ["Para resolver usa la acción «resolve»."]})
            if incident.status == IncidentStatus.RESOLVED:
                raise ValidationError({"status": ["Reabre la incidencia primero."]})
            data = {"from": incident.status, "to": status}
            incident.status = status
            kind = EventKind.STATUS
        elif action == "severity":
            if severity is None or severity == incident.severity:
                raise ValidationError({"severity": ["Indica una severidad distinta."]})
            data = {"from": incident.severity, "to": severity}
            incident.severity = severity
            kind = EventKind.SEVERITY
        elif action == "resolve":
            if incident.status == IncidentStatus.RESOLVED:
                raise ValidationError({"non_field_errors": ["La incidencia ya está resuelta."]})
            if not text:
                raise ValidationError({"text": ["Describe la resolución."]})
            incident.status = IncidentStatus.RESOLVED
            incident.resolution = text
            incident.resolved_at = timezone.now()
            kind = EventKind.RESOLVED
        elif action == "reopen":
            if incident.status != IncidentStatus.RESOLVED:
                raise ValidationError({"non_field_errors": ["La incidencia no está resuelta."]})
            if not text:
                raise ValidationError({"text": ["Explica por qué se reabre."]})
            incident.status = IncidentStatus.OPEN
            incident.resolution = ""
            incident.resolved_at = None
            kind = EventKind.REOPENED
        else:
            raise ValidationError({"action": ["Acción no válida."]})
        if action != "note":
            incident.save(update_fields=["status", "severity", "resolution", "resolved_at"])
        IncidentEvent.objects.create(incident=incident, kind=kind, text=text, data=data, actor=user)
        return incident


def next_known_number() -> int:
    return (KnownIssue.objects.aggregate(n=Max("number"))["n"] or 0) + 1


def accept(
    user: Any, access: Any, run: PilotRun, decision: str, reason: str, conditions: str
) -> AcceptanceRecord:
    if not access.can_approve(run.company_id):
        raise PermissionDenied()
    with transaction.atomic():
        run = PilotRun.objects.select_for_update().get(pk=run.pk)
        _ensure_open(run)
        data = summary(run)
        if decision == Decision.GO:
            blockers = go_blockers(data)
            if blockers:
                raise ValidationError({"decision": [f"No se puede dar go: {'; '.join(blockers)}."]})
            if not conditions:
                raise ValidationError({"conditions": ["Un go lleva el plan de soporte."]})
        record = AcceptanceRecord.objects.create(
            run=run,
            decision=decision,
            reason=reason,
            conditions=conditions,
            summary=data,
            version=run.version,
            manifest=ReleaseManifest.objects.order_by("-created_at").first(),
            approved_by=user,
        )
        if decision == Decision.GO:
            run.status = RunStatus.ACCEPTED
            run.save(update_fields=["status"])
        return record
