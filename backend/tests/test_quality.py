"""Calidad en proceso y liberación (Sprint 09). Datos ficticios."""

from datetime import timedelta
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from rest_framework.exceptions import ValidationError

from apps.audit.models import AuditEvent
from apps.execution.models import Batch, ProductionRun
from apps.inventory import services as inventory_services
from apps.inventory.models import InventoryLot
from apps.organization.models import ProductionLine
from apps.quality import services
from apps.quality.models import (
    CleaningRecord,
    Inspection,
    QualityDecision,
    QualityPlanVersion,
    QualityPolicy,
)

from .execution_support import Clock, clock, run_act  # noqa: F401
from .orders_support import approved_recipe
from .quality_support import (
    ASPECT,
    NOTE,
    NUMERIC,
    act,
    approved_plan,
    get,
    order_for,
    quality_env,
    started,
)

pytestmark = pytest.mark.django_db

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
PDF = b"%PDF-1.7\n" + b"0" * 64


@pytest.fixture
def env(org: dict[str, Any], clock: Clock) -> dict[str, Any]:  # noqa: F811
    return quality_env(org)


def inspect(
    env: dict[str, Any], batch_id: str, stage: str = "in_process", client: str = "cal"
) -> Any:
    return act(env[client], "inspections/", {"batch": batch_id, "stage": stage})


def results(env: dict[str, Any], inspection_id: str, *rows: tuple[str, Any]) -> Any:
    body = {"results": [{"parameter": code, "value": value} for code, value in rows]}
    return act(env["cal"], f"inspections/{inspection_id}/results/", body)


def decide(
    env: dict[str, Any], batch_id: str, status: str, client: str = "cal", **body: Any
) -> Any:
    return act(env[client], f"batches/{batch_id}/quality-decision/", {"status": status, **body})


def finish(env: dict[str, Any], run: dict[str, Any]) -> None:
    assert run_act(env, run, "declare", body={"good_qty": "1000"}).status_code == 201
    done = run_act(env, run, "complete", body={"confirm_summary": True})
    assert done.status_code == 200, done.json()


# --- Conformidad por tipo (sin base de datos) -----------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("10", "conform"),  # mínimo inclusivo
        ("9.999999", "nonconform"),
        ("11,5", "conform"),  # coma decimal
        ("12", "nonconform"),  # máximo exclusivo
        ("11.999999", "conform"),
    ],
)
def test_numeric_limits_inclusive_and_exclusive(value: str, expected: str) -> None:
    parameter = {**NUMERIC, "min_value": "10.000000", "max_value": "12.000000"}
    _, conformity = services.evaluate(parameter, value)
    assert conformity == expected


def test_numeric_precision_and_format_rejected() -> None:
    parameter = {**NUMERIC, "min_value": "10.000000", "max_value": "12.000000"}
    for bad in ("10.0000001", "abc", "NaN", "Infinity", ""):
        with pytest.raises(ValidationError):
            services.evaluate(parameter, bad)


def test_boolean_option_and_text_results() -> None:
    boolean = {"code": "OK", "data_type": "boolean", "expected_boolean": True}
    assert services.evaluate(boolean, True)[1] == "conform"
    assert services.evaluate(boolean, "no")[1] == "nonconform"
    assert services.evaluate({**boolean, "expected_boolean": None}, True)[1] == "review"
    with pytest.raises(ValidationError):
        services.evaluate(boolean, "quizás")
    assert services.evaluate(ASPECT, "normal") == ({"value_text": "Normal"}, "conform")
    assert services.evaluate(ASPECT, "Grumoso")[1] == "nonconform"
    with pytest.raises(ValidationError):
        services.evaluate(ASPECT, "Otro")
    assert services.evaluate(NOTE, "Color uniforme")[1] == "review"


# --- Planes, versiones e inmutabilidad -------------------------------------------------------------


