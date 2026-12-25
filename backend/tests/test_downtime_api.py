# ruff: noqa: F811  (el fixture «clock» se importa y se recibe como parámetro)
"""Paros (Sprint 10): catálogo de causas, pausas convertidas en paros, paros manuales, bandeja,
clasificación, correcciones, estados automáticos, permisos e inmutabilidad en PostgreSQL."""

from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import connection, transaction
from django.db.utils import IntegrityError, InternalError

from apps.assets.models import Equipment, EquipmentType
from apps.audit.models import AuditEvent
from apps.downtime import services
from apps.downtime.models import DowntimeEvent, DowntimeReason, EquipmentStateEvent

from .downtime_support import NOW, act, at, downtime_env, get, ids, run_act, started, utc
from .execution_support import Clock, clock  # noqa: F401


@pytest.fixture
def env(org: dict[str, Any], clock: Clock) -> dict[str, Any]:
    return downtime_env(org)


def manual(env: dict[str, Any], client: str = "op", **body: Any) -> Any:
    payload = {"line": str(env["line_a"].pk), **body}
    return act(env[client], "downtime-events/", payload)


def pause_and_resume(env: dict[str, Any], clock: Clock, run: dict[str, Any], minutes: int) -> None:
    paused = run_act(env, run, "pause", body={"reason": str(env["reasons"]["pause"].pk)})
    assert paused.status_code == 200, paused.json()
    clock.advance(minutes=minutes)
    assert run_act(env, run, "resume").status_code == 200


# --- Catálogo de causas ---------------------------------------------------------------------------


def test_reason_tree_levels_and_depth(env: dict[str, Any]) -> None:
    dr = env["dr"]
    assert (dr["mec"].level, dr["motor"].level, dr["bearing"].level) == (1, 2, 3)
    company = str(env["a"].pk)
    too_deep = env["corp"].post(
        "/api/v1/downtime-reasons/",
        {
            "company": company,
            "parent": str(dr["bearing"].pk),
            "code": "X",
            "name": "X",
            "category": "breakdown",
        },
        format="json",
    )
    assert too_deep.status_code == 409 and too_deep.json()["code"] == "max_depth"
    created = env["corp"].post(
        "/api/v1/downtime-reasons/",
        {
            "company": company,
            "parent": str(dr["motor"].pk),
            "code": "MEC-MOT-ENC",
            "name": "Encoder",
            "category": "breakdown",
        },
        format="json",
    )
    assert created.status_code == 201, created.json()
    assert created.json()["level"] == 3
    duplicate = env["corp"].post(
        "/api/v1/downtime-reasons/",
        {"company": company, "code": "mec", "name": "Otra", "category": "other"},
        format="json",
    )
    assert duplicate.status_code == 409 and duplicate.json()["code"] == "duplicate_code"
    assert AuditEvent.objects.filter(action="downtime.reason_created").count() == 1


def test_reason_catalog_permissions_and_scope(env: dict[str, Any]) -> None:
    body = {"company": str(env["a"].pk), "code": "Z", "name": "Z", "category": "other"}
    for client in ("sup", "adm", "op"):
        denied = env[client].post("/api/v1/downtime-reasons/", body, format="json")
        assert denied.status_code == 403, client
    assert AuditEvent.objects.filter(action="downtime.denied").count() == 3
    # Otra empresa: referencia ajena en el cuerpo → 400 neutral; recurso ajeno → 404.
    foreign = env["b"].post("/api/v1/downtime-reasons/", body, format="json")
    assert foreign.status_code == 400 and "company" in foreign.json()["fields"]
    assert env["b"].get(f"/api/v1/downtime-reasons/{env['dr']['mec'].pk}/").status_code == 404
    listed = get(env["op"], "downtime-reasons/", company=str(env["a"].pk), leaf="true")
    assert {r["code"] for r in listed.json()["results"]} == {"MEC-MOT-ROD", "SET-CAM", "MAT"}
    assert get(env["op"], "downtime-reasons/", bogus="1").status_code == 400


