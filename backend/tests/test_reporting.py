# ruff: noqa: F811  (el fixture «clock» se importa y se recibe como parámetro)
"""Tableros, reportes, BI y operación (Sprint 16): KPIs con un caso conocido, alcance por
empresa, planta y zona horaria, reportes asíncronos con descarga autorizada y vencimiento,
fuentes desconectadas, notificaciones, salud, mantenimiento seguro e integridad en PostgreSQL."""

import csv
import io
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.core import mail
from django.db import transaction
from django.db.utils import IntegrityError, InternalError
from openpyxl import load_workbook

from apps.audit.models import AuditEvent
from apps.edge.models import EdgeSyncCursor
from apps.integrations.models import IntegrationKey
from apps.oee import engine
from apps.operations import notify
from apps.operations.models import (
    MaintenanceAction,
    Notification,
    NotificationKind,
    NotificationSubscription,
)
from apps.reports import services as report_services
from apps.reports.models import JobStatus, ReportDefinition, ReportJob

from .assets_support import node as make_node
from .conftest import client_for
from .execution_support import Clock, clock  # noqa: F401
from .reporting_support import API, DAY, known_day, kpis_of, reporting_env


@pytest.fixture
def env(org: dict[str, Any], clock: Clock) -> dict[str, Any]:
    return reporting_env(org)


def board(env: dict[str, Any], client: str, kind: str, **params: Any) -> Any:
    return env[client].get(f"{API}/dashboards/{kind}/", params)


def request_report(
    env: dict[str, Any], client: str, code: str, fmt: str = "csv", **params: Any
) -> Any:
    from .execution_support import key

    return env[client].post(
        f"{API}/reports/{code}/jobs/",
        {"format": fmt, "params": params},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key(),
    )


def download(env: dict[str, Any], client: str, job_id: str) -> Any:
    return env[client].get(f"{API}/report-jobs/{job_id}/download/")


def csv_rows(content: bytes) -> list[dict[str, str]]:
    text = content.decode("utf-8-sig")
    return list(csv.DictReader(io.StringIO(text), delimiter=";"))


# --- KPIs con el caso conocido ----------------------------------------------------------------------


def test_executive_kpis_match_known_day(env: dict[str, Any], clock: Clock) -> None:
    known_day(env, clock)
    response = board(env, "ger1", "executive", **DAY)
    assert response.status_code == 200, response.json()
    body = response.json()
    kpis = kpis_of(body)
    assert Decimal(kpis["production_good"]["value"]) == Decimal(450)
    assert kpis["production_good"]["unit"] == "kg"
    # Rechazo = 50 ÷ (450 + 50).
    assert Decimal(kpis["reject_rate"]["value"]) == Decimal("0.1")
    # El OEE del tablero es el mismo del motor oee-v1 para el mismo periodo.
    window = body["scope"]["windows"][0]
    from datetime import datetime

    result = engine.compute(
        env["plant_a1"],
        [env["line_a"]],
        datetime.fromisoformat(window["from"]),
        datetime.fromisoformat(window["to"]),
    )
    expected = result.oee.quantize(Decimal("0.000001"))
    assert Decimal(kpis["oee"]["value"]) == expected
    for item in kpis.values():
        assert item["formula"] and item["period"] == {"from": "2027-03-01", "to": "2027-03-01"}
        assert item["timezones"] == ["America/Bogota"]
    assert body["sources"]["as_of"] and body["sources"]["refresh_seconds"] == 60
    # Una segunda consulta sale de la caché de 60 s; refresh=true la recalcula.
    assert board(env, "ger1", "executive", **DAY).json()["cached"] is True
    assert board(env, "ger1", "executive", refresh="true", **DAY).json()["cached"] is False


def test_day_boundary_uses_plant_timezone(env: dict[str, Any], clock: Clock) -> None:
    known_day(env, clock)
    # La declaración fue el 1 de marzo a las 17:00 UTC (12:00 en Bogotá): el 2 de marzo no la ve.
    next_day = {"period": "custom", "date_from": "2027-03-02", "date_to": "2027-03-02"}
    kpis = kpis_of(board(env, "ger", "executive", **next_day).json())
    assert kpis["production_good"]["value"] in (None, "0.000", "0")


