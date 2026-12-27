"""API v1 de reportes y BI (Sprint 16, decisiones 4, 5 y 10).

Para las personas (sesión):

- ``GET /reports/``: catálogo cerrado (sin SQL) con parámetros tipados y columnas.
- ``POST /reports/{code}/jobs/``: pide un reporte (``Idempotency-Key`` admitido); 202 y queda en
  cola para ``run_report_jobs``.
- ``GET /report-jobs/``, ``GET /report-jobs/{id}/``: los trabajos propios.
- ``GET /report-jobs/{id}/download/``: descarga autorizada (revalida ``reports.export``); 410 si
  venció.
- ``POST /report-jobs/{id}/cancel/``: cancela uno en cola.

Para herramientas de BI (llave de una integración tipo «BI», sin sesión ni firma):

- ``GET /bi/v1/``: conjuntos disponibles.
- ``GET /bi/v1/{dataset}/``: filas paginadas con cursor opaco, solo de la empresa de la llave.
"""

from __future__ import annotations

import base64
import hashlib
import json
from typing import Any

from django.http import Http404, HttpResponse
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.audit.models import AuditEvent
from apps.audit.services import record
from apps.dashboards.scope import Period, resolve
from apps.dashboards.views import ReportingViewSet
from apps.downtime.serializers import Strict
from apps.organization.models import Plant
from apps.security.serializers import user_ref

from . import services
from .models import JobStatus, ReportFormat, ReportJob
from .registry import REPORTS, Report

PAGE = frozenset({"page", "page_size"})
BI_LIMIT_MAX = 5000
BI_LIMIT_DEFAULT = 1000


class JobIn(Strict):
    format = serializers.ChoiceField(choices=ReportFormat.choices, default=ReportFormat.CSV)
    params = serializers.DictField(required=False, default=dict)


def job_data(job: ReportJob) -> dict[str, Any]:
    describe = job.params.get("describe", {})
    return {
        "id": str(job.id),
        "report": {
            "code": job.definition.code,
            "version": job.definition.version,
            "name": job.definition.name,
        },
        "format": job.format,
        "status": job.status,
        "status_label": JobStatus(job.status).label,
        "filters": job.params.get("filters", {}),
        "period": {
            "date_from": describe.get("date_from"),
            "date_to": describe.get("date_to"),
            "label": describe.get("label"),
            "timezones": describe.get("timezones", []),
        },
        "plants": [w["plant"]["code"] for w in describe.get("windows", [])],
        "row_count": job.row_count,
        "output_name": job.output_name or None,
        "output_size": job.output_size,
        "error": {"code": job.error_code, "message": job.error_message} if job.error_code else None,
        "requested_by": user_ref(job.requester),
        "created_at": job.created_at.isoformat(),
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
        "expires_at": job.expires_at.isoformat() if job.expires_at else None,
        "downloads": job.downloads,
        "correlation_id": job.correlation_id,
    }


class ReportViewSet(ReportingViewSet):
    entity = "report_job"
    gate = "run_reports"
    action_params = {"list": frozenset(), "create_job": frozenset()}

    def list(self, request: Request) -> Response:
        return Response({"reports": [r.definition() for r in REPORTS.values()]})

    def create_job(self, request: Request, pk: str | None = None) -> Response:
        code = pk or ""
        services.get_report(code)

        def perform() -> Response:
            data = self.parse(JobIn)
            job = services.request_job(request._request, self.access, code, data)
            return Response(job_data(job), status=status.HTTP_202_ACCEPTED)

        return self.mutate("report_job", code, perform)


class JobViewSet(ReportingViewSet):
    entity = "report_job"
    gate = "run_reports"
    list_params = PAGE | {"status"}
    action_params = {name: frozenset() for name in ("retrieve", "download", "cancel")}

    def allowed(self, caps: dict[str, bool]) -> bool:
        return caps["run_reports"] or caps["export_reports"]

    def jobs(self) -> Any:
        return ReportJob.objects.filter(requester=self.request.user).select_related(
            "definition", "requester"
        )

    def list(self, request: Request) -> Response:
        queryset = self.jobs()
        state = self.choice_param("status", JobStatus.values)
        if state:
            queryset = queryset.filter(status=state)
        return self.page(queryset.order_by("-created_at"), job_data)

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        return Response(job_data(self.find(self.jobs(), pk or "")))

    def download(self, request: Request, pk: str | None = None) -> HttpResponse:
        job = self.find(self.jobs(), pk or "")
        content, name, content_type = services.download(request._request, self.access, job)
        response = HttpResponse(content, content_type=content_type)
        response["Content-Disposition"] = f'attachment; filename="{name}"'
        response["Cache-Control"] = "no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response

    def cancel(self, request: Request, pk: str | None = None) -> Response:
        job = self.find(self.jobs(), pk or "")

        def perform() -> Response:
            return Response(job_data(services.cancel_job(request._request, job)))

        return self.mutate("report_job.cancel", str(job.pk), perform)