def test_plan_lifecycle_and_approval_permission(env: dict[str, Any]) -> None:
    created = env["dis"].post(
        "/api/v1/quality-plans/",
        {
            "company": str(env["a"].pk),
            "product": str(env["product"].pk),
            "stage": "finished",
            "code": "PT-1",
            "name": "Producto terminado",
        },
        format="json",
    )
    assert created.status_code == 201, created.json()
    vid = created.json()["versions"][0]["id"]
    empty = act(env["dis"], f"quality-plan-versions/{vid}/submit/")
    assert empty.status_code == 409 and empty.json()["code"] == "plan_without_parameters"
    bad = env["dis"].patch(
        f"/api/v1/quality-plan-versions/{vid}/",
        {
            "parameters": [
                {**NUMERIC, "min_value": "13"},
                {
                    **ASPECT,
                    "options": [
                        {"value": "X", "conforming": False},
                        {"value": "Y", "conforming": False},
                    ],
                },
            ]
        },
        format="json",
    )
    assert bad.status_code == 400 and {"parameters[0]", "parameters[1]"} <= set(
        bad.json()["fields"]
    )
    saved = env["dis"].patch(
        f"/api/v1/quality-plan-versions/{vid}/",
        {"parameters": [NUMERIC, ASPECT], "frequency": "every_n_cycles", "frequency_value": 3},
        format="json",
    )
    assert saved.status_code == 200, saved.json()
    assert [p["code"] for p in saved.json()["parameters"]] == ["HUM", "ASP"]
    assert act(env["dis"], f"quality-plan-versions/{vid}/submit/").status_code == 200
    denied = act(env["dis"], f"quality-plan-versions/{vid}/approve/")
    assert denied.status_code == 403
    assert AuditEvent.objects.filter(action="quality.denied").exists()
    approved = act(env["jefe"], f"quality-plan-versions/{vid}/approve/")
    assert approved.status_code == 200 and approved.json()["status"] == "approved"
    assert len(approved.json()["content_hash"]) == 64
    frozen = env["dis"].patch(
        f"/api/v1/quality-plan-versions/{vid}/", {"change_summary": "x"}, format="json"
    )
    assert frozen.status_code == 409 and frozen.json()["code"] == "version_not_draft"
    second = act(env["dis"], f"quality-plans/{created.json()['id']}/new-version/")
    assert second.status_code == 201 and second.json()["version_no"] == 2
    assert [p["code"] for p in second.json()["parameters"]] == ["HUM", "ASP"]
    again = act(env["dis"], f"quality-plans/{created.json()['id']}/new-version/")
    assert again.status_code == 409 and again.json()["code"] == "open_version_exists"


