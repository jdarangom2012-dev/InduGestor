# ruff: noqa: F811  (el fixture «clock» se importa y se recibe como parámetro)
"""OEE (Sprint 10): calendario versionado, aritmética de intervalos, fórmulas con casos conocidos,
N/A, rendimiento > 100 %, respaldo de capacidad nominal, agregación por planta, paros abiertos,
snapshots reproducibles e inmutables y permisos."""

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import transaction
from django.db.utils import IntegrityError, InternalError

from apps.audit.models import AuditEvent
from apps.downtime.calendar import windows
from apps.oee import engine
from apps.oee.models import OeeSnapshot
from apps.organization.models import Area, ProductionLine, Shift

from .downtime_support import act, at, downtime_env, get, later, run_act, started, utc
from .execution_support import Clock, clock  # noqa: F401
from .orders_support import unit

DAY = {"from": at(utc(5)), "to": at(utc(5, day=2))}  # 2027-03-01 00:00–24:00 en Bogotá


@pytest.fixture
def env(org: dict[str, Any], clock: Clock) -> dict[str, Any]:
    return downtime_env(org)


def oee(env: dict[str, Any], client: str = "sup", **params: Any) -> Any:
    query = {"scope": f"line:{env['line_a'].pk}", "granularity": "day", **DAY, **params}
    return get(env[client], "oee/", **query)


def rate(env: dict[str, Any], per_hour: str = "100", **extra: Any) -> Any:
    body = {
        "line": str(env["line_a"].pk),
        "product": str(env["product"].pk),
        "rate_per_hour": per_hour,
        "uom": str(unit("kg").pk),
        "effective_from": at(utc(10)),
        **extra,
    }
    return act(env["adm"], "ideal-rates/", body)


def declare(env: dict[str, Any], run: dict[str, Any], **body: Any) -> None:
    response = run_act(env, run, "declare", body=body)
    assert response.status_code == 201, response.json()


def known_day(env: dict[str, Any], clock: Clock) -> dict[str, Any]:
    """Turno T1 (11–19 UTC, 8 h) con descanso de 30 min, cambio planificado de 30 min, pausa no
    planificada de 1 h, 500 kg declarados (450 buenos) a 100 kg/h."""
    brk = act(
        env["adm"],
        f"production-calendars/{env['plant_a1'].pk}/breaks/",
        {"shift": str(env["shift_a"].pk), "name": "Almuerzo", "start_time": "10:00", "minutes": 30},
    )
    assert brk.status_code == 201, brk.json()
    assert rate(env).status_code == 201
    clock.set(utc(12))
    run = started(env)
    clock.set(utc(13))
    paused = run_act(env, run, "pause", body={"reason": str(env["reasons"]["pause"].pk)})
    assert paused.status_code == 200
    clock.set(utc(14))
    assert run_act(env, run, "resume").status_code == 200
    later(env, clock, utc(17))
    planned = act(
        env["op"],
        "downtime-events/",
        {
            "line": str(env["line_a"].pk),
            "started_at": at(utc(16)),
            "ended_at": at(utc(16, 30)),
            "reason": str(env["dr"]["changeover"].pk),
        },
    )
    assert planned.status_code == 201, planned.json()
    declare(env, run, good_qty="450", rejected_qty="50")
    later(env, clock, utc(23))
    return run


# --- Aritmética de intervalos ---------------------------------------------------------------------


def test_interval_arithmetic() -> None:
    a = [(utc(10), utc(12)), (utc(11), utc(13)), (utc(15), utc(16))]
    merged = engine.union(a)
    assert merged == [(utc(10), utc(13)), (utc(15), utc(16))]
    assert engine.total(merged) == 4 * 3600
    assert engine.subtract(merged, [(utc(11), utc(12))]) == [
        (utc(10), utc(11)),
        (utc(12), utc(13)),
        (utc(15), utc(16)),
    ]
    assert engine.intersect(merged, [(utc(12), utc(15, 30))]) == [
        (utc(12), utc(13)),
        (utc(15), utc(15, 30)),
    ]
    assert engine.ratio(Decimal(1), Decimal(0)) is None


# --- Calendario -----------------------------------------------------------------------------------