def test_reason_deactivation_needs_children_inactive(env: dict[str, Any]) -> None:
    dr = env["dr"]
    blocked = env["corp"].patch(
        f"/api/v1/downtime-reasons/{dr['motor'].pk}/", {"is_active": False}, format="json"
    )
    assert blocked.status_code == 409 and blocked.json()["code"] == "has_active_children"
    leaf = env["corp"].patch(
        f"/api/v1/downtime-reasons/{dr['bearing'].pk}/", {"is_active": False}, format="json"
    )
    assert leaf.status_code == 200 and leaf.json()["is_active"] is False
    # Ahora «MEC-MOT» es la causa más específica activa.
    assert services.is_leaf(DowntimeReason.objects.get(pk=dr["motor"].pk))


def test_reason_identity_is_immutable_in_postgres(env: dict[str, Any]) -> None:
    reason = env["dr"]["mec"]
    with pytest.raises((IntegrityError, InternalError)), transaction.atomic():
        DowntimeReason.objects.filter(pk=reason.pk).update(code="OTRO")
    with pytest.raises((IntegrityError, InternalError)), transaction.atomic():
        DowntimeReason.objects.filter(pk=reason.pk).delete()


# --- Pausas → paros -------------------------------------------------------------------------------


def test_run_pause_becomes_event_with_linked_reason(env: dict[str, Any], clock: Clock) -> None:
    link = act(
        env["corp"],
        "pause-reason-links/",
        {
            "execution_reason": str(env["reasons"]["pause"].pk),
            "reason": str(env["dr"]["bearing"].pk),
        },
    )
    assert link.status_code == 200, link.json()
    run = started(env)
    pause_and_resume(env, clock, run, 20)
    event = DowntimeEvent.objects.get(run_id=run["id"])
    assert event.source == "run_pause"
    assert event.reason_id == env["dr"]["bearing"].pk
    assert event.ended_at - event.started_at == timedelta(minutes=20)
    # Una pausa con causa sin enlazar queda sin clasificar (bandeja).
    clock.advance(minutes=5)
    paused = run_act(
        env,
        run,
        "pause",
        body={"reason": str(env["reasons"]["pause_comment"].pk), "comment": "Revisión"},
    )
    assert paused.status_code == 200, paused.json()
    inbox = get(env["op"], "downtime-events/", status="unclassified")
    assert len(inbox.json()["results"]) == 1
    item = inbox.json()["results"][0]
    assert item["source"] == "run_pause" and item["ended_at"] is None
    # Un paro de pausa no se termina a mano: lo termina reanudar la ejecución.
    ended = act(env["op"], f"downtime-events/{item['id']}/end/", {"ended_at": at(NOW)})
    assert ended.status_code == 409 and ended.json()["code"] == "ended_by_source"


def test_pause_link_rejects_non_leaf_and_foreign(env: dict[str, Any]) -> None:
    body = {"execution_reason": str(env["reasons"]["pause"].pk), "reason": str(env["dr"]["mec"].pk)}
    assert act(env["corp"], "pause-reason-links/", body).status_code == 400
    wrong_kind = {"execution_reason": str(env["reasons"]["reject"].pk), "reason": None}
    assert act(env["corp"], "pause-reason-links/", wrong_kind).status_code == 400
    assert act(env["sup"], "pause-reason-links/", {**body, "reason": None}).status_code == 403


# --- Paros manuales, bandeja y clasificación ------------------------------------------------------


def test_manual_event_overlap_and_classification(env: dict[str, Any], clock: Clock) -> None:
    clock.set(utc(16))
    first = manual(env, started_at=at(utc(14)), ended_at=at(utc(14, 30)))
    assert first.status_code == 201, first.json()
    assert first.json()["status"] == "unclassified"
    overlap = manual(env, started_at=at(utc(14, 15)), ended_at=at(utc(15)))
    assert overlap.status_code == 409 and overlap.json()["code"] == "downtime_overlap"
    adjacent = manual(env, started_at=at(utc(14, 30)), ended_at=at(utc(14, 40)))
    assert adjacent.status_code == 201, adjacent.json()
    future = manual(env, started_at=at(utc(17)))
    assert future.status_code == 400
    # Clasificar exige la causa más específica.
    eid = first.json()["id"]
    group = act(env["op"], f"downtime-events/{eid}/classify/", {"reason": str(env["dr"]["mec"].pk)})
    assert group.status_code == 400
    ok = act(
        env["op"], f"downtime-events/{eid}/classify/", {"reason": str(env["dr"]["bearing"].pk)}
    )
    assert ok.status_code == 200 and ok.json()["reason"]["code"] == "MEC-MOT-ROD"
    again = act(
        env["op"], f"downtime-events/{eid}/classify/", {"reason": str(env["dr"]["material"].pk)}
    )
    assert again.status_code == 409 and again.json()["code"] == "already_classified"
    assert AuditEvent.objects.filter(action="downtime.classified").count() == 1