# --- BI ---------------------------------------------------------------------------------------------


def _encode_cursor(offset: int, fingerprint: str) -> str:
    raw = json.dumps({"o": offset, "f": fingerprint}).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode_cursor(value: str, fingerprint: str) -> int:
    try:
        padded = value + "=" * (-len(value) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded.encode()))
        offset = int(data["o"])
    except ValueError, KeyError, TypeError:
        raise ValidationError({"cursor": ["Cursor no válido."]}) from None
    if data.get("f") != fingerprint or offset < 0:
        raise ValidationError({"cursor": ["El cursor no corresponde a estos filtros."]})
    return offset


def bi_value(value: Any) -> Any:
    from datetime import date, datetime
    from decimal import Decimal

    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


class BiView(APIView):
    """Solo lectura para BI externo: llave de integración tipo «BI», sin sesión."""

    authentication_classes: list[Any] = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "bi"
    FILTERS = frozenset({"plant", "line", "period", "date_from", "date_to", "cursor", "limit"})

    def _integration(self, request: Request) -> Any:
        from apps.integrations import services as integrations

        try:
            return integrations.authenticate_bi(request._request)
        except integrations.AuthFailed as exc:
            raise _BiError(exc.code, exc.message, exc.status) from None

    def handle_exception(self, exc: Exception) -> Response:
        if isinstance(exc, _BiError):
            return Response({"code": exc.code, "detail": exc.message}, status=exc.status)
        return super().handle_exception(exc)

    def get(self, request: Request, pk: str | None = None) -> Response:
        integration = self._integration(request)
        if pk is None:
            return Response(
                {
                    "datasets": [
                        {
                            "code": r.code,
                            "version": r.version,
                            "name": r.name,
                            "columns": [k for k, _ in r.columns],
                        }
                        for r in REPORTS.values()
                    ]
                }
            )
        report: Report | None = REPORTS.get(pk)
        if report is None:
            raise Http404
        params = request.query_params
        unknown = sorted(set(params) - self.FILTERS)
        if unknown:
            raise ValidationError({name[:80]: ["Parámetro no reconocido."] for name in unknown})
        try:
            limit = int(params.get("limit", BI_LIMIT_DEFAULT))
        except ValueError:
            raise ValidationError({"limit": ["Usa un número."]}) from None
        if not 1 <= limit <= BI_LIMIT_MAX:
            raise ValidationError({"limit": [f"Usa de 1 a {BI_LIMIT_MAX}."]})
        plants = Plant.objects.filter(company_id=integration.company_id, is_active=True)
        filters = {
            k: params[k]
            for k in ("plant", "line", "period", "date_from", "date_to")
            if params.get(k)
        }
        if "period" not in filters:
            filters["period"] = Period.CUSTOM if "date_from" in filters else Period.LAST_30
        scope = resolve(plants, filters, default_period=Period.LAST_30)
        fingerprint = hashlib.sha256(
            json.dumps(
                {"r": report.code, "v": report.version, "s": scope.describe()["windows"]},
                sort_keys=True,
            ).encode()
        ).hexdigest()[:16]
        offset = _decode_cursor(params["cursor"], fingerprint) if params.get("cursor") else 0
        items: list[dict[str, Any]] = []
        more = False
        for index, row in enumerate(report.rows(scope, {})):
            if index < offset:
                continue
            if len(items) == limit:
                more = True
                break
            items.append({k: bi_value(row.get(k)) for k, _ in report.columns})
        record(
            request._request,
            AuditEvent.Action.BI_READ,
            entity_type="integration",
            entity_id=str(integration.pk),
            company_id=integration.company_id,
            dataset=report.code,
            rows=len(items),
            offset=offset,
        )
        return Response(
            {
                "dataset": report.code,
                "version": report.version,
                "as_of": timezone.now().isoformat(),
                "period": scope.describe(),
                "columns": [{"key": k, "label": label} for k, label in report.columns],
                "items": items,
                "next_cursor": _encode_cursor(offset + len(items), fingerprint) if more else None,
            }
        )


class _BiError(Exception):
    def __init__(self, code: str, message: str, status_code: int) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status_code