def test_night_shift_and_dst(env: dict[str, Any]) -> None:
    plant = env["plant_a1"]
    plant.timezone = "America/New_York"
    plant.save()
    Shift.objects.create(
        plant=plant,
        code="T3",
        name="Noche",
        start_time=time(22),
        end_time=time(6),
        effective_from=date(2027, 1, 1),
    )
    # 2027-03-14: en Nueva York la hora salta de 02:00 a 03:00 (el turno de noche dura 7 h).
    start = datetime(2027, 3, 13, 12, tzinfo=UTC)
    found = [w for w in windows(plant, start, start + timedelta(days=1)) if w.shift_code == "T3"]
    assert len(found) == 1 and found[0].key == "2027-03-13/T3"
    assert engine.total([(found[0].start, found[0].end)]) == 7 * 3600
    normal = windows(plant, start - timedelta(days=7), start - timedelta(days=6))
    night = next(w for w in normal if w.shift_code == "T3")
    assert engine.total([(night.start, night.end)]) == 8 * 3600


def test_calendar_versions_and_exceptions(env: dict[str, Any]) -> None:
    pid = env["plant_a1"].pk
    path = f"production-calendars/{pid}/"
    body = {"shift": str(env["shift_a"].pk), "name": "Pausa", "start_time": "09:00", "minutes": 15}
    assert act(env["sup"], f"{path}breaks/", body).status_code == 403
    first = act(env["adm"], f"{path}breaks/", body)
    assert first.status_code == 201 and first.json()["added_in"] == 1
    overlap = act(env["adm"], f"{path}breaks/", {**body, "start_time": "09:10"})
    assert overlap.status_code == 409 and overlap.json()["code"] == "break_overlap"
    outside = act(env["adm"], f"{path}breaks/", {**body, "start_time": "15:00"})
    assert outside.status_code == 400
    holiday = act(
        env["adm"],
        f"{path}exceptions/",
        {"date": "2027-03-01", "kind": "holiday", "name": "Festivo"},
    )
    assert holiday.status_code == 201 and holiday.json()["added_in"] == 2
    removed = act(env["adm"], f"calendar-breaks/{first.json()['id']}/remove/")
    assert removed.status_code == 200 and removed.json()["removed_in"] == 3
    current = get(env["adm"], path).json()
    assert current["version"] == 3 and current["breaks"] == []
    old = get(env["adm"], path, version="1").json()
    assert [b["name"] for b in old["breaks"]] == ["Pausa"] and old["exceptions"] == []
    # El festivo deja el día sin tiempo planificado: disponibilidad N/A, nunca 0 ni 100 %.
    report = oee(env).json()
    assert report["totals"]["planned_seconds"] == 0
    assert report["totals"]["availability"] is None and report["totals"]["oee"] is None
    assert AuditEvent.objects.filter(action="downtime.calendar_changed").count() == 3
    # Otra planta: 404.
    assert env["b"].get(f"/api/v1/{path}").status_code == 404


def test_extra_shift_and_no_production(env: dict[str, Any]) -> None:
    path = f"production-calendars/{env['plant_a1'].pk}/exceptions/"
    clash = act(
        env["adm"],
        path,
        {
            "date": "2027-03-01",
            "kind": "extra_shift",
            "start_time": "13:00",
            "end_time": "18:00",
            "name": "Extra",
        },
    )
    assert clash.status_code == 409 and clash.json()["code"] == "extra_shift_overlap"
    extra = act(
        env["adm"],
        path,
        {
            "date": "2027-03-01",
            "kind": "extra_shift",
            "start_time": "14:00",
            "end_time": "18:00",
            "name": "Extra",
        },
    )
    assert extra.status_code == 201, extra.json()
    closed = act(
        env["adm"],
        path,
        {
            "date": "2027-03-01",
            "kind": "no_production",
            "shift": str(env["shift_a"].pk),
            "name": "Mantenimiento",
        },
    )
    assert closed.status_code == 201
    report = oee(env, granularity="shift").json()
    assert [p["key"] for p in report["periods"]] == ["2027-03-01/EXTRA-1400"]
    assert report["totals"]["planned_seconds"] == 4 * 3600


# --- Fórmulas con casos conocidos -----------------------------------------------------------------