def test_scope_filters_company_and_plant(env: dict[str, Any], clock: Clock) -> None:
    known_day(env, clock)
    # Gerente de la planta 2 no ve la producción de la planta 1.
    other = kpis_of(board(env, "ger2", "executive", **DAY).json())
    assert other["production_good"]["value"] in (None, "0.000", "0")
    # Filtros fuera del alcance responden 404; los de otra empresa también.
    assert board(env, "ger2", "executive", plant=str(env["plant_a1"].pk), **DAY).status_code == 404
    assert board(env, "gerb", "executive", company=str(env["a"].pk), **DAY).status_code == 404
    assert board(env, "ger", "executive", bogus="1").status_code == 400
    # El tablero de planta exige elegir una planta cuando el alcance tiene varias.
    assert board(env, "ger", "plant", **DAY).status_code == 400
    single = board(env, "ger", "plant", plant=str(env["plant_a1"].pk), **DAY)
    assert single.status_code == 200, single.json()
    # El operario no tiene tableros; operación solo para administradores.
    assert board(env, "op_only", "executive").status_code == 403
    assert board(env, "ger", "operations").status_code == 403
    assert board(env, "corp", "operations").status_code == 200


def test_preferences_store_only_filters_and_layout(env: dict[str, Any]) -> None:
    path = f"{API}/dashboards/executive/preferences/"
    saved = env["ger"].put(
        path, {"filters": {"period": "7d"}, "layout": ["kpis", "oee"]}, format="json"
    )
    assert saved.status_code == 200, saved.json()
    assert env["ger"].get(path).json()["filters"] == {"period": "7d"}
    bad = env["ger"].put(path, {"filters": {"sql": "select 1"}}, format="json")
    assert bad.status_code == 400


# --- Fuentes ------------------------------------------------------------------------------------


def test_disconnected_edge_node_marks_sources_partial(env: dict[str, Any], clock: Clock) -> None:
    from apps.edge.models import EdgeNodeToken
    from apps.edge.services import hash_token

    node = make_node(env["plant_a1"], "EDGE-1")
    EdgeNodeToken.objects.create(
        node=node, plant=env["plant_a1"], token_hash=hash_token("igt_x"), prefix="igt_x"
    )
    EdgeSyncCursor.objects.create(
        node=node, plant=env["plant_a1"], last_batch_at=clock() - timedelta(minutes=2)
    )
    params = {"plant": str(env["plant_a1"].pk)}
    sources = board(env, "ger", "plant", **params).json()["sources"]
    assert sources["status"] == "ok" and sources["edge_nodes"][0]["status"] == "online"
    clock.advance(minutes=10)
    sources = board(env, "ger", "plant", refresh="true", **params).json()["sources"]
    assert sources["status"] == "partial"
    assert sources["edge_nodes"][0]["status"] == "disconnected"
    assert sources["warnings"]


# --- Reportes -------------------------------------------------------------------------------------


def test_report_lifecycle_csv_download_and_expiry(env: dict[str, Any], clock: Clock) -> None:
    known_day(env, clock)
    catalog = env["ger"].get(f"{API}/reports/").json()["reports"]
    assert {r["code"] for r in catalog} == {
        "production_by_order",
        "consumption_variance",
        "material_needs",
        "inventory_by_location",
        "downtime",
        "oee",
        "nonconformances",
        "plan_compliance",
    }
    created = request_report(env, "ger1", "production_by_order", **DAY)
    assert created.status_code == 202, created.json()
    job_id = created.json()["id"]
    assert created.json()["status"] == "queued"
    assert download(env, "ger1", job_id).status_code == 409  # aún no está listo
    result = report_services.run_due()
    assert result["succeeded"] == 1
    job = env["ger1"].get(f"{API}/report-jobs/{job_id}/").json()
    assert job["status"] == "succeeded" and job["row_count"] == 1
    response = download(env, "ger1", job_id)
    assert response.status_code == 200
    assert response["Content-Disposition"].startswith('attachment; filename="production_by_order-')
    rows = csv_rows(response.content)
    assert len(rows) == 1
    assert AuditEvent.objects.filter(action=AuditEvent.Action.REPORT_DOWNLOADED).count() == 1
    # Solo el solicitante lo ve o lo descarga.
    assert download(env, "ger", job_id).status_code == 404
    assert env["ger"].get(f"{API}/report-jobs/{job_id}/").status_code == 404
    # Aviso en la campana.
    assert Notification.objects.filter(kind=NotificationKind.REPORT_READY).count() == 1
    # A los 7 días vence: 410 y el contenido se purga.
    clock.advance(days=8)
    report_services.run_due()
    env["ger1"] = client_for(env["users"]["ger1"])  # la sesión anterior venció
    assert ReportJob.objects.get(pk=job_id).status == JobStatus.EXPIRED
    assert download(env, "ger1", job_id).status_code == 410


