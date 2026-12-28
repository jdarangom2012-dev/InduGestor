"""Sprint 17: liberación, diagnóstico, respaldos y piloto. Datos ficticios."""

from __future__ import annotations

import json
from datetime import timedelta
from io import StringIO
from typing import Any
from unittest import mock

import pytest
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.operations.models import JobHeartbeat
from apps.pilot.management.commands.seed_pilot_scenarios import seed_pilot_scenarios
from apps.pilot.models import (
    AcceptanceRecord,
    Incident,
    IncidentEvent,
    PilotResult,
    PilotRun,
    PilotScenario,
)
from apps.release import manifest
from apps.release.management.commands.seed_release_roles import seed_release_roles
from apps.release.models import BackupRecord, ReleaseManifest, RestoreTest

from .conftest import client_for, make_user
from .execution_support import key

API = "/api/v1"


@pytest.fixture
def env(org: dict[str, Any]) -> dict[str, Any]:
    seed_release_roles()
    seed_pilot_scenarios()
    a, b, p1, p2 = org["a"], org["b"], org["plant_a1"], org["plant_a2"]
    users = {
        "corp": make_user("x.corp", "Administrador corporativo", access=((a, None),)),
        "corpb": make_user("x.corpb", "Administrador corporativo", access=((b, None),)),
        "padm": make_user("x.padm", "Administrador de planta", access=((a, p1),)),
        "sup": make_user("x.sup", "Supervisor", access=((a, p1),)),
        "sup2": make_user("x.sup2", "Supervisor", access=((a, p2),)),
        "qa": make_user("x.qa", "Calidad", access=((a, p1),)),
        "aud": make_user("x.aud", "Auditor", access=((a, None),)),
        "op": make_user("x.op", "Operario", access=((a, p1),)),
    }
    return {**org, "users": users, **{n: client_for(u) for n, u in users.items()}}


def post(client: Any, path: str, body: dict[str, Any], idem: str | None = None) -> Any:
    return client.post(f"{API}/{path}", body, format="json", HTTP_IDEMPOTENCY_KEY=idem or key())


def new_run(env: dict[str, Any], client: str = "sup", plant: str = "plant_a1") -> dict[str, Any]:
    response = post(
        env[client], "pilot/runs/", {"plant": str(env[plant].pk), "name": f"Piloto {key()[:6]}"}
    )
    assert response.status_code == 201, response.json()
    return response.json()


def scenarios() -> list[PilotScenario]:
    return list(PilotScenario.objects.filter(active=True).order_by("position"))


# --- Permisos y capacidades -----------------------------------------------------------------


def test_capabilities_by_role(env: dict[str, Any]) -> None:
    caps = {n: env[n].get(f"{API}/auth/me/").json()["capabilities"] for n in env["users"]}
    assert caps["corp"]["approve_pilot"] and caps["corp"]["manage_release"]
    assert caps["corp"]["view_system_diagnostics"] and caps["corp"]["record_pilot"]
    assert caps["padm"]["record_pilot"] and caps["padm"]["view_system_diagnostics"]
    # pilot.approve y release.manage son de empresa: una asignación de planta no los da.
    assert not caps["padm"]["approve_pilot"] and not caps["padm"]["manage_release"]
    assert caps["sup"]["record_pilot"] and not caps["sup"]["view_release"]
    assert (
        caps["aud"]["view_release"]
        and caps["aud"]["view_pilot"]
        and not caps["aud"]["record_pilot"]
    )
    assert not any(caps["op"][k] for k in ("view_release", "view_pilot", "view_system_diagnostics"))
    assert env["op"].get(f"{API}/pilot/runs/").status_code == 403
    assert env["sup"].get(f"{API}/meta/release/").status_code == 403
    assert env["sup"].get(f"{API}/operations/diagnostics/").status_code == 403