def test_known_case(env: dict[str, Any], clock: Clock) -> None:
    known_day(env, clock)
    response = oee(env)
    assert response.status_code == 200, response.json()
    totals = response.json()["totals"]
    # 8 h − 30 min de descanso − 30 min de cambio planificado = 7 h planificadas.
    assert totals["scheduled_seconds"] == 7.5 * 3600
    assert totals["planned_stop_seconds"] == 1800
    assert totals["planned_seconds"] == 7 * 3600
    assert totals["unplanned_seconds"] == 3600 and totals["run_seconds"] == 6 * 3600
    assert totals["total_qty"] == "500.000000" and totals["good_qty"] == "450.000000"
    assert totals["availability"] == "0.857143"  # 6 / 7
    assert totals["performance"] == "0.833333"  # (500 / 100 h) / 6 h
    assert totals["quality"] == "0.900000"
    assert totals["oee"] == "0.642857"
    assert totals["performance_over_100"] is False and totals["provisional"] is False
    body = response.json()
    assert body["formula"]["version"] == "oee-v1" and body["calendar_version"] == 1
    assert body["periods"][0]["key"] == "2027-03-01"


def test_rework_is_not_good(env: dict[str, Any], clock: Clock) -> None:
    run = known_day(env, clock)
    declare(env, run, rework_qty="50", rework_reason=str(env["reasons"]["rework"].pk))
    totals = oee(env).json()["totals"]
    assert totals["total_qty"] == "550.000000" and totals["good_qty"] == "450.000000"
    assert totals["quality"] == "0.818182"


def test_no_production_and_missing_rate_give_na(env: dict[str, Any], clock: Clock) -> None:
    later(env, clock, utc(23))
    empty = oee(env).json()["totals"]
    assert empty["availability"] == "1.000000"
    assert empty["performance"] is None and empty["quality"] is None and empty["oee"] is None
    clock.set(utc(12))
    run = started(env)
    clock.set(utc(13))
    declare(env, run, good_qty="10")
    later(env, clock, utc(23))
    missing = oee(env).json()["totals"]
    assert missing["performance"] is None and missing["missing_rates"] == [str(env["product"].pk)]
    assert missing["quality"] == "1.000000"


def test_nominal_capacity_fallback_and_over_100(env: dict[str, Any], clock: Clock) -> None:
    line = env["line_a"]
    line.nominal_capacity = Decimal(50)
    line.capacity_unit = "kg/h"
    line.save()
    clock.set(utc(12))
    run = started(env)
    clock.set(utc(13))
    declare(env, run, good_qty="500")  # 10 h de producción ideal en 8 h de marcha
    later(env, clock, utc(23))
    totals = oee(env).json()["totals"]
    assert totals["performance"] == "1.250000" and totals["performance_over_100"] is True
    assert totals["oee"] == "1.250000"  # se señala, no se recorta


def test_open_stop_is_provisional(env: dict[str, Any], clock: Clock) -> None:
    clock.set(utc(12))
    run = started(env)
    clock.set(utc(13))
    run_act(env, run, "pause", body={"reason": str(env["reasons"]["pause"].pk)})
    clock.set(utc(15))
    totals = oee(env).json()["totals"]
    assert totals["provisional"] is True
    assert totals["unplanned_seconds"] == 2 * 3600


def test_correction_counts_at_original_time(env: dict[str, Any], clock: Clock) -> None:
    run = known_day(env, clock)
    declaration = run_act(env, run, "declare", body={"good_qty": "100"})
    first = declaration.json()["declaration"]["id"]
    later(env, clock, utc(10, day=2))  # el día siguiente
    fixed = run_act(
        env,
        run,
        "declare",
        "sup",
        {"corrects": first, "good_qty": "-100", "reason": str(env["reasons"]["correction"].pk)},
    )
    assert fixed.status_code == 201, fixed.json()
    assert oee(env).json()["totals"]["good_qty"] == "450.000000"