def test_open_manual_event_and_end(env: dict[str, Any], clock: Clock) -> None:
    opened = manual(
        env, started_at=at(NOW - timedelta(minutes=10)), reason=str(env["dr"]["material"].pk)
    )
    assert opened.status_code == 201, opened.json()
    assert opened.json()["duration_seconds"] is None
    eid = opened.json()["id"]
    clock.advance(minutes=5)
    ended = act(
        env["op"], f"downtime-events/{eid}/end/", {"ended_at": at(NOW + timedelta(minutes=5))}
    )
    assert ended.status_code == 200 and ended.json()["duration_seconds"] == 900
    twice = act(
        env["op"], f"downtime-events/{eid}/end/", {"ended_at": at(NOW + timedelta(minutes=5))}
    )
    assert twice.status_code == 409 and twice.json()["code"] == "already_ended"


def test_equipment_applicability(env: dict[str, Any], clock: Clock) -> None:
    kind = EquipmentType.objects.create(company=env["a"], code="EMP", name="Empacadora")
    other = EquipmentType.objects.create(company=env["a"], code="MOL", name="Molino")
    equipment = Equipment.objects.create(
        plant=env["plant_a1"],
        area=env["area_a"],
        line=env["line_a"],
        equipment_type=kind,
        code="E1",
        name="E1",
    )
    env["dr"]["material"].equipment_types.set([other])
    created = manual(
        env, equipment=str(equipment.pk), started_at=at(utc(12)), ended_at=at(utc(12, 5))
    )
    eid = created.json()["id"]
    refused = act(
        env["op"], f"downtime-events/{eid}/classify/", {"reason": str(env["dr"]["material"].pk)}
    )
    assert refused.status_code == 400
    env["dr"]["material"].equipment_types.add(kind)
    ok = act(
        env["op"], f"downtime-events/{eid}/classify/", {"reason": str(env["dr"]["material"].pk)}
    )
    assert ok.status_code == 200


# --- Correcciones ---------------------------------------------------------------------------------


def test_correction_creates_new_record_and_keeps_original(
    env: dict[str, Any], clock: Clock
) -> None:
    clock.set(utc(16))
    created = manual(
        env, started_at=at(utc(14)), ended_at=at(utc(14, 30)), reason=str(env["dr"]["material"].pk)
    )
    eid = created.json()["id"]
    body = {
        "reason": str(env["dr"]["bearing"].pk),
        "ended_at": at(utc(14, 45)),
        "correction_reason": "Era rodamiento, no material",
    }
    assert act(env["op"], f"downtime-events/{eid}/correct/", body).status_code == 403
    short = act(env["sup"], f"downtime-events/{eid}/correct/", {**body, "correction_reason": "x"})
    assert short.status_code == 400
    fixed = act(env["sup"], f"downtime-events/{eid}/correct/", body)
    assert fixed.status_code == 200, fixed.json()
    new = fixed.json()
    assert new["id"] != eid and new["corrects"] == eid
    assert new["duration_seconds"] == 45 * 60 and new["reason"]["code"] == "MEC-MOT-ROD"
    original = DowntimeEvent.objects.get(pk=eid)
    assert original.superseded_by_id is not None and original.reason.code == "MAT"
    detail = get(env["sup"], f"downtime-events/{new['id']}/").json()
    assert [h["id"] for h in detail["history"]] == [eid, new["id"]]
    # El reemplazado ya no cambia (ni por la API ni en la base).
    again = act(env["sup"], f"downtime-events/{eid}/correct/", body)
    assert again.status_code == 409 and again.json()["code"] == "downtime_immutable"
    with pytest.raises((IntegrityError, InternalError)), transaction.atomic():
        DowntimeEvent.objects.filter(pk=eid).update(comment="cambio")
    # La lista muestra solo los vigentes salvo que se pidan los reemplazados.
    assert ids(get(env["sup"], "downtime-events/")) == [new["id"]]
    assert len(ids(get(env["sup"], "downtime-events/", include_superseded="true"))) == 2