def test_report_rechecks_export_permission(env: dict[str, Any], clock: Clock) -> None:
    from django.contrib.auth.models import Group, Permission

    known_day(env, clock)
    job_id = request_report(env, "ger1", "downtime", **DAY).json()["id"]
    report_services.run_due()
    # El Gerente pierde «reports.export» después de pedir el reporte.
    export = Permission.objects.get(content_type__app_label="reports", codename="export")
    Group.objects.get(name="Gerente").permissions.remove(export)
    assert download(env, "ger1", job_id).status_code == 403
    denied = AuditEvent.objects.filter(action=AuditEvent.Action.REPORTING_DENIED)
    assert denied.exists()


def test_report_scope_and_limits(env: dict[str, Any], clock: Clock) -> None:
    known_day(env, clock)
    # Otra empresa o una planta ajena: 404; producto ajeno: 400 neutral.
    assert (
        request_report(
            env, "ger2", "production_by_order", plant=str(env["plant_a1"].pk)
        ).status_code
        == 404
    )
    assert (
        request_report(
            env, "ger", "production_by_order", product=str(env["plant_b"].pk)
        ).status_code
        == 400
    )
    assert request_report(env, "ger", "production_by_order", sql="1").status_code == 400
    too_long = {"period": "custom", "date_from": "2025-01-01", "date_to": "2027-03-01"}
    assert request_report(env, "ger", "production_by_order", **too_long).status_code == 400
    assert request_report(env, "op_only", "production_by_order").status_code == 403
    # Máximo 3 en curso por usuario.
    for _ in range(3):
        assert request_report(env, "ger", "oee", **DAY).status_code == 202
    blocked = request_report(env, "ger", "oee", **DAY)
    assert blocked.status_code == 409 and blocked.json()["code"] == "too_many_jobs"
    queued = ReportJob.objects.filter(status=JobStatus.QUEUED).first()
    assert queued is not None
    cancel = env["ger"].post(
        f"{API}/report-jobs/{queued.pk}/cancel/", {}, format="json", HTTP_IDEMPOTENCY_KEY="c-1"
    )
    assert cancel.status_code == 200 and cancel.json()["status"] == "cancelled"