def test_plant_sums_lines_not_percentages(env: dict[str, Any], clock: Clock) -> None:
    known_day(env, clock)
    area = Area.objects.get(pk=env["area_a"].pk)
    ProductionLine.objects.create(plant=env["plant_a1"], area=area, code="L2", name="Línea Dos")
    plant = oee(env, scope=f"plant:{env['plant_a1'].pk}").json()
    totals = plant["totals"]
    # L2 aporta 7,5 h planificadas sin paros ni producción: los tiempos se suman.
    assert totals["planned_seconds"] == 7 * 3600 + int(7.5 * 3600)
    assert totals["run_seconds"] == 6 * 3600 + int(7.5 * 3600)
    assert totals["availability"] == "0.931034"  # 13,5 / 14,5
    assert len(plant["periods"][0]["lines"]) == 2


# --- Snapshots y permisos -------------------------------------------------------------------------


def test_recalculate_snapshot_before_and_after(env: dict[str, Any], clock: Clock) -> None:
    known_day(env, clock)
    body = {
        "scope": f"line:{env['line_a'].pk}",
        "granularity": "day",
        **DAY,
        "reason": "Cierre del día de producción",
    }
    assert act(env["sup"], "oee/recalculate/", body).status_code == 403
    assert act(env["ana"], "oee/recalculate/", {**body, "reason": "corto"}).status_code == 400
    first = act(env["ana"], "oee/recalculate/", body)
    assert first.status_code == 201, first.json()
    snap = first.json()["results"][0]
    assert snap["before"] is None and snap["after"]["oee"] == "0.642857"
    assert snap["after"]["formula_version"] == "oee-v1"
    # Recalcular sin cambios: nuevo snapshot con el mismo hash; el anterior se conserva.
    second = act(env["ana"], "oee/recalculate/", body).json()["results"][0]
    assert second["changed"] is False
    assert second["before"]["id"] == snap["after"]["id"]
    assert second["after"]["inputs_hash"] == snap["after"]["inputs_hash"]
    # Una corrección de paro cambia el resultado y el hash.
    event = get(env["sup"], "downtime-events/", source="manual").json()["results"][0]
    corrected = act(
        env["sup"],
        f"downtime-events/{event['id']}/correct/",
        {"ended_at": at(utc(16, 15)), "correction_reason": "El cambio duró 15 minutos"},
    )
    assert corrected.status_code == 200, corrected.json()
    third = act(env["ana"], "oee/recalculate/", body).json()["results"][0]
    assert third["changed"] is True and third["after"]["planned_seconds"] == 7.25 * 3600
    listed = get(env["ana"], "oee-snapshots/", period_key="2027-03-01")
    assert listed.json()["count"] == 3
    current = get(env["ana"], "oee-snapshots/", current="true").json()["results"]
    assert [s["id"] for s in current] == [third["after"]["id"]]
    detail = get(env["ana"], f"oee-snapshots/{third['after']['id']}/").json()
    assert (
        detail["inputs"]["formula"] == "oee-v1" and detail["before"]["id"] == second["after"]["id"]
    )
    assert engine.digest(detail["inputs"]) == detail["inputs_hash"]
    with pytest.raises((IntegrityError, InternalError)), transaction.atomic():
        OeeSnapshot.objects.filter(pk=snap["after"]["id"]).update(oee=Decimal(1))
    with pytest.raises((IntegrityError, InternalError)), transaction.atomic():
        OeeSnapshot.objects.filter(pk=snap["after"]["id"]).delete()
    assert AuditEvent.objects.filter(action="oee.recalculated").count() == 3


def test_oee_permissions(env: dict[str, Any], clock: Clock) -> None:
    assert oee(env, "op").status_code == 403
    for client in ("sup", "adm", "aud", "ana", "corp"):
        assert oee(env, client).status_code == 200, client
    assert oee(env, "other").status_code == 403  # el operario no consulta OEE
    assert oee(env, "b").status_code == 404
    assert oee(env, scope="line:nope").status_code == 400
    assert oee(env, bogus="1").status_code == 400
    assert rate(env).status_code == 201
    sup_rate = act(
        env["sup"],
        "ideal-rates/",
        {
            "line": str(env["line_a"].pk),
            "product": str(env["product"].pk),
            "rate_per_hour": "90",
            "uom": str(unit("kg").pk),
        },
    )
    assert sup_rate.status_code == 403
    assert AuditEvent.objects.filter(action="oee.denied").exists()