def test_events_are_never_deleted(env: dict[str, Any], clock: Clock) -> None:
    created = manual(env, started_at=at(utc(12)), ended_at=at(utc(12, 5)))
    with pytest.raises((IntegrityError, InternalError)), transaction.atomic():
        DowntimeEvent.objects.filter(pk=created.json()["id"]).delete()


# --- Estados automáticos (contrato) ---------------------------------------------------------------


def test_state_contract_creates_automatic_event_and_flags_conflicts(
    env: dict[str, Any], clock: Clock
) -> None:
    clock.set(utc(16))
    manual(env, started_at=at(utc(14)), ended_at=at(utc(14, 30)))
    state = services.record_state(
        line=env["line_a"],
        equipment=None,
        state="fault",
        source="hmi_lite",
        external_id="evt-1",
        started_at=utc(14, 10),
        confidence=Decimal("0.9"),
    )
    same = services.record_state(
        line=env["line_a"],
        equipment=None,
        state="fault",
        source="hmi_lite",
        external_id="evt-1",
        started_at=utc(14, 10),
    )
    assert same.pk == state.pk
    services.close_state(
        source="hmi_lite", line=env["line_a"], external_id="evt-1", ended_at=utc(14, 20)
    )
    automatic = DowntimeEvent.objects.get(state_event=state)
    assert automatic.source == "automatic" and automatic.ended_at == utc(14, 20)
    listed = get(env["sup"], "downtime-events/").json()["results"]
    assert all(item["conflict"] for item in listed) and len(listed) == 2
    overlapping = services.record_state(
        line=env["line_a"],
        equipment=None,
        state="stopped",
        source="hmi_lite",
        external_id="evt-2",
        started_at=utc(14, 15),
    )
    assert EquipmentStateEvent.objects.get(pk=overlapping.pk).conflict is True
    running = services.record_state(
        line=env["line_a"],
        equipment=None,
        state="running",
        source="hmi_lite",
        external_id="evt-3",
        started_at=utc(15),
    )
    assert not DowntimeEvent.objects.filter(state_event=running).exists()
    assert get(env["sup"], "equipment-state-events/").json()["count"] == 3


# --- Alcance y permisos ---------------------------------------------------------------------------


def test_scope_and_permissions(env: dict[str, Any], clock: Clock) -> None:
    created = manual(env, started_at=at(utc(12)), ended_at=at(utc(12, 5)))
    eid = created.json()["id"]
    # Otra planta: no lo ve (404) ni puede registrar en la línea (400 neutral).
    assert env["other"].get(f"/api/v1/downtime-events/{eid}/").status_code == 404
    foreign = manual(env, "other", started_at=at(utc(12, 10)))
    assert foreign.status_code == 400 and "line" in foreign.json()["fields"]
    # El auditor y el administrador de planta consultan pero no registran.
    assert get(env["aud"], "downtime-events/").status_code == 200
    assert manual(env, "aud", started_at=at(utc(12, 10))).status_code == 403
    assert manual(env, "adm", started_at=at(utc(12, 10))).status_code == 403
    assert env["b"].get("/api/v1/downtime-events/").json()["count"] == 0


def test_capabilities_in_me(env: dict[str, Any]) -> None:
    caps = env["op"].get("/api/v1/auth/me/").json()["capabilities"]
    assert caps["view_downtime"] and caps["classify_downtime"]
    assert not caps["correct_downtime"] and not caps["view_oee"]
    ana = env["ana"].get("/api/v1/auth/me/").json()["capabilities"]
    assert ana["view_oee"] and ana["recalculate_oee"] and not ana["classify_downtime"]


def test_pause_trigger_runs_in_postgres(env: dict[str, Any]) -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM pg_trigger WHERE tgname LIKE 'downtime%'")
        assert cursor.fetchone()[0] >= 4