def test_approved_version_is_immutable_in_postgresql(env: dict[str, Any]) -> None:
    version = approved_plan(env)["version"]
    with pytest.raises(IntegrityError), transaction.atomic():
        QualityPlanVersion.objects.filter(pk=version["id"]).update(frequency="manual")
    with pytest.raises(IntegrityError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(
            "UPDATE quality_qualityparameter SET max_value = 99 WHERE version_id = %s",
            [version["id"]],
        )


def test_second_approval_obsoletes_previous(env: dict[str, Any]) -> None:
    plan = approved_plan(env)["plan"]
    second = act(env["dis"], f"quality-plans/{plan['id']}/new-version/").json()
    act(env["dis"], f"quality-plan-versions/{second['id']}/submit/")
    assert act(env["jefe"], f"quality-plan-versions/{second['id']}/approve/").status_code == 200
    statuses = dict(
        QualityPlanVersion.objects.filter(plan_id=plan["id"]).values_list("version_no", "status")
    )
    assert statuses == {1: "obsolete", 2: "approved"}


# --- Inspecciones, bloqueo automático y liberación con historial -----------------------------------


def test_demo_block_by_critical_result_then_release_with_history(env: dict[str, Any]) -> None:
    approved_plan(env, parameters=[NUMERIC, ASPECT])
    run = started(env)
    batch_id = run["batch"]["id"]
    first = inspect(env, batch_id)
    assert first.status_code == 201, first.json()
    sample = first.json()
    assert [p["code"] for p in sample["parameters"]] == ["HUM", "ASP"]
    assert Inspection.objects.get(pk=sample["id"]).plan_snapshot["version"]["version_no"] == 1

    out = results(env, sample["id"], ("HUM", "12.0"), ("ASP", "Normal"))
    assert out.status_code == 200, out.json()
    assert Batch.objects.get(pk=batch_id).quality_status == "blocked"
    automatic = QualityDecision.objects.get(batch_id=batch_id)
    assert automatic.automatic and automatic.status == "blocked" and "HUM" in automatic.reason
    repeat = results(env, sample["id"], ("HUM", "11"))
    assert repeat.status_code == 409 and repeat.json()["code"] == "result_already_recorded"
    assert (
        act(env["cal"], f"inspections/{sample['id']}/complete/").json()["conformity"]
        == "nonconform"
    )

    second = inspect(env, batch_id).json()
    assert results(env, second["id"], ("HUM", "11"), ("ASP", "Normal")).status_code == 200
    assert (
        Batch.objects.get(pk=batch_id).quality_status == "blocked"
    )  # una muestra conforme no libera sola
    assert (
        act(env["cal"], f"inspections/{second['id']}/complete/").json()["conformity"] == "conform"
    )

    running = decide(env, batch_id, "released", expected_status="blocked")
    assert running.status_code == 409 and running.json()["code"] == "run_open"
    finish(env, run)
    released = decide(env, batch_id, "released", expected_status="blocked")
    assert released.status_code == 201, released.json()
    body = released.json()
    assert body["batch"]["quality_status"] == "released"
    assert [d["status"] for d in body["decisions"]] == ["released", "blocked"]
    assert AuditEvent.objects.filter(action="quality.decision_recorded").count() == 2


def test_release_requires_complete_results(env: dict[str, Any]) -> None:
    approved_plan(env, stage="finished", parameters=[NUMERIC, ASPECT, NOTE])
    run = started(env)
    finish(env, run)
    batch_id = run["batch"]["id"]
    missing = decide(env, batch_id, "released")
    assert missing.status_code == 409 and missing.json()["code"] == "release_requirements_not_met"
    sample = inspect(env, batch_id, "finished").json()
    results(env, sample["id"], ("HUM", "11"))
    incomplete = act(env["cal"], f"inspections/{sample['id']}/complete/")
    assert incomplete.status_code == 409 and incomplete.json()["code"] == "results_incomplete"
    results(env, sample["id"], ("ASP", "Normal"))
    assert act(env["cal"], f"inspections/{sample['id']}/complete/").status_code == 200
    assert decide(env, batch_id, "released").status_code == 201


def test_conditional_release_needs_reason_and_special_permission(env: dict[str, Any]) -> None:
    run = started(env)
    finish(env, run)
    batch_id = run["batch"]["id"]
    assert decide(env, batch_id, "blocked", reason="Sospecha de humedad").status_code == 201
    denied = decide(env, batch_id, "conditionally_released", reason="Uso en lote interno")
    assert denied.status_code == 403
    no_reason = decide(env, batch_id, "conditionally_released", client="jefe")
    assert no_reason.status_code == 400 and "reason" in no_reason.json()["fields"]
    ok = decide(
        env, batch_id, "conditionally_released", client="jefe", reason="Uso en lote interno"
    )
    assert ok.status_code == 201
    decision = QualityDecision.objects.filter(batch_id=batch_id).order_by("-created_at").first()
    assert decision is not None and decision.override


def test_stale_decision_and_direct_status_change_rejected(env: dict[str, Any]) -> None:
    run = started(env)
    batch_id = run["batch"]["id"]
    stale = decide(
        env, batch_id, "blocked", reason="Prueba de concurrencia", expected_status="released"
    )
    assert stale.status_code == 409 and stale.json()["code"] == "quality_status_changed"
    with pytest.raises(IntegrityError), transaction.atomic():
        Batch.objects.filter(pk=batch_id).update(quality_status="released")
    with pytest.raises(IntegrityError), transaction.atomic():
        QualityDecision.objects.create(
            company_id=env["a"].pk,
            plant_id=env["plant_a1"].pk,
            batch_id=batch_id,
            status="blocked",
            previous_status="released",
            reason="Desfasada",
            actor=env["users"]["cal"],
        )
    assert decide(env, batch_id, "blocked", reason="Prueba de bloqueo").status_code == 201
    with pytest.raises(IntegrityError), transaction.atomic():
        QualityDecision.objects.filter(batch_id=batch_id).update(reason="Otro")


# --- Integración con inventario ------------------------------------------------------------------


def test_produced_lot_follows_quality_status(env: dict[str, Any]) -> None:
    run = started(env)
    batch = Batch.objects.get(pk=run["batch"]["id"])
    assert inventory_services._initial_status(batch) == "quarantine"
    QualityPolicy.objects.create(
        company=env["a"], plant=env["plant_a1"], allow_pending_consumption=True
    )
    assert inventory_services._initial_status(batch) == "available"
    lot = InventoryLot.objects.create(
        company=env["a"],
        product=env["product"],
        lot_code=batch.code,
        source_batch=batch,
        status="quarantine",
    )
    finish(env, run)
    assert (
        decide(env, str(batch.pk), "blocked", reason="Fuera de especificación").status_code == 201
    )
    lot.refresh_from_db()
    assert lot.status == "blocked"
    assert decide(env, str(batch.pk), "released", expected_status="blocked").status_code == 201
    lot.refresh_from_db()
    assert lot.status == "available"
    manual = act(
        env["sup"],
        f"inventory-lots/{lot.pk}/set-status/",
        {"status": "blocked", "reason": "Prueba manual"},
    )
    assert manual.status_code == 409 and manual.json()["code"] == "quality_controlled"


# --- Evidencias -----------------------------------------------------------------------------------


def upload(
    env: dict[str, Any], inspection_id: str, name: str, content: bytes, client: str = "cal"
) -> Any:
    from django.core.files.uploadedfile import SimpleUploadedFile

    return env[client].post(
        f"/api/v1/inspections/{inspection_id}/evidences/",
        {"file": SimpleUploadedFile(name, content)},
        format="multipart",
    )


def test_evidence_validates_real_type_and_downloads_safely(env: dict[str, Any]) -> None:
    approved_plan(env)
    run = started(env)
    sample = inspect(env, run["batch"]["id"]).json()
    assert upload(env, sample["id"], "nota.txt", b"hola").status_code == 400
    disguised = upload(env, sample["id"], "informe.pdf", PNG)
    assert disguised.status_code == 400 and "file" in disguised.json()["fields"]
    assert (
        upload(env, sample["id"], "grande.pdf", b"%PDF-" + b"0" * (10 * 1024 * 1024)).status_code
        == 400
    )
    ok = upload(env, sample["id"], "foto.png", PNG)
    assert ok.status_code == 201, ok.json()
    assert upload(env, sample["id"], "otra.png", PNG).json()["code"] == "duplicate_evidence"
    assert upload(env, sample["id"], "acta.pdf", PDF).status_code == 201
    download = env["aud"].get(f"/api/v1/inspection-evidences/{ok.json()['id']}/download/")
    assert download.status_code == 200
    assert download["X-Content-Type-Options"] == "nosniff"
    assert download["Content-Type"] == "image/png"
    assert upload(env, sample["id"], "aud.png", PNG + b"1", client="aud").status_code == 403


# --- Alcance y permisos ---------------------------------------------------------------------------


def test_scope_and_neutral_references(env: dict[str, Any]) -> None:
    approved_plan(env)
    run = started(env)
    batch_id = run["batch"]["id"]
    sample = inspect(env, batch_id).json()
    assert env["cal2"].get(f"/api/v1/inspections/{sample['id']}/").status_code == 404
    assert env["b"].get(f"/api/v1/batches/{batch_id}/quality/").status_code == 404
    foreign = inspect(env, batch_id, client="cal2")
    assert foreign.status_code == 400 and foreign.json()["fields"]["batch"] == [
        "No existe o no tienes acceso."
    ]
    auditor = inspect(env, batch_id, client="aud")
    assert auditor.status_code == 403
    assert env["op"].get(f"/api/v1/batches/{batch_id}/quality/").status_code == 200
    assert decide(env, batch_id, "blocked", client="op", reason="No puedo").status_code == 403
    assert AuditEvent.objects.filter(action="quality.denied").count() >= 2


def test_no_approved_plan_and_pending_inbox(env: dict[str, Any]) -> None:
    run = started(env)
    none = inspect(env, run["batch"]["id"])
    assert none.status_code == 409 and none.json()["code"] == "no_approved_plan"
    approved_plan(env)
    inbox = get(env["cal"], "quality/pending/", plant=str(env["plant_a1"].pk)).json()["results"]
    assert [(i["kind"], i["due"]) for i in inbox] == [("sample", 1)]
    inspect(env, run["batch"]["id"])
    assert (
        get(env["cal"], "quality/pending/", plant=str(env["plant_a1"].pk)).json()["results"] == []
    )
    finish(env, run)
    inbox = get(env["cal"], "quality/pending/", plant=str(env["plant_a1"].pk)).json()["results"]
    assert [i["kind"] for i in inbox] == ["decision"]


def test_nonconformance_lifecycle(env: dict[str, Any]) -> None:
    run = started(env)
    opened = act(
        env["cal"],
        "non-conformances/",
        {
            "plant": str(env["plant_a1"].pk),
            "severity": "major",
            "description": "Humedad alta en la descarga",
            "batch": run["batch"]["id"],
        },
    )
    assert opened.status_code == 201, opened.json()
    nc = opened.json()
    assert nc["code"] == "NC-00001" and nc["status"] == "open"
    # La lista decide si la pantalla ofrece «Tratar» y «Cerrar».
    for client, decides in (("cal", True), ("aud", False)):
        rows = get(env[client], "non-conformances/", plant=nc["plant"]).json()["results"]
        assert [row["capabilities"]["decide"] for row in rows] == [decides]
    no_disposition = act(
        env["cal"], f"non-conformances/{nc['id']}/close/", {"comment": "Cerrada sin disposición"}
    )
    assert no_disposition.status_code == 400
    treated = act(
        env["cal"],
        f"non-conformances/{nc['id']}/treat/",
        {"disposition": "rework", "treatment": "Secado adicional"},
    )
    assert treated.status_code == 200 and treated.json()["status"] == "in_treatment"
    closed = act(
        env["cal"], f"non-conformances/{nc['id']}/close/", {"comment": "Reproceso verificado"}
    )
    assert closed.status_code == 200 and closed.json()["status"] == "closed"
    again = act(
        env["cal"], f"non-conformances/{nc['id']}/close/", {"comment": "Cierre repetido por error"}
    )
    assert again.status_code == 409 and again.json()["code"] == "nonconformance_closed"


# --- Reglas de secuencia y limpiezas (ADR-0005) -----------------------------------------------------


def rule(env: dict[str, Any], code: str, target: Any, action: str, **body: Any) -> Any:
    payload = {
        "company": str(env["a"].pk),
        "code": code,
        "target_recipe": str(target.pk),
        "action": action,
    }
    payload.update({k: str(v.pk) if hasattr(v, "pk") else v for k, v in body.items()})
    return env["jefe"].post("/api/v1/sequence-rules/", payload, format="json")


def clean(env: dict[str, Any], start: Any, end: Any, line: Any = None) -> Any:
    return act(
        env["op"],
        "cleaning-records/",
        {
            "line": str((line or env["line_a"]).pk),
            "cleaning_type": "Barrido y soplado",
            "started_at": start.isoformat(),
            "ended_at": end.isoformat(),
        },
    )


def test_rule_by_recipe_blocks_start(env: dict[str, Any], clock: Clock) -> None:  # noqa: F811
    other = approved_recipe(env["a"], "REC-2")
    assert (
        rule(
            env,
            "SEC-1",
            other["recipe"],
            "block",
            source_recipe=env["recipe"],
            description="Medicado",
        ).status_code
        == 201
    )
    first = started(env)
    finish(env, first)
    clock.advance(minutes=10)
    blocked = act(
        env["op"],
        f"production-orders/{order_for(env, other)['id']}/start-run/",
        {"line": str(env["line_a"].pk)},
    )
    assert blocked.status_code == 409 and blocked.json()["code"] == "sequence_restricted"
    assert ProductionRun.objects.filter(line=env["line_a"]).count() == 1


def test_rule_by_material_requires_cleaning_then_snapshot(
    env: dict[str, Any],
    clock: Clock,  # noqa: F811
) -> None:
    other = approved_recipe(env["a"], "REC-2")
    created = rule(
        env,
        "SEC-2",
        other["recipe"],
        "require_cleaning",
        source_material=env["mats"][0],
        cleaning_valid_hours=2,
    )
    assert created.status_code == 201, created.json()
    first = started(env)
    finish(env, first)
    order = order_for(env, other)
    clock.advance(minutes=10)
    path = f"production-orders/{order['id']}/start-run/"
    body = {"line": str(env["line_a"].pk)}
    missing = act(env["op"], path, body)
    assert missing.status_code == 409 and missing.json()["code"] == "cleaning_required"
    now = clock()
    assert clean(env, now - timedelta(minutes=5), now - timedelta(minutes=1)).status_code == 201
    ok = act(env["op"], path, body)
    assert ok.status_code == 201, ok.json()
    checks = ok.json()["snapshot"]["start_checks"]["sequence_rules"]
    assert checks[0]["code"] == "SEC-2" and checks[0]["satisfied"] is True
    run = ProductionRun.objects.get(pk=ok.json()["id"])
    assert "start_checks" in run.events.order_by("seq").first().payload


def test_cleaning_expires_and_rule_scope_by_line(env: dict[str, Any], clock: Clock) -> None:  # noqa: F811
    other = approved_recipe(env["a"], "REC-2")
    rule(
        env,
        "SEC-3",
        other["recipe"],
        "require_cleaning",
        source_recipe=env["recipe"],
        cleaning_valid_hours=1,
    )
    first = started(env)
    finish(env, first)
    now = clock()
    clean(env, now, now + timedelta(minutes=10))
    clock.advance(hours=3)
    order = order_for(env, other)
    expired = act(
        env["op"], f"production-orders/{order['id']}/start-run/", {"line": str(env["line_a"].pk)}
    )
    assert expired.status_code == 409 and expired.json()["code"] == "cleaning_required"
    # Con la regla desactivada y otra que solo aplica a la línea B, la línea A inicia.
    sec3 = services.SequenceRule.objects.get(code="SEC-3")
    deactivated = env["jefe"].post(
        f"/api/v1/sequence-rules/{sec3.pk}/deactivate/",
        {"reason": "Cambio de proceso"},
        format="json",
    )
    assert deactivated.status_code == 200
    line_b = ProductionLine.objects.create(
        plant=env["plant_a1"], area=env["area_a"], code="L2", name="Línea Dos"
    )
    assert (
        rule(
            env, "SEC-4", other["recipe"], "block", source_recipe=env["recipe"], line=line_b
        ).status_code
        == 201
    )
    started_ok = act(
        env["op"], f"production-orders/{order['id']}/start-run/", {"line": str(env["line_a"].pk)}
    )
    assert started_ok.status_code == 201, started_ok.json()


def test_rules_are_versioned_never_deleted(env: dict[str, Any]) -> None:
    other = approved_recipe(env["a"], "REC-2")
    first = rule(env, "SEC-5", other["recipe"], "block", source_recipe=env["recipe"]).json()
    second = rule(
        env, "sec-5", other["recipe"], "require_cleaning", source_recipe=env["recipe"]
    ).json()
    assert second["version_no"] == 2
    assert services.SequenceRule.objects.get(pk=first["id"]).is_active is False
    with pytest.raises(IntegrityError), transaction.atomic():
        services.SequenceRule.objects.filter(pk=second["id"]).delete()
    with pytest.raises(IntegrityError), transaction.atomic():
        services.SequenceRule.objects.filter(pk=second["id"]).update(action="block")
    denied = env["cal"].post(
        "/api/v1/sequence-rules/",
        {
            "company": str(env["a"].pk),
            "code": "X",
            "target_recipe": str(other["recipe"].pk),
            "action": "block",
            "source_recipe": str(env["recipe"].pk),
        },
        format="json",
    )
    assert denied.status_code == 403


def test_cleaning_record_is_insert_only(env: dict[str, Any], clock: Clock) -> None:  # noqa: F811
    now = clock()
    future = clean(env, now, now + timedelta(hours=1))
    assert future.status_code == 400
    ok = clean(env, now - timedelta(hours=1), now)
    assert ok.status_code == 201, ok.json()
    with pytest.raises(IntegrityError), transaction.atomic():
        CleaningRecord.objects.filter(pk=ok.json()["id"]).update(observation="cambio")


def test_quality_manager_can_pick_the_product_of_a_plan(env: dict[str, Any]) -> None:
    products = env["jefe"].get(f"/api/v1/catalog/products/?company={env['a'].pk}&is_active=true")
    assert products.status_code == 200
    assert products.json()["count"] > 0
    assert env["jefe"].get("/api/v1/plants/").json()["count"] > 0