def test_summary_mode_matches_detail(env: dict[str, Any], clock: Clock) -> None:
    """El modo resumido (tableros del Sprint 16) da las mismas cifras que el recorrido detallado,
    con cambio de velocidad a mitad del día, reproceso y corrección del día siguiente."""
    run = known_day(env, clock)
    declaration = run_act(env, run, "declare", body={"good_qty": "100"})
    first = declaration.json()["declaration"]["id"]
    assert (
        rate(env, "120", effective_from=at(utc(23, 30)), reason="Nueva boquilla").status_code == 201
    )
    clock.set(utc(23, 45))
    declare(env, run, good_qty="60", rework_qty="6", rework_reason=str(env["reasons"]["rework"].pk))
    later(env, clock, utc(10, day=2))
    fixed = run_act(
        env,
        run,
        "declare",
        "sup",
        {"corrects": first, "good_qty": "-40", "reason": str(env["reasons"]["correction"].pk)},
    )
    assert fixed.status_code == 201, fixed.json()
    plant, lines = env["plant_a1"], [env["line_a"]]
    for start, end in ((utc(0), utc(0, day=2)), (utc(0), utc(23, 30)), (utc(0), utc(12, day=2))):
        detail = engine.compute(plant, lines, start, end).figures()
        summary = engine.compute(plant, lines, start, end, detail=False).figures()
        assert summary == detail, (start, end)
    summary = engine.compute(plant, lines, utc(0), utc(0, day=2), detail=False)
    assert summary.good_qty == Decimal(570) and summary.rework_qty == Decimal(6)
    assert summary.inputs["lines"][0]["declarations"] is None


def test_rate_history(env: dict[str, Any], clock: Clock) -> None:
    assert rate(env).status_code == 201
    no_reason = rate(env, "120", effective_from=at(utc(12)))
    assert no_reason.status_code == 400
    early = rate(env, "120", effective_from=at(utc(9)), reason="Ajuste")
    assert early.status_code == 409 and early.json()["code"] == "rate_not_after_current"
    changed = rate(env, "120", effective_from=at(utc(12)), reason="Nueva boquilla")
    assert changed.status_code == 201
    history = get(env["adm"], "ideal-rates/").json()["results"]
    assert [r["rate_per_hour"] for r in history] == ["120.000000", "100.000000"]
    assert history[1]["effective_to"] is not None
    zero = rate(env, "0", effective_from=at(utc(13)), reason="Cero no vale")
    assert zero.status_code == 400


def test_aggregation_performance(env: dict[str, Any], clock: Clock) -> None:
    """Un mes de una planta con 3 líneas y 300 paros se calcula en pocos segundos."""
    import time as clock_time

    from apps.downtime.models import DowntimeEvent

    area = Area.objects.get(pk=env["area_a"].pk)
    lines = [env["line_a"]] + [
        ProductionLine.objects.create(
            plant=env["plant_a1"], area=area, code=f"LP{i}", name=f"Línea {i}"
        )
        for i in range(2)
    ]
    corp = env["users"]["corp"]
    events = []
    for day in range(1, 31):
        for index, line in enumerate(lines):
            for slot in range(3, 6):
                start = datetime(2027, 4, day, 9 + slot + index, tzinfo=UTC)
                events.append(
                    DowntimeEvent(
                        company=env["a"],
                        plant=env["plant_a1"],
                        line=line,
                        source="manual",
                        reason=env["dr"]["bearing"] if slot % 2 else None,
                        started_at=start,
                        ended_at=start + timedelta(minutes=12),
                        created_by=corp,
                    )
                )
    DowntimeEvent.objects.bulk_create(events)
    later(env, clock, datetime(2027, 5, 2, tzinfo=UTC))
    begin = clock_time.perf_counter()
    response = get(
        env["sup"],
        "oee/",
        scope=f"plant:{env['plant_a1'].pk}",
        granularity="week",
        **{
            "from": at(datetime(2027, 4, 1, 5, tzinfo=UTC)),
            "to": at(datetime(2027, 5, 1, 5, tzinfo=UTC)),
        },
    )
    elapsed = clock_time.perf_counter() - begin
    assert response.status_code == 200, response.json()
    totals = response.json()["totals"]
    assert totals["unplanned_seconds"] == 270 * 12 * 60
    assert elapsed < 10, elapsed