def test_report_too_many_rows_fails_cleanly(
    env: dict[str, Any], clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    from apps.reports import render

    known_day(env, clock)
    monkeypatch.setattr(render, "MAX_ROWS", 0)  # cualquier fila supera el límite
    job_id = request_report(env, "ger", "production_by_order", **DAY).json()["id"]
    assert report_services.run_due()["failed"] == 1
    job = env["ger"].get(f"{API}/report-jobs/{job_id}/").json()
    assert job["status"] == "failed" and job["error"]["code"] == "too_many_rows"
    assert Notification.objects.filter(kind=NotificationKind.REPORT_FAILED).count() == 1


def test_xlsx_report_has_info_sheet_and_no_formulas(env: dict[str, Any], clock: Clock) -> None:
    known_day(env, clock)
    job_id = request_report(env, "ger", "downtime", fmt="xlsx", **DAY).json()["id"]
    report_services.run_due()
    response = download(env, "ger", job_id)
    assert response.status_code == 200
    book = load_workbook(io.BytesIO(response.content), read_only=True)
    assert book.sheetnames == ["Datos", "Información"]
    for row in book["Datos"].iter_rows(values_only=True):
        for value in row:
            assert not (isinstance(value, str) and value.startswith("="))


def test_csv_neutralizes_formula_prefixes() -> None:
    from apps.reports.render import csv_value

    assert csv_value("=HYPERLINK(1)").startswith("'")
    assert csv_value("+1") == "'+1"
    assert csv_value(Decimal("1.5")) == "1,5"


# --- BI -----------------------------------------------------------------------------------------


def test_bi_key_reads_company_rows_with_cursor(env: dict[str, Any], clock: Clock) -> None:
    from apps.integrations.management.commands.seed_integrations_roles import (
        ADMIN,
        seed_integrations_roles,
    )

    from .conftest import make_user

    known_day(env, clock)
    seed_integrations_roles()
    admin = client_for(make_user("r.int", ADMIN, access=((env["a"], None),)))
    created = admin.post(
        f"{API}/integrations/",
        {
            "company": str(env["a"].pk),
            "code": "BI-DEMO",
            "name": "BI ficticio",
            "type": "bi",
            "direction": "inbound",
            "system": "BIDEMO",
        },
        format="json",
    )
    assert created.status_code == 201, created.json()
    item = created.json()
    assert item["direction"] == "outbound"
    with_url = admin.post(
        f"{API}/integrations/",
        {
            "company": str(env["a"].pk),
            "code": "BI-URL",
            "name": "BI con URL",
            "type": "bi",
            "direction": "outbound",
            "system": "BIURL",
            "endpoint_url": "https://bi.example.test/hook",
        },
        format="json",
    )
    assert with_url.status_code == 400
    assert (
        admin.post(f"{API}/integrations/{item['id']}/enable/", {}, format="json").status_code == 200
    )
    key = admin.post(f"{API}/integrations/{item['id']}/key/", {}, format="json").json()["key"]
    from rest_framework.test import APIClient

    bi = APIClient()
    catalog = bi.get(f"{API}/bi/v1/", HTTP_AUTHORIZATION=f"Bearer {key}")
    assert catalog.status_code == 200 and len(catalog.json()["datasets"]) == 8
    page = bi.get(f"{API}/bi/v1/downtime/", {**DAY, "limit": 1}, HTTP_AUTHORIZATION=f"Bearer {key}")
    assert page.status_code == 200, page.json()
    body = page.json()
    assert len(body["items"]) == 1 and body["next_cursor"]
    second = bi.get(
        f"{API}/bi/v1/downtime/",
        {**DAY, "limit": 1, "cursor": body["next_cursor"]},
        HTTP_AUTHORIZATION=f"Bearer {key}",
    )
    assert second.status_code == 200
    assert second.json()["items"] != body["items"]
    # Una planta de otra empresa no existe para esta llave; sin llave o con una mala, 401.
    other = bi.get(
        f"{API}/bi/v1/downtime/",
        {"plant": str(env["plant_b"].pk)},
        HTTP_AUTHORIZATION=f"Bearer {key}",
    )
    assert other.status_code == 404
    assert bi.get(f"{API}/bi/v1/downtime/").status_code == 401
    assert bi.get(f"{API}/bi/v1/", HTTP_AUTHORIZATION="Bearer igk_x").status_code == 401
    assert AuditEvent.objects.filter(action=AuditEvent.Action.BI_READ).count() == 2
    # La llave de BI no sirve para enviar mensajes.
    assert IntegrationKey.objects.filter(integration_id=item["id"]).exists()
    inbound = bi.post(
        f"{API}/inbound/v1/orders/", {}, format="json", HTTP_AUTHORIZATION=f"Bearer {key}"
    )
    assert inbound.status_code in (401, 403)


# --- Notificaciones -----------------------------------------------------------------------------


def test_notifications_and_email_subscription(env: dict[str, Any], clock: Clock) -> None:
    user = env["users"]["ger"]
    path = f"{API}/notifications/subscriptions/"
    saved = env["ger"].put(
        path,
        {"items": [{"kind": "report_ready", "in_app": True, "email": True}]},
        format="json",
    )
    assert saved.status_code == 200, saved.json()
    assert NotificationSubscription.objects.get(user=user, kind="report_ready").email
    item = notify.notify(user, "report_ready", title="Reporte listo", dedupe="x:1")
    assert item is not None
    assert notify.notify(user, "report_ready", title="Repetido", dedupe="x:1") is None
    user.email = "gerente@example.test"
    user.save(update_fields=["email"])
    assert notify.send_emails() == {"sent": 1, "failed": 0}
    assert len(mail.outbox) == 1 and "Reporte listo" in mail.outbox[0].subject
    listing = env["ger"].get(f"{API}/notifications/").json()
    assert listing["unread"] == 1
    read = env["ger"].post(f"{API}/notifications/{item.pk}/read/", {}, format="json")
    assert read.status_code == 200 and read.json()["read_at"]
    # Ajenas: 404.
    assert (
        env["ger2"].post(f"{API}/notifications/{item.pk}/read/", {}, format="json").status_code
        == 404
    )


def test_critical_nonconformance_and_dead_letter_scan(env: dict[str, Any], clock: Clock) -> None:
    from apps.operations.heartbeat import beat

    with beat("run_operations"):
        pass
    created = notify.scan()
    assert created == {"dead_letter": 0, "edge": 0, "nonconformance": 0}


# --- Salud y mantenimiento ------------------------------------------------------------------------


def test_health_summary_requires_operations_view(env: dict[str, Any]) -> None:
    corp = env["corp"].get(f"{API}/operations/health/")
    assert corp.status_code == 200, corp.json()
    body = corp.json()
    assert {"database", "migrations", "storage", "queues", "jobs", "edge", "version"} <= set(body)
    text = str(body)
    assert "password" not in text.lower() and "D:\\" not in text
    assert env["padm"].get(f"{API}/operations/health/").status_code == 200
    assert env["ger"].get(f"{API}/operations/health/").status_code == 403
    assert env["sup"].get(f"{API}/operations/health/").status_code == 403


def test_safe_maintenance_preview_execute_and_audit(env: dict[str, Any]) -> None:
    path = f"{API}/operations/maintenance/"
    listing = env["corp"].get(path).json()
    assert listing["can_manage"] is True
    assert {a["code"] for a in listing["actions"]} == {
        "purge_report_files",
        "purge_integration_messages",
        "purge_edge_events",
        "purge_import_files",
        "recalculate_oee",
        "close_expired_sessions",
    }
    preview = env["corp"].post(f"{path}purge_report_files/preview/", {}, format="json")
    assert preview.status_code == 200 and preview.json()["preview"] == {"report_files": 0}
    # Administrador de planta: ve la salud, no ejecuta mantenimiento.
    denied = env["padm"].post(f"{path}purge_report_files/preview/", {}, format="json")
    assert denied.status_code == 403
    wrong = env["corp"].post(
        f"{path}purge_report_files/execute/",
        {"reason": "Limpieza mensual", "confirm": "otra"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="m-1",
    )
    assert wrong.status_code == 400
    done = env["corp"].post(
        f"{path}purge_report_files/execute/",
        {"reason": "Limpieza mensual", "confirm": "purge_report_files"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="m-2",
    )
    assert done.status_code == 200, done.json()
    assert done.json()["status"] == "succeeded"
    assert AuditEvent.objects.filter(action=AuditEvent.Action.MAINTENANCE_EXECUTED).count() == 1
    assert env["corp"].post(f"{path}drop_tables/preview/", {}, format="json").status_code == 404
    # El registro es inmutable en PostgreSQL.
    item = MaintenanceAction.objects.get()
    with pytest.raises((IntegrityError, InternalError)), transaction.atomic():
        MaintenanceAction.objects.filter(pk=item.pk).update(reason="otro")
    with pytest.raises((IntegrityError, InternalError)), transaction.atomic():
        MaintenanceAction.objects.filter(pk=item.pk).delete()


def test_recalculate_oee_needs_plant_in_scope(env: dict[str, Any], clock: Clock) -> None:
    path = f"{API}/operations/maintenance/recalculate_oee/"
    body = {
        "params": {
            "plant": str(env["plant_b"].pk),
            "date_from": "2027-03-01",
            "date_to": "2027-03-01",
        }
    }
    assert env["corp"].post(f"{path}preview/", body, format="json").status_code == 400
    body["params"]["plant"] = str(env["plant_a1"].pk)
    preview = env["corp"].post(f"{path}preview/", body, format="json")
    assert preview.status_code == 200, preview.json()
    assert preview.json()["preview"]["days"] == 1


# --- Integridad -----------------------------------------------------------------------------------


def test_report_rows_are_immutable(env: dict[str, Any], clock: Clock) -> None:
    known_day(env, clock)
    job_id = request_report(env, "ger", "oee", **DAY).json()["id"]
    definition = ReportDefinition.objects.get(code="oee", is_active=True)
    with pytest.raises((IntegrityError, InternalError)), transaction.atomic():
        ReportDefinition.objects.filter(pk=definition.pk).update(name="Otro")
    with pytest.raises((IntegrityError, InternalError)), transaction.atomic():
        ReportJob.objects.filter(pk=job_id).delete()
    with pytest.raises((IntegrityError, InternalError)), transaction.atomic():
        ReportJob.objects.filter(pk=job_id).update(status=JobStatus.SUCCEEDED)
    with pytest.raises((IntegrityError, InternalError)), transaction.atomic():
        ReportJob.objects.filter(pk=job_id).update(params={})


def test_capabilities_exposed_in_me(env: dict[str, Any]) -> None:
    caps = env["ger"].get(f"{API}/auth/me/").json()["capabilities"]
    assert caps["view_dashboards"] and caps["run_reports"] and caps["export_reports"]
    assert not caps["view_operations"] and not caps["manage_operations"]
    corp = env["corp"].get(f"{API}/auth/me/").json()["capabilities"]
    assert corp["view_operations"] and corp["manage_operations"]
    padm = env["padm"].get(f"{API}/auth/me/").json()["capabilities"]
    assert padm["view_operations"] and not padm["manage_operations"]