def test_scope_of_runs(env: dict[str, Any]) -> None:
    run = new_run(env)
    # Otra planta de la misma empresa y otra empresa: no existe (404).
    assert env["sup2"].get(f"{API}/pilot/runs/{run['id']}/").status_code == 404
    assert env["corpb"].get(f"{API}/pilot/runs/{run['id']}/").status_code == 404
    # El corporativo de A y el auditor la ven.
    assert env["corp"].get(f"{API}/pilot/runs/{run['id']}/").status_code == 200
    assert env["aud"].get(f"{API}/pilot/runs/{run['id']}/").status_code == 200
    ids = [r["id"] for r in env["sup2"].get(f"{API}/pilot/runs/").json()["results"]]
    assert run["id"] not in ids
    # Planta fuera de alcance en el cuerpo: 400 neutral.
    bad = post(env["sup"], "pilot/runs/", {"plant": str(env["plant_b"].pk), "name": "X"})
    assert bad.status_code == 400 and "plant" in bad.json()["fields"]
    # Resultado sobre una ronda ajena: 400 neutral, no 404.
    other = post(
        env["sup2"],
        "pilot/results/",
        {"run": run["id"], "scenario": str(scenarios()[0].pk), "status": "passed", "evidence": "x"},
    )
    assert other.status_code == 400 and "run" in other.json()["fields"]
    # El auditor ve, pero no registra (403 auditado).
    denied = post(
        env["aud"],
        "pilot/results/",
        {"run": run["id"], "scenario": str(scenarios()[0].pk), "status": "passed", "evidence": "x"},
    )
    assert denied.status_code == 403
    assert AuditEvent.objects.filter(action=AuditEvent.Action.PILOT_DENIED).exists()


# --- Resultados -------------------------------------------------------------------------------


def test_result_is_idempotent_and_latest_counts(env: dict[str, Any]) -> None:
    run = new_run(env)
    first = scenarios()[0]
    body = {
        "run": run["id"],
        "scenario": str(first.pk),
        "status": "failed",
        "evidence": "Captura 2",
        "notes": "No guarda",
    }
    idem = key()
    one = post(env["sup"], "pilot/results/", body, idem)
    two = post(env["sup"], "pilot/results/", body, idem)
    assert one.status_code == 201 and two.json()["id"] == one.json()["id"]
    assert PilotResult.objects.filter(run_id=run["id"]).count() == 1
    conflict = post(env["sup"], "pilot/results/", {**body, "notes": "Otro"}, idem)
    assert conflict.status_code == 409
    # Fallido sin observaciones y sin evidencia: 400.
    assert post(env["sup"], "pilot/results/", {**body, "notes": ""}).status_code == 400
    assert post(env["sup"], "pilot/results/", {**body, "evidence": ""}).status_code == 400
    # Vale el último resultado del escenario.
    again = post(env["qa"], "pilot/results/", {**body, "status": "passed", "notes": ""})
    assert again.status_code == 201
    detail = env["sup"].get(f"{API}/pilot/runs/{run['id']}/").json()
    row = next(s for s in detail["scenarios"] if s["code"] == first.code)
    assert row["result"]["status"] == "passed"
    assert detail["summary"]["passed"] == 1 and detail["summary"]["failed"] == 0
    assert detail["summary"]["pending"] == len(scenarios()) - 1
    history = env["sup"].get(f"{API}/pilot/runs/{run['id']}/results/").json()
    assert history["count"] == 2


def test_result_rows_are_append_only_in_postgres(env: dict[str, Any]) -> None:
    run = new_run(env)
    response = post(
        env["sup"],
        "pilot/results/",
        {
            "run": run["id"],
            "scenario": str(scenarios()[0].pk),
            "status": "passed",
            "evidence": "ok",
        },
    )
    item = PilotResult.objects.get(pk=response.json()["id"])
    with pytest.raises(IntegrityError), transaction.atomic():
        PilotResult.objects.filter(pk=item.pk).update(status="failed", notes="x")
    with pytest.raises(IntegrityError), transaction.atomic():
        PilotResult.objects.filter(pk=item.pk).delete()
    with pytest.raises(IntegrityError), transaction.atomic():
        PilotRun.objects.filter(pk=run["id"]).update(name="Otro")


# --- Incidencias ------------------------------------------------------------------------------


