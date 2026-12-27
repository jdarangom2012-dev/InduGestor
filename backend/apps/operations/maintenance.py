"""Mantenimiento seguro (Sprint 16, decisión 9).

Solo hay acciones de esta lista blanca; ninguna borra datos productivos ni ejecuta comandos de
base de datos. Cada una tiene **vista previa** (conteos, sin datos) y **ejecución**, que exige
motivo y escribir el código de la acción como confirmación; el resultado queda en un registro
inmutable (``MaintenanceAction``) y en la auditoría.

Las purgas son las mismas retenciones que corren los comandos programados: adelantarlas no
borra nada que no estuviera ya vencido. Recalcular OEE guarda snapshots nuevos (los anteriores
quedan reemplazados, no borrados) y exige además el permiso de recálculo de OEE en la planta.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any
from uuid import UUID

from django.conf import settings
from django.contrib.sessions.models import Session
from django.db import transaction
from django.db.models import Q
from django.http import HttpRequest
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.audit.models import AuditEvent
from apps.audit.services import record
from apps.dashboards.access import AuditedDenied, ReportingAccess

from .models import MaintenanceAction, MaintenanceStatus

Action = AuditEvent.Action
MAX_OEE_DAYS = 31


@dataclass(frozen=True)
class Maintenance:
    code: str
    label: str
    description: str
    params: tuple[str, ...]
    scoped: bool  # True: requiere empresa/planta; False: retención de todo el sistema
    preview: Callable[[dict[str, Any]], dict[str, Any]]
    execute: Callable[[HttpRequest, ReportingAccess, dict[str, Any], str], dict[str, Any]]


# --- Purgas por retención ------------------------------------------------------------------------


def _report_files_preview(_: dict[str, Any]) -> dict[str, Any]:
    from apps.reports.models import JobStatus, ReportJob

    due = ReportJob.objects.filter(status=JobStatus.SUCCEEDED, expires_at__lte=timezone.now())
    return {"report_files": due.count()}


def _report_files_run(*_: Any) -> dict[str, Any]:
    from apps.reports.services import expire_due

    return {"report_files": expire_due()}


def _integration_preview(_: dict[str, Any]) -> dict[str, Any]:
    from apps.integrations.models import (
        FINAL_STATUSES,
        RETENTION_DAYS,
        IntegrationMessage,
        MessageStatus,
    )

    before = timezone.now() - timedelta(days=RETENTION_DAYS)
    old = IntegrationMessage.objects.filter(received_at__lt=before).filter(
        Q(status__in=FINAL_STATUSES) | Q(status=MessageStatus.REJECTED)
    )
    return {"messages": old.count(), "retention_days": RETENTION_DAYS}


def _integration_run(*_: Any) -> dict[str, Any]:
    from apps.integrations.services import purge

    return purge()


def _edge_preview(_: dict[str, Any]) -> dict[str, Any]:
    from apps.edge.models import ConflictStatus, EdgeConflict, EdgeEvent
    from apps.edge.services import RETENTION_DAYS

    before = timezone.now() - timedelta(days=RETENTION_DAYS)
    keep = EdgeConflict.objects.filter(
        status=ConflictStatus.OPEN, existing_event__isnull=False
    ).values("existing_event_id")
    return {
        "events": EdgeEvent.objects.filter(received_at__lt=before).exclude(pk__in=keep).count(),
        "conflicts": EdgeConflict.objects.filter(
            status__in=[ConflictStatus.ACCEPTED, ConflictStatus.DISCARDED],
            resolved_at__lt=before,
        ).count(),
        "retention_days": RETENTION_DAYS,
    }


def _edge_run(*_: Any) -> dict[str, Any]:
    from apps.edge.services import purge

    return purge()


def _imports_preview(_: dict[str, Any]) -> dict[str, Any]:
    from apps.imports.models import StoredFile

    due = StoredFile.objects.filter(retain_until__lte=timezone.now(), purged_at__isnull=True)
    return {"stored_files": due.count()}


def _imports_run(*_: Any) -> dict[str, Any]:
    from apps.imports.services import purge_expired_files

    return {"stored_files": purge_expired_files()}


def _sessions_preview(_: dict[str, Any]) -> dict[str, Any]:
    from apps.security.models import UserSession

    now = timezone.now()
    idle = now - timedelta(seconds=settings.SESSION_COOKIE_AGE)
    return {
        "expired_sessions": Session.objects.filter(expire_date__lt=now).count(),
        "idle_user_sessions": UserSession.objects.filter(
            revoked_at__isnull=True, last_seen_at__lt=idle
        ).count(),
    }


def _sessions_run(*_: Any) -> dict[str, Any]:
    from apps.security.models import UserSession

    now = timezone.now()
    idle = now - timedelta(seconds=settings.SESSION_COOKIE_AGE)
    expired, _ = Session.objects.filter(expire_date__lt=now).delete()
    closed = UserSession.objects.filter(revoked_at__isnull=True, last_seen_at__lt=idle).update(
        revoked_at=now, revoke_reason="Sesión vencida (mantenimiento)."
    )
    return {"expired_sessions": expired, "idle_user_sessions": closed}


# --- Recalcular OEE ---------------------------------------------------------------------------------


def _oee_target(params: dict[str, Any]) -> tuple[Any, date, date]:
    from apps.organization.models import Plant

    try:
        plant_id = UUID(str(params.get("plant", "")))
    except ValueError:
        raise ValidationError({"plant": ["Elige una planta."]}) from None
    plant = Plant.objects.filter(pk=plant_id, is_active=True).first()
    if plant is None:
        raise ValidationError({"plant": ["No existe o no está en tu alcance."]})
    try:
        first = date.fromisoformat(str(params.get("date_from", "")))
        last = date.fromisoformat(str(params.get("date_to", "")))
    except ValueError:
        raise ValidationError({"date_from": ["Usa fechas AAAA-MM-DD."]}) from None
    if last < first or (last - first).days + 1 > MAX_OEE_DAYS:
        raise ValidationError({"date_to": [f"Usa un rango de 1 a {MAX_OEE_DAYS} días."]})
    return plant, first, last


def _oee_preview(params: dict[str, Any]) -> dict[str, Any]:
    from apps.oee.services import scope_lines

    plant, first, last = _oee_target(params)
    return {
        "plant": plant.code,
        "days": (last - first).days + 1,
        "lines": len(scope_lines(plant, None)),
        "note": "Se guardan snapshots nuevos por día; los anteriores quedan reemplazados.",
    }


def _oee_run(
    request: HttpRequest, access: ReportingAccess, params: dict[str, Any], reason: str
) -> dict[str, Any]:
    from datetime import datetime, time
    from zoneinfo import ZoneInfo

    from apps.downtime.access import DowntimeAccess
    from apps.oee.models import Granularity
    from apps.oee.services import recalculate

    plant, first, last = _oee_target(params)
    zone = ZoneInfo(plant.timezone)
    saved = recalculate(
        request,
        DowntimeAccess.for_user(request.user),
        plant=plant,
        line=None,
        start=datetime.combine(first, time.min, tzinfo=zone),
        end=datetime.combine(last + timedelta(days=1), time.min, tzinfo=zone),
        granularity=Granularity.DAY,
        reason=reason,
    )
    return {"plant": plant.code, "snapshots": len(saved)}


ACTIONS: dict[str, Maintenance] = {
    m.code: m
    for m in (
        Maintenance(
            "purge_report_files",
            "Purgar reportes vencidos",
            "Elimina el contenido cifrado de los reportes con más de 7 días y los marca vencidos.",
            (),
            False,
            _report_files_preview,
            _report_files_run,
        ),
        Maintenance(
            "purge_integration_messages",
            "Purgar mensajes de integración",
            "Borra mensajes terminados con más de 90 días y sus contenidos (decisión 8 del S15).",
            (),
            False,
            _integration_preview,
            _integration_run,
        ),
        Maintenance(
            "purge_edge_events",
            "Purgar eventos edge",
            "Borra eventos y conflictos resueltos con más de 90 días (decisión 10 del S14).",
            (),
            False,
            _edge_preview,
            _edge_run,
        ),
        Maintenance(
            "purge_import_files",
            "Purgar originales de importación",
            "Elimina el contenido cifrado de los archivos cuya retención venció (S06).",
            (),
            False,
            _imports_preview,
            _imports_run,
        ),
        Maintenance(
            "recalculate_oee",
            "Recalcular OEE de un rango",
            "Guarda snapshots diarios de OEE de una planta (hasta 31 días).",
            ("plant", "date_from", "date_to"),
            True,
            _oee_preview,
            _oee_run,
        ),
        Maintenance(
            "close_expired_sessions",
            "Cerrar sesiones vencidas",
            "Borra sesiones expiradas y cierra las inactivas más allá de la duración de sesión.",
            (),
            False,
            _sessions_preview,
            _sessions_run,
        ),
    )
}


def catalog() -> list[dict[str, Any]]:
    return [
        {
            "code": m.code,
            "label": m.label,
            "description": m.description,
            "params": list(m.params),
            "system_wide": not m.scoped,
        }
        for m in ACTIONS.values()
    ]


def get_action(code: str) -> Maintenance:
    found = ACTIONS.get(code)
    if found is None:
        from django.http import Http404

        raise Http404
    return found


def _clean(action: Maintenance, params: dict[str, Any]) -> dict[str, Any]:
    unknown = sorted(set(params) - set(action.params))
    if unknown:
        raise ValidationError({name[:80]: ["Parámetro no reconocido."] for name in unknown})
    return {k: str(v)[:60] for k, v in params.items()}


def _company_for(action: Maintenance, access: ReportingAccess, params: dict[str, Any]) -> Any:
    """Empresa autorizada para la acción. Las de sistema exigen gestión en alguna empresa."""
    companies = access.manage_companies()
    if action.scoped:
        from apps.organization.models import Plant

        plant = (
            Plant.objects.filter(pk=params.get("plant") or None).first()
            if params.get("plant")
            else None
        )
        if plant is None or plant.company_id not in companies:
            raise ValidationError({"plant": ["No existe o no está en tu alcance."]})
        return plant.company_id
    if not companies:
        raise AuditedDenied("maintenance_action", action.code)
    return None


def preview(access: ReportingAccess, code: str, params: dict[str, Any]) -> dict[str, Any]:
    action = get_action(code)
    params = _clean(action, params)
    _company_for(action, access, params)
    return {
        "action": action.code,
        "label": action.label,
        "params": params,
        "preview": action.preview(params),
        "confirm_with": action.code,
        "system_wide": not action.scoped,
    }


def execute(
    request: HttpRequest,
    access: ReportingAccess,
    code: str,
    params: dict[str, Any],
    reason: str,
    confirm: str,
) -> MaintenanceAction:
    action = get_action(code)
    params = _clean(action, params)
    company_id = _company_for(action, access, params)
    reason = " ".join((reason or "").split())
    if len(reason) < 5:
        raise ValidationError({"reason": ["Indica el motivo (mínimo 5 caracteres)."]})
    if confirm != action.code:
        raise ValidationError({"confirm": [f"Escribe {action.code} para confirmar."]})
    before = action.preview(params)
    status = MaintenanceStatus.SUCCEEDED
    try:
        with transaction.atomic():
            result = action.execute(request, access, params, reason)
    except ValidationError, AuditedDenied:
        raise
    except Exception as exc:
        status = MaintenanceStatus.FAILED
        result = {"error": type(exc).__name__}
        if hasattr(exc, "status_code") and getattr(exc, "status_code", 500) in (403, 404):
            raise
    item = MaintenanceAction.objects.create(
        code=action.code,
        company_id=company_id,
        actor=request.user,
        reason=reason[:500],
        params=params,
        preview=before,
        result=result,
        status=status,
        correlation_id=getattr(request, "correlation_id", "")[:64],
    )
    record(
        request,
        Action.MAINTENANCE_EXECUTED
        if status == MaintenanceStatus.SUCCEEDED
        else Action.MAINTENANCE_FAILED,
        actor=request.user,
        entity_type=item.entity_type,
        entity_id=str(item.pk),
        company_id=company_id,
        outcome=AuditEvent.Outcome.SUCCESS
        if status == MaintenanceStatus.SUCCEEDED
        else AuditEvent.Outcome.FAILURE,
        action_code=action.code,
        params=params,
        preview=before,
        result=result,
        reason=reason,
    )
    return item
