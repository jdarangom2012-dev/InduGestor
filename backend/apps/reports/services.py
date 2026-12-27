"""Trabajos de reporte (Sprint 16, decisión 5).

``request_job`` congela los filtros (las ventanas UTC por planta ya resueltas) y deja el trabajo
en cola; ``run_due`` (comando ``run_report_jobs``, cada minuto) lo genera, lo guarda cifrado y
avisa al solicitante. Al generar se vuelve a calcular el alcance con los permisos **vigentes**
del solicitante: si perdió una planta, sus filas no salen. Al descargar se revalida
``reports.export`` en todas las plantas del trabajo.

Límites: 3 trabajos en curso por usuario, 200.000 filas por archivo, rango de hasta 366 días y
vencimiento a los 7 días. Un error interno nunca se guarda con su traza: solo un código y un
mensaje para el usuario.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from django.db import transaction
from django.http import HttpRequest
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.audit.models import AuditEvent
from apps.audit.services import record
from apps.catalog.models import Product
from apps.common.errors import Conflict
from apps.dashboards import access as perms
from apps.dashboards.access import AuditedDenied, ReportingAccess
from apps.dashboards.scope import Period, Scope, Window, resolve
from apps.imports.storage import get_storage, sha256
from apps.organization.models import Plant, ProductionLine

from . import render
from .models import (
    INFLIGHT,
    MAX_INFLIGHT,
    RETENTION_DAYS,
    JobStatus,
    ReportDefinition,
    ReportFormat,
    ReportJob,
)
from .registry import REPORTS, Report

logger = logging.getLogger(__name__)
Action = AuditEvent.Action
STALE_RUNNING = timedelta(minutes=30)
CONTENT_TYPES = {
    ReportFormat.CSV: "text/csv; charset=utf-8",
    ReportFormat.XLSX: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
COMMON_FILTERS = ("company", "plant", "line", "period", "date_from", "date_to")


class ReportDenied(AuditedDenied):
    """Rechazo de un reporte; se audita también en la descarga (GET)."""

    def __init__(self, job: ReportJob | None = None, operation: str = "") -> None:
        super().__init__(
            "report_job",
            operation,
            entity_id=str(job.pk) if job else "",
            company_id=job.company_id if job else None,
            plant_id=job.plant_id if job else None,
        )


def sync_definitions() -> dict[str, ReportDefinition]:
    """Crea la versión vigente de cada reporte del catálogo y retira las anteriores."""
    found: dict[str, ReportDefinition] = {}
    with transaction.atomic():
        for report in REPORTS.values():
            current = ReportDefinition.objects.filter(
                code=report.code, version=report.version
            ).first()
            if current is None:
                ReportDefinition.objects.filter(code=report.code, is_active=True).update(
                    is_active=False
                )
                data = report.definition()
                current = ReportDefinition.objects.create(
                    code=report.code,
                    version=report.version,
                    name=report.name,
                    description=report.description,
                    params=data["params"],
                    columns=data["columns"],
                )
            found[report.code] = current
    return found


def get_report(code: str) -> Report:
    report = REPORTS.get(code)
    if report is None:
        from django.http import Http404

        raise Http404
    return report


def clean_params(report: Report, raw: dict[str, Any], companies: set[Any]) -> dict[str, Any]:
    """Parámetros tipados del reporte. Un producto ajeno o inexistente: 400 neutral."""
    allowed = {p.name for p in report.params}
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise ValidationError({name[:80]: ["Parámetro no reconocido."] for name in unknown})
    cleaned: dict[str, Any] = {}
    for param in report.params:
        value = raw.get(param.name)
        if value in (None, ""):
            continue
        if param.type == "bool":
            if not isinstance(value, bool):
                raise ValidationError({param.name: ["Usa true o false."]})
            cleaned[param.name] = value
        elif param.type == "choice":
            if value not in param.choices:
                raise ValidationError({param.name: ["Valor no válido."]})
            cleaned[param.name] = value
        else:
            if not isinstance(value, str) or len(value) > 60:
                raise ValidationError({param.name: ["Valor no válido."]})
            cleaned[param.name] = value
    if "product" in cleaned:
        try:
            product_id = UUID(cleaned["product"])
        except ValueError:
            raise ValidationError({"product": ["Identificador no válido."]}) from None
        if not Product.objects.filter(pk=product_id, company_id__in=companies).exists():
            raise ValidationError({"product": ["No existe o no está en tu alcance."]})
        cleaned["product"] = str(product_id)
    return cleaned


def _frozen(scope: Scope) -> list[dict[str, Any]]:
    return [
        {
            "plant": str(w.plant.pk),
            "lines": [str(ln.pk) for ln in w.lines] if w.lines else None,
            "start": w.start.isoformat(),
            "end": w.end.isoformat(),
        }
        for w in scope.windows
    ]


def thaw(job: ReportJob, visible: set[Any]) -> Scope | None:
    """Ventanas congeladas, solo de las plantas que el solicitante aún ve."""
    params = job.params
    windows = []
    for item in params["windows"]:
        plant_id = UUID(item["plant"])
        if plant_id not in visible:
            continue
        plant = Plant.objects.get(pk=plant_id)
        lines = (
            tuple(ProductionLine.objects.filter(pk__in=item["lines"], plant=plant))
            if item["lines"]
            else None
        )
        windows.append(
            Window(
                plant=plant,
                lines=lines,
                start=datetime.fromisoformat(item["start"]),
                end=datetime.fromisoformat(item["end"]),
            )
        )
    if not windows:
        return None
    return Scope(
        windows=tuple(windows),
        period=params["filters"].get("period", Period.CUSTOM),
        date_from=datetime.fromisoformat(params["date_from"]).date(),
        date_to=datetime.fromisoformat(params["date_to"]).date(),
        filters=params["filters"],
    )


def request_job(
    request: HttpRequest, access: ReportingAccess, code: str, data: dict[str, Any]
) -> ReportJob:
    report = get_report(code)
    visible = access.plants(perms.VIEW, perms.RUN)
    if not visible.exists():
        raise ReportDenied(operation="run")
    fmt = data.get("format", ReportFormat.CSV)
    if fmt not in ReportFormat.values:
        raise ValidationError({"format": ["Usa csv o xlsx."]})
    raw = dict(data.get("params") or {})
    if not isinstance(raw, dict):
        raise ValidationError({"params": ["Envía un objeto."]})
    filters = {k: raw[k] for k in COMMON_FILTERS if raw.get(k)}
    scope = resolve(visible, filters, default_period=Period.LAST_30)
    companies = {w.plant.company_id for w in scope.windows}
    if len(companies) > 1:
        raise ValidationError({"company": ["Elige una empresa: el reporte es de una sola."]})
    extras = clean_params(
        report, {k: v for k, v in raw.items() if k not in COMMON_FILTERS}, companies
    )
    definitions = sync_definitions()
    with transaction.atomic():
        inflight = (
            ReportJob.objects.select_for_update()
            .filter(requester=request.user, status__in=INFLIGHT)
            .count()
        )
        if inflight >= MAX_INFLIGHT:
            raise Conflict(
                f"Ya tienes {MAX_INFLIGHT} reportes en curso. Espera a que terminen.",
                code="too_many_jobs",
            )
        job = ReportJob.objects.create(
            company_id=companies.pop(),
            plant=scope.windows[0].plant if len(scope.windows) == 1 else None,
            requester=request.user,
            definition=definitions[report.code],
            format=fmt,
            params={
                "filters": {**scope.filters, **extras},
                "windows": _frozen(scope),
                "date_from": scope.date_from.isoformat(),
                "date_to": scope.date_to.isoformat(),
                "describe": scope.describe(),
            },
            correlation_id=getattr(request, "correlation_id", "")[:64],
        )
        record(
            request,
            Action.REPORT_REQUESTED,
            actor=request.user,
            entity_type=job.entity_type,
            entity_id=str(job.pk),
            company_id=job.company_id,
            plant_id=job.plant_id,
            report=report.code,
            version=report.version,
            format=fmt,
            filters={**scope.filters, **extras},
        )
    return job


def _filename(job: ReportJob) -> str:
    stamp = timezone.localtime(job.created_at).strftime("%Y%m%d-%H%M")
    return f"{job.definition.code}-{stamp}.{job.format}"


def _info(job: ReportJob, report: Report, scope: Scope, now: datetime) -> list[tuple[str, str]]:
    describe = scope.describe()
    rows = [
        ("Reporte", f"{report.name} (v{report.version})"),
        ("Descripción", report.description),
        ("Generado", now.isoformat()),
        ("Solicitado por", job.requester.get_username()),
        ("Periodo", f"{describe['date_from']} a {describe['date_to']} ({describe['label']})"),
        ("Zonas horarias", ", ".join(describe["timezones"])),
        ("Plantas", ", ".join(w["plant"]["code"] for w in describe["windows"])),
        ("Filtros", ", ".join(f"{k}={v}" for k, v in sorted(job.params["filters"].items()))),
    ]
    if report.snapshot:
        rows.append(("Nota", "Estado al corte de la generación; el periodo no aplica."))
    return rows


def _notify(job: ReportJob, kind: str, title: str, body: str) -> None:
    from apps.operations.notify import notify

    notify(
        job.requester,
        kind,
        title=title,
        body=body,
        link=f"/reportes?job={job.pk}",
        company_id=job.company_id,
        dedupe=f"{kind}:{job.pk}",
    )


def run_job(job: ReportJob, now: datetime | None = None) -> ReportJob:
    """Genera un trabajo ya marcado como ``running``."""
    now = now or timezone.now()
    report = get_report(job.definition.code)
    access = ReportingAccess.for_user(job.requester)
    visible = access.plant_ids(perms.VIEW, perms.RUN)
    scope = thaw(job, visible)
    try:
        if scope is None or not job.requester.is_active:
            raise ReportDenied(job)
        params = {k: v for k, v in job.params["filters"].items() if k not in COMMON_FILTERS}
        rows = report.rows(scope, params)
        if job.format == ReportFormat.XLSX:
            content, count = render.to_xlsx(report, rows, _info(job, report, scope, now))
        else:
            content, count = render.to_csv(report, rows)
    except render.TooManyRows:
        return _fail(
            job,
            "too_many_rows",
            "El reporte supera 200.000 filas: acota el periodo o los filtros.",
            now,
        )
    except ReportDenied:
        return _fail(job, "no_access", "Ya no tienes permiso sobre las plantas del reporte.", now)
    except Exception:
        logger.exception("Falló el reporte %s", job.pk)
        return _fail(
            job, "internal_error", "No se pudo generar el reporte. Inténtalo de nuevo.", now
        )
    stored = get_storage().save(job.company_id, content, RETENTION_DAYS)
    with transaction.atomic():
        locked = ReportJob.objects.select_for_update().get(pk=job.pk)
        locked.status = JobStatus.SUCCEEDED
        locked.row_count = count
        locked.output = stored
        locked.output_name = _filename(locked)
        locked.output_size = len(content)
        locked.output_sha256 = sha256(content)
        locked.finished_at = timezone.now()
        locked.expires_at = locked.finished_at + timedelta(days=RETENTION_DAYS)
        locked.save()
        record(
            None,
            Action.REPORT_GENERATED,
            entity_type=locked.entity_type,
            entity_id=str(locked.pk),
            company_id=locked.company_id,
            plant_id=locked.plant_id,
            report=report.code,
            rows=count,
            size=len(content),
        )
    _notify(
        locked,
        "report_ready",
        f"Reporte listo: {report.name}",
        f"{count} filas en {locked.format.upper()}. Disponible hasta "
        f"{timezone.localtime(locked.expires_at):%Y-%m-%d %H:%M}.",
    )
    return locked


def _fail(job: ReportJob, code: str, message: str, now: datetime) -> ReportJob:
    with transaction.atomic():
        locked = ReportJob.objects.select_for_update().get(pk=job.pk)
        locked.status = JobStatus.FAILED
        locked.error_code = code
        locked.error_message = message
        locked.finished_at = timezone.now()
        locked.save()
        record(
            None,
            Action.REPORT_FAILED,
            entity_type=locked.entity_type,
            entity_id=str(locked.pk),
            company_id=locked.company_id,
            plant_id=locked.plant_id,
            outcome=AuditEvent.Outcome.FAILURE,
            reason_code=code,
        )
    _notify(locked, "report_failed", f"Reporte fallido: {locked.definition.name}", message)
    return locked


def expire_due(now: datetime | None = None) -> int:
    now = now or timezone.now()
    storage = get_storage()
    count = 0
    due = ReportJob.objects.filter(status=JobStatus.SUCCEEDED, expires_at__lte=now)
    for job in due[:500]:
        with transaction.atomic():
            locked = ReportJob.objects.select_for_update(of=("self",)).get(pk=job.pk)
            if locked.status != JobStatus.SUCCEEDED:
                continue
            if locked.output is not None and locked.output.purged_at is None:
                storage.purge(locked.output)
            locked.status = JobStatus.EXPIRED
            locked.save(update_fields=["status"])
            count += 1
    if count:
        record(None, Action.REPORTS_EXPIRED, entity_type="report_job", count=count)
    return count


def run_due(now: datetime | None = None, limit: int = 10) -> dict[str, int]:
    """Vence lo viejo, falla lo trabado y genera lo que está en cola (comando del minuto)."""
    now = now or timezone.now()
    result = {"expired": expire_due(now), "stalled": 0, "succeeded": 0, "failed": 0}
    for job in ReportJob.objects.filter(
        status=JobStatus.RUNNING, started_at__lt=now - STALE_RUNNING
    )[:100]:
        _fail(job, "timeout", "El reporte tardó demasiado. Inténtalo con un periodo menor.", now)
        result["stalled"] += 1
    for _ in range(limit):
        with transaction.atomic():
            job = (
                ReportJob.objects.select_for_update(skip_locked=True, of=("self",))
                .filter(status=JobStatus.QUEUED)
                .order_by("created_at")
                .first()
            )
            if job is None:
                break
            job.status = JobStatus.RUNNING
            job.started_at = timezone.now()
            job.save(update_fields=["status", "started_at"])
        done = run_job(
            ReportJob.objects.select_related("definition", "requester").get(pk=job.pk), now
        )
        result["succeeded" if done.status == JobStatus.SUCCEEDED else "failed"] += 1
    return result


def cancel_job(request: HttpRequest, job: ReportJob) -> ReportJob:
    with transaction.atomic():
        locked = ReportJob.objects.select_for_update().get(pk=job.pk)
        if locked.status != JobStatus.QUEUED:
            raise Conflict("Solo se cancela un reporte en cola.", code="not_queued")
        locked.status = JobStatus.CANCELLED
        locked.finished_at = timezone.now()
        locked.save(update_fields=["status", "finished_at"])
        record(
            request,
            Action.REPORT_CANCELLED,
            actor=request.user,
            entity_type=locked.entity_type,
            entity_id=str(locked.pk),
            company_id=locked.company_id,
            plant_id=locked.plant_id,
        )
    return locked


class Gone(Conflict):
    status_code = 410
    default_code = "expired"


def download(
    request: HttpRequest, access: ReportingAccess, job: ReportJob
) -> tuple[bytes, str, str]:
    """Contenido del archivo, nombre y tipo. Revalida ``reports.export`` en todas sus plantas."""
    if job.status == JobStatus.EXPIRED or (job.expires_at and job.expires_at <= timezone.now()):
        raise Gone("El reporte venció: genéralo de nuevo.", code="expired")
    if job.status != JobStatus.SUCCEEDED or job.output is None:
        raise Conflict("El reporte aún no está listo.", code="not_ready")
    plants = {UUID(w["plant"]) for w in job.params["windows"]}
    if not plants <= access.plant_ids(perms.VIEW, perms.EXPORT):
        raise ReportDenied(job, "download")
    content = get_storage().load(job.output)
    with transaction.atomic():
        locked = ReportJob.objects.select_for_update().get(pk=job.pk)
        locked.downloads += 1
        locked.last_download_at = timezone.now()
        locked.save(update_fields=["downloads", "last_download_at"])
        record(
            request,
            Action.REPORT_DOWNLOADED,
            actor=request.user,
            entity_type=job.entity_type,
            entity_id=str(job.pk),
            company_id=job.company_id,
            plant_id=job.plant_id,
            report=job.definition.code,
            rows=job.row_count,
            sha256=job.output_sha256,
        )
    return content, job.output_name, CONTENT_TYPES[job.format]  # type: ignore[index]