def test_incident_timeline(env: dict[str, Any]) -> None:
    run = new_run(env)
    opened = post(
        env["sup"],
        f"pilot/runs/{run['id']}/incidents/",
        {
            "severity": "S2",
            "component": "execution",
            "title": "No cierra la orden",
            "description": "Error al cerrar",
        },
    )
    assert opened.status_code == 201, opened.json()
    incident = opened.json()
    assert incident["code"] == "INC-0001" and incident["events"][0]["kind"] == "opened"
    iid = incident["id"]
    assert (
        post(env["sup"], f"pilot/incidents/{iid}/events/", {"action": "resolve"}).status_code == 400
    )
    assert (
        post(
            env["sup"], f"pilot/incidents/{iid}/events/", {"action": "note", "text": "Se reproduce"}
        ).status_code
        == 200
    )
    assert (
        post(
            env["qa"], f"pilot/incidents/{iid}/events/", {"action": "severity", "severity": "S3"}
        ).status_code
        == 200
    )
    resolved = post(
        env["sup"],
        f"pilot/incidents/{iid}/events/",
        {"action": "resolve", "text": "Corregido en rc.2"},
    )
    body = resolved.json()
    assert body["status"] == "resolved" and body["severity"] == "S3"
    assert [e["kind"] for e in body["events"]] == ["opened", "note", "severity", "resolved"]
    assert (
        post(
            env["sup2"], f"pilot/incidents/{iid}/events/", {"action": "note", "text": "x"}
        ).status_code
        == 404
    )
    second = post(
        env["sup"],
        f"pilot/runs/{run['id']}/incidents/",
        {"severity": "S4", "component": "reporting", "title": "Texto", "description": "Etiqueta"},
    )
    assert second.json()["code"] == "INC-0002"
    with pytest.raises(IntegrityError), transaction.atomic():
        IncidentEvent.objects.filter(incident_id=iid).delete()
    with pytest.raises(IntegrityError), transaction.atomic():
        Incident.objects.filter(pk=iid).update(title="Cambiado")
    assert AuditEvent.objects.filter(
        action=AuditEvent.Action.INCIDENT_RESOLVED, entity_id=iid
    ).exists()


# --- Aceptación -------------------------------------------------------------------------------


def test_go_requires_everything_passed_and_no_blocking_incident(env: dict[str, Any]) -> None:
    run = new_run(env)
    path = f"pilot/runs/{run['id']}/acceptance/"
    go = {"decision": "go", "reason": "Piloto completo", "conditions": "Soporte 2 semanas en sitio"}
    # Supervisor y administrador de planta no firman.
    assert post(env["sup"], path, go).status_code == 403
    assert post(env["padm"], path, go).status_code == 403
    pending = post(env["corp"], path, go)
    assert pending.status_code == 400 and "sin ejecutar" in pending.json()["fields"]["decision"][0]
    assert (
        post(env["corp"], path, {"decision": "postpone", "reason": "Faltan escenarios"}).status_code
        == 201
    )
    for item in scenarios():
        response = post(
            env["sup"],
            "pilot/results/",
            {"run": run["id"], "scenario": str(item.pk), "status": "passed", "evidence": "ok"},
        )
        assert response.status_code == 201
    s1 = post(
        env["sup"],
        f"pilot/runs/{run['id']}/incidents/",
        {
            "severity": "S1",
            "component": "edge",
            "title": "Sin sincronía",
            "description": "No sincroniza",
        },
    ).json()
    blocked = post(env["corp"], path, go)
    assert "S1/S2" in blocked.json()["fields"]["decision"][0]
    post(
        env["sup"],
        f"pilot/incidents/{s1['id']}/events/",
        {"action": "resolve", "text": "Red restablecida"},
    )
    assert post(env["corp"], path, {**go, "conditions": ""}).status_code == 400
    signed = post(env["corp"], path, go)
    assert signed.status_code == 201, signed.json()
    assert signed.json()["summary"]["passed"] == len(scenarios())
    assert PilotRun.objects.get(pk=run["id"]).status == "accepted"
    # La ronda aceptada no admite más registros.
    late = post(
        env["sup"],
        "pilot/results/",
        {"run": run["id"], "scenario": str(scenarios()[0].pk), "status": "passed", "evidence": "x"},
    )
    assert late.status_code == 400
    listed = env["aud"].get(f"{API}/{path}").json()["items"]
    assert [i["decision"] for i in listed] == ["go", "postpone"]
    record = AcceptanceRecord.objects.get(pk=signed.json()["id"])
    with pytest.raises(IntegrityError), transaction.atomic():
        AcceptanceRecord.objects.filter(pk=record.pk).update(reason="otro")


def test_go_check_also_in_postgres(env: dict[str, Any]) -> None:
    run = new_run(env)
    with pytest.raises(IntegrityError), transaction.atomic():
        AcceptanceRecord.objects.create(
            run_id=run["id"],
            decision="go",
            reason="Directo a la base",
            summary={"pending": 3, "failed": 0, "blocked": 0, "blocking_incidents": 0},
            version="1.0.0-rc.1",
            approved_by=env["users"]["corp"],
        )


# --- Problemas conocidos ----------------------------------------------------------------------


def test_known_issues(env: dict[str, Any]) -> None:
    body = {
        "title": "Excel de 100.000 filas tarda",
        "description": "Casi un minuto",
        "workaround": "Usar CSV",
        "severity": "S3",
        "component": "reporting",
    }
    assert post(env["sup"], "pilot/known-issues/", body).status_code == 403
    assert post(env["padm"], "pilot/known-issues/", body).status_code == 403
    created = post(env["corp"], "pilot/known-issues/", body)
    assert created.status_code == 201 and created.json()["code"] == "PC-001"
    iid = created.json()["id"]
    patch = env["corp"].patch(
        f"{API}/pilot/known-issues/{iid}/",
        {"status": "fixed"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key(),
    )
    assert patch.status_code == 400
    patch = env["corp"].patch(
        f"{API}/pilot/known-issues/{iid}/",
        {"status": "fixed", "fixed_in": "1.0.1"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key(),
    )
    assert patch.status_code == 200 and patch.json()["status"] == "fixed"
    listing = env["aud"].get(f"{API}/pilot/known-issues/").json()
    assert listing["count"] == 1 and listing["can_manage"] is False


# --- Liberación y diagnóstico -----------------------------------------------------------------


def test_release_manifest_and_compatibility(env: dict[str, Any]) -> None:
    files = {"index.html": "a" * 64, "assets/app.js": "b" * 64}
    digest = manifest.hashlib.sha256(json.dumps(files, separators=(",", ":")).encode()).hexdigest()
    frontend = {
        "name": "indugestor-frontend",
        "version": "1.0.0-rc.1",
        "digest": digest,
        "files": files,
    }
    with mock.patch("sys.stdin", StringIO(json.dumps(frontend))):
        call_command("release_manifest", "--frontend", "-", stdout=StringIO())
    item = ReleaseManifest.objects.get()
    assert item.frontend == {"version": "1.0.0-rc.1", "digest": digest, "files": 2}
    assert item.version == "1.0.0-rc.1" and len(item.sha256) == 64
    assert item.migrations["pending"] == []
    body = env["corp"].get(f"{API}/meta/release/").json()
    assert body["running"]["version"] == "1.0.0-rc.1"
    assert body["matches"] is True and body["manifest"]["sha256"] == item.sha256
    compat = env["aud"].get(f"{API}/meta/compatibility/").json()
    assert compat["api_versions"] == ["v1"] and compat["postgresql"]["required_major"] == 18
    assert compat["postgresql_ok"] is True and compat["hmi_lite_min"] == "0.3.0"
    with pytest.raises(IntegrityError), transaction.atomic():
        ReleaseManifest.objects.filter(pk=item.pk).update(version="9.9.9")
    # Una huella de interfaz alterada se rechaza.
    bad = {**frontend, "digest": "0" * 64}
    with (
        mock.patch("sys.stdin", StringIO(json.dumps(bad))),
        pytest.raises(Exception, match="huella"),
    ):
        call_command("release_manifest", "--frontend", "-", stdout=StringIO())


def test_diagnostics_has_no_secrets(env: dict[str, Any], settings: Any) -> None:
    settings.IMPORT_FILES_KEY = "c2VjcmV0by1kZS1wcnVlYmEtMzItYnl0ZXMtYWFhYWE="
    response = env["padm"].get(f"{API}/operations/diagnostics/")
    assert response.status_code == 200
    body = response.json()
    raw = json.dumps(body)
    db = settings.DATABASES["default"]
    for secret in (settings.SECRET_KEY, db["PASSWORD"], settings.IMPORT_FILES_KEY):
        assert secret not in raw
    assert all(isinstance(v, bool) for v in body["config"].values())
    assert body["config"]["import_files_key"] is True
    assert body["version"]["running"] == "1.0.0-rc.1"
    assert body["migrations"]["pending"] == []
    for row in body["errors"]:
        assert set(row) == {"source", "code", "at", "plant"}
    download = env["padm"].get(f"{API}/operations/diagnostics/", {"download": "true"})
    assert download["Content-Disposition"].startswith("attachment;")
    assert AuditEvent.objects.filter(action=AuditEvent.Action.DIAGNOSTICS_DOWNLOADED).exists()


def test_diagnostics_errors_are_scoped(env: dict[str, Any]) -> None:
    JobHeartbeat.objects.create(
        name="run_report_jobs", last_status="error", last_finished_at=timezone.now()
    )
    body = env["padm"].get(f"{API}/operations/diagnostics/").json()
    assert {"source": "job", "code": "run_report_jobs"}.items() <= body["errors"][0].items()


# --- Respaldos ----------------------------------------------------------------------------------


def _backup(**extra: Any) -> BackupRecord:
    now = timezone.now()
    values = {
        "kind": "daily",
        "status": "succeeded",
        "file_name": "indugestor-daily-20270101T070000Z.dump",
        "size_bytes": 1024,
        "sha256": "a" * 64,
        "app_version": "1.0.0-rc.1",
        "table_counts": {"t": 1},
        "started_at": now - timedelta(minutes=2),
        "finished_at": now,
        **extra,
    }
    return BackupRecord.objects.create(**values)


def test_backup_rules_in_postgres(env: dict[str, Any]) -> None:
    item = _backup()
    with pytest.raises(IntegrityError), transaction.atomic():
        BackupRecord.objects.filter(pk=item.pk).update(sha256="b" * 64)
    with pytest.raises(IntegrityError), transaction.atomic():
        BackupRecord.objects.filter(pk=item.pk).delete()
    BackupRecord.objects.filter(pk=item.pk).update(pruned_at=timezone.now())
    with pytest.raises(IntegrityError), transaction.atomic():
        BackupRecord.objects.filter(pk=item.pk).update(pruned_at=None)
    failed = _backup(status="failed", file_name="", sha256="", size_bytes=0, error="x")
    with pytest.raises(IntegrityError), transaction.atomic():
        RestoreTest.objects.create(backup=failed, status="passed", target_label="alterno")
    with pytest.raises(IntegrityError), transaction.atomic():
        _backup(file_name="", sha256="")


def test_backups_listing_and_last_verified(env: dict[str, Any]) -> None:
    old = _backup(
        started_at=timezone.now() - timedelta(days=10),
        finished_at=timezone.now() - timedelta(days=10),
    )
    RestoreTest.objects.create(backup=old, status="passed", target_label="Servidor alterno")
    body = env["aud"].get(f"{API}/operations/backups/").json()
    assert body["count"] == 1 and body["results"][0]["verified"] is True
    assert body["last_verified"]["backup"]["id"] == str(old.pk)
    assert body["stale"] is True
    fresh = _backup(file_name="indugestor-daily-20270102T070000Z.dump")
    RestoreTest.objects.create(backup=fresh, status="passed", target_label="Servidor alterno")
    body = env["aud"].get(f"{API}/operations/backups/").json()
    assert body["last_verified"]["backup"]["id"] == str(fresh.pk) and body["stale"] is False


def test_prune_keeps_seven_daily_and_four_weekly(
    env: dict[str, Any], tmp_path: Any, monkeypatch: Any
) -> None:
    from apps.release import backup

    monkeypatch.setenv("BACKUP_DIR", str(tmp_path))
    now = timezone.now()
    for i in range(9):
        name = f"indugestor-daily-2027010{i}T070000Z.dump"
        (tmp_path / name).write_bytes(b"x")
        _backup(
            file_name=name,
            started_at=now - timedelta(days=i + 1),
            finished_at=now - timedelta(days=i + 1),
        )
    for i in range(5):
        name = f"indugestor-weekly-2026120{i}T070000Z.dump"
        (tmp_path / name).write_bytes(b"x")
        _backup(
            kind="weekly",
            file_name=name,
            started_at=now - timedelta(weeks=i + 1),
            finished_at=now - timedelta(weeks=i + 1),
        )
    removed = backup.prune()
    assert len(removed) == 3
    assert BackupRecord.objects.filter(kind="daily", pruned_at__isnull=True).count() == 7
    assert BackupRecord.objects.filter(kind="weekly", pruned_at__isnull=True).count() == 4
    assert len(list(tmp_path.iterdir())) == 11


def test_backup_without_dir_fails_cleanly(env: dict[str, Any], monkeypatch: Any) -> None:
    from apps.release import backup

    monkeypatch.delenv("BACKUP_DIR", raising=False)
    with pytest.raises(backup.BackupError):
        backup.backup_dir()
    assert (
        backup._clean(RuntimeError("falló /srv/backups/x.dump: sin espacio"))
        == "falló <ruta>: sin espacio"
    )


# --- Programador --------------------------------------------------------------------------------


def test_scheduler_runs_minute_and_daily_jobs_once(env: dict[str, Any], monkeypatch: Any) -> None:
    from apps.operations.management.commands import run_scheduler

    calls: list[str] = []

    def fake(name: str, *args: Any, **kwargs: Any) -> None:
        calls.append(name)
        if name in ("purge_edge_events", "backup_database"):
            JobHeartbeat.objects.update_or_create(
                name=name,
                defaults={"last_started_at": timezone.now(), "last_finished_at": timezone.now()},
            )
        if name == "run_operations":
            raise RuntimeError("falla aislada")

    monkeypatch.setattr(run_scheduler, "call_command", fake)
    # En la prueba todo corre en una transacción: no se cierran conexiones entre comandos.
    monkeypatch.setattr(run_scheduler, "close_old_connections", lambda: None)
    monkeypatch.setenv("BACKUP_DIR", "/tmp/x")
    monkeypatch.delenv("RESTORE_POSTGRES_HOST", raising=False)
    command = run_scheduler.Command()
    command.tick(daily_hour=0, restore_day=9)
    assert calls[:3] == ["run_integrations", "run_report_jobs", "run_operations"]
    assert {"purge_edge_events", "purge_import_files", "clearsessions", "backup_database"} <= set(
        calls
    )
    # Los envueltos por el programador dejan su latido.
    assert JobHeartbeat.objects.filter(name="purge_import_files").exists()
    calls.clear()
    command.tick(daily_hour=0, restore_day=9)
    assert calls == ["run_integrations", "run_report_jobs", "run_operations"]


def test_scheduler_waits_when_database_is_down(env: dict[str, Any], monkeypatch: Any) -> None:
    from apps.operations.management.commands import run_scheduler

    calls: list[str] = []
    monkeypatch.setattr(run_scheduler, "call_command", lambda name, *a, **k: calls.append(name))
    monkeypatch.setattr(run_scheduler, "close_old_connections", lambda: None)
    with (
        mock.patch.object(connection, "ensure_connection", side_effect=RuntimeError("caída")),
        mock.patch.object(connection, "close") as closed,
    ):
        run_scheduler.Command().tick(daily_hour=0, restore_day=9)
    assert closed.called
    assert calls == []


def test_version_label() -> None:
    assert manifest.app_version_label("1.0.0rc1") == "1.0.0-rc.1"
    assert manifest.app_version_label("1.0.0") == "1.0.0"
    assert manifest.app_version_label("1.1.0b2") == "1.1.0-beta.2"


@pytest.mark.django_db
def test_seed_does_not_return_permissions_removed_by_hand() -> None:
    from django.contrib.auth.models import Group, Permission

    seed_release_roles()
    group = Group.objects.get(name="Administrador de planta")
    permission = Permission.objects.get(
        content_type__app_label="release", codename="view_diagnostics"
    )
    assert group.permissions.filter(pk=permission.pk).exists()
    group.permissions.remove(permission)
    seed_release_roles()
    assert not group.permissions.filter(pk=permission.pk).exists()
    # Al volver a marcarlo a mano sale de la lista de retirados.
    group.permissions.add(permission)
    seed_release_roles()
    assert group.permissions.filter(pk=permission.pk).exists()
