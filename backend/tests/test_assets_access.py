"""Autorización, aislamiento entre plantas y empresas, y auditoría de recursos industriales."""

from typing import Any

import pytest
from rest_framework.test import APIClient

from apps.assets.models import PlantConfigurationVersion
from apps.audit.models import AuditEvent
from apps.organization.models import Area

from .assets_support import (
    BASE,
    ENGINEER,
    REASON,
    associate,
    capability,
    device,
    equipment,
    get,
    kind,
    node,
    patch,
    post,
    put,
    seed_roles,
    signal,
)
from .conftest import client_for, make_role, make_user

pytestmark = pytest.mark.django_db

ROLES = {
    "corp": "Administrador corporativo",
    "eng": ENGINEER,
    "admin": "Administrador de planta",
    "sup": "Supervisor",
    "cal": "Calidad",
    "op": "Operario",
    "aud": "Auditor",
}


@pytest.fixture
def ctx(org: dict[str, Any]) -> dict[str, Any]:
    seed_roles()
    a, plant = org["a"], org["plant_a1"]
    clients = {
        key: client_for(
            make_user(f"u.{key}", role, access=((a, None if key == "corp" else plant),))
        )
        for key, role in ROLES.items()
    }
    mixer = kind(a)
    flag = capability(mixer, "F", data_type="boolean")
    item = equipment(org["area_a"], mixer, "MZ-1", lifecycle_status="active")
    edge = node(plant)
    dev = device(plant, edge_node=edge, lifecycle_status="active")
    link = associate(item, dev)
    sig = signal(item, device_definition=dev)
    return {
        **org,
        **clients,
        "type": mixer,
        "cap": flag,
        "eq": item,
        "node": edge,
        "dev": dev,
        "link": link,
        "sig": sig,
        "conf": f"plants/{plant.pk}/configuration",
    }


def test_anonymous_gets_401(ctx: dict[str, Any]) -> None:
    anonymous = APIClient()
    for path in (
        "equipment-types/",
        "equipment/",
        f"equipment/{ctx['eq'].pk}/",
        "edge-nodes/",
        "device-definitions/",
        "logical-signals/",
        "state-definitions/",
        f"{ctx['conf']}/draft/",
        f"plants/{ctx['plant_a1'].pk}/diagnostics/",
    ):
        assert get(anonymous, path).status_code == 401, path
    assert post(anonymous, f"{ctx['conf']}/publish/").status_code == 401


# Operación → roles que la pueden ejecutar (SPRINT-04 §8). El resto recibe 403.
ALLOWED = {
    "view": {"corp", "eng", "admin", "sup", "cal", "op", "aud"},
    "types": {"corp"},
    "equipment": {"corp", "eng", "admin"},
    "devices": {"corp", "eng"},
    "signals": {"corp", "eng"},
    "validate": {"corp", "eng", "admin"},
    "publish": {"corp", "eng"},
    "history": {"corp", "eng", "admin", "aud"},
    "diagnostics": {"corp", "eng"},
}


@pytest.mark.parametrize("role", list(ROLES))
def test_role_matrix(ctx: dict[str, Any], role: str) -> None:
    client, name = ctx[role], {"name": f"Cambio {role}"}
    plant = str(ctx["plant_a1"].pk)
    calls = {
        "view": [
            get(client, "equipment/"),
            get(client, "equipment/tree/", plant=plant),
            get(client, f"device-definitions/{ctx['dev'].pk}/"),
            get(client, f"{ctx['conf']}/draft/"),
            get(client, "state-definitions/"),
        ],
        "types": [
            patch(client, f"equipment-types/{ctx['type'].pk}/", name),
            patch(client, f"type-capabilities/{ctx['cap'].pk}/", name),
            post(
                client,
                f"equipment-types/{ctx['type'].pk}/capabilities/",
                {"code": f"C{role}", "name": "C", "data_type": "text"},
            ),
        ],
        "equipment": [
            patch(client, f"equipment/{ctx['eq'].pk}/", name),
            put(client, f"equipment/{ctx['eq'].pk}/capabilities/", {"values": []}),
        ],
        "devices": [
            patch(client, f"edge-nodes/{ctx['node'].pk}/", name),
            patch(client, f"device-definitions/{ctx['dev'].pk}/", name),
            patch(client, f"equipment-device-associations/{ctx['link'].pk}/", {"role": "primary"}),
        ],
        "signals": [patch(client, f"logical-signals/{ctx['sig'].pk}/", name)],
        "validate": [
            post(client, f"{ctx['conf']}/validate/"),
            post(client, f"device-definitions/{ctx['dev'].pk}/validate-config/"),
        ],
        "publish": [post(client, f"{ctx['conf']}/publish/", {"change_summary": "Publicación QA"})],
        "history": [
            get(client, f"{ctx['conf']}/versions/"),
            get(client, f"equipment/{ctx['eq'].pk}/history/"),
            get(client, f"equipment-types/{ctx['type'].pk}/history/"),
        ],
        "diagnostics": [get(client, f"plants/{plant}/diagnostics/")],
    }
    for operation, responses in calls.items():
        for index, response in enumerate(responses):
            expected = role in ALLOWED[operation]
            assert (response.status_code in (200, 201)) is expected, (
                operation,
                index,
                response.status_code,
                response.content,
            )
            if not expected:
                assert response.status_code == 403, (operation, index)


@pytest.mark.parametrize("role", list(ROLES))
def test_who_can_retire_a_draft(ctx: dict[str, Any], role: str) -> None:
    draft = equipment(ctx["area_a"], ctx["type"], "BORRADOR")
    path = f"equipment/{draft.pk}/transition/"
    response = post(ctx[role], path, {"target_status": "retired", "reason": REASON})
    draft.refresh_from_db()
    if role in ALLOWED["equipment"]:
        assert response.status_code == 200 and draft.lifecycle_status == "retired"
        return
    assert response.status_code == 403 and draft.lifecycle_status == "draft"
    event = AuditEvent.objects.get(action="assets.denied")
    assert event.details["operation"] == "transition" and event.plant_id == ctx["plant_a1"].pk


def test_draft_of_another_plant_is_not_found(ctx: dict[str, Any]) -> None:
    area = Area.objects.create(plant=ctx["plant_a2"], code="PROD", name="Producción 2")
    other = equipment(area, ctx["type"], "AJENO")
    path = f"equipment/{other.pk}/transition/"
    response = post(ctx["eng"], path, {"target_status": "retired", "reason": REASON})
    other.refresh_from_db()
    assert response.status_code == 404 and other.lifecycle_status == "draft"


def test_denied_writes_are_audited(ctx: dict[str, Any]) -> None:
    patch(ctx["op"], f"equipment/{ctx['eq'].pk}/", {"name": "X"})
    post(ctx["aud"], f"{ctx['conf']}/publish/", {"change_summary": "Publicación QA"})
    get(ctx["op"], f"plants/{ctx['plant_a1'].pk}/diagnostics/")
    events = list(AuditEvent.objects.filter(action="assets.denied").order_by("id"))
    assert [(e.username, e.details["operation"], e.outcome) for e in events] == [
        ("u.op", "update", "denied"),
        ("u.aud", "publish", "denied"),
        ("u.op", "diagnostics", "denied"),
    ]
    assert all(e.plant_id == ctx["plant_a1"].pk and e.correlation_id for e in events)


def test_user_without_assets_permission(ctx: dict[str, Any]) -> None:
    make_role("solo-org", "organization.view_plant", name="Solo estructura")
    client = client_for(make_user("sin", "Solo estructura", access=((ctx["a"], ctx["plant_a1"]),)))
    for path in ("equipment/", "equipment-types/", f"{ctx['conf']}/draft/"):
        assert get(client, path).status_code == 403
    nobody = client_for(make_user("nadie"))
    assert get(nobody, "equipment/").status_code == 403


def test_isolation_between_plants_and_companies(ctx: dict[str, Any]) -> None:
    area_2 = Area.objects.create(plant=ctx["plant_a2"], code="P", name="P")
    sibling = equipment(area_2, kind(ctx["a"], "SOLO-P2", is_active=True), "OTRA")
    foreign = equipment(ctx["area_b"], kind(ctx["b"]), "AJENO")
    root = client_for(make_user("root", superuser=True))
    published = post(
        root,
        f"plants/{ctx['plant_b'].pk}/configuration/publish/",
        {"change_summary": "Versión de otra empresa"},
    ).json()
    records = {}
    for item in (sibling, foreign):
        edge = node(item.plant, "EX")
        dev = device(item.plant, "DX", edge_node=edge)
        link = associate(item, dev)
        sig = signal(item, "SX")
        records[item] = (edge, dev, link, sig)
    for key in ("eng", "op", "aud"):
        client = ctx[key]
        for item, (edge, dev, link, sig) in records.items():
            for path in (
                f"equipment/{item.pk}/",
                f"equipment/{item.pk}/history/",
                f"equipment/{item.pk}/capabilities/",
                f"equipment/{item.pk}/devices/",
                f"equipment/{item.pk}/signals/",
                f"edge-nodes/{edge.pk}/",
                f"device-definitions/{dev.pk}/history/",
                f"equipment-device-associations/{link.pk}/",
                f"logical-signals/{sig.pk}/state-mappings/",
                f"plants/{item.plant_id}/configuration/draft/",
                f"plants/{item.plant_id}/configuration/versions/",
                f"plants/{item.plant_id}/diagnostics/",
                f"configuration-versions/{published['id']}/",
            ):
                assert get(client, path).status_code == 404, (key, path)
            assert get(client, "equipment/tree/", plant=str(item.plant_id)).status_code == 404
            # El filtro por una planta ajena devuelve una lista vacía, sin revelar que existe.
            assert get(client, "equipment/", plant=str(item.plant_id)).json()["count"] == 0
        for path in ("edge-nodes/", "device-definitions/", "logical-signals/"):
            assert get(client, path).json()["count"] == 1
    # Escrituras sobre recursos ajenos: 404, no 403.
    assert patch(ctx["eng"], f"equipment/{sibling.pk}/", {"name": "X"}).status_code == 404
    assert (
        post(ctx["eng"], f"plants/{ctx['plant_a2'].pk}/configuration/publish/").status_code == 404
    )
    for pk in ("no-uuid", "00000000-0000-0000-0000-000000000000"):
        assert get(ctx["eng"], f"equipment/{pk}/").status_code == 404
        assert get(ctx["eng"], f"plants/{pk}/diagnostics/").status_code == 404
    # El corporativo de A ve las dos plantas, pero nada de B.
    assert get(ctx["corp"], "equipment/").json()["count"] == 2
    assert get(ctx["corp"], f"equipment/{foreign.pk}/").status_code == 404
    assert PlantConfigurationVersion.objects.count() == 1


def test_types_visible_by_scope(ctx: dict[str, Any]) -> None:
    kind(ctx["a"], "SIN-USO")
    kind(ctx["a"], "INACTIVO", is_active=False)
    kind(ctx["b"], "AJENO")

    def seen(key: str) -> set[str]:
        return {r["code"] for r in get(ctx[key], "equipment-types/").json()["results"]}

    assert seen("corp") == {"MEZ", "SIN-USO", "INACTIVO"}
    assert seen("eng") == seen("admin") == {"MEZ", "SIN-USO"}
    assert seen("op") == {"MEZ"}


def test_plant_scope_never_manages_types(ctx: dict[str, Any]) -> None:
    """Los tipos son de la empresa: una asignación de planta no los administra."""
    make_role(
        "tipos-planta", "assets.view_resources", "assets.manage_equipment_types", name="Tipos"
    )
    client = client_for(make_user("tp", "Tipos", access=((ctx["a"], ctx["plant_a1"]),)))
    body = {"company": str(ctx["a"].pk), "code": "N", "name": "N"}
    assert post(client, "equipment-types/", body).status_code in (400, 403)
    assert patch(client, f"equipment-types/{ctx['type'].pk}/", {"name": "X"}).status_code == 403


def test_events_have_scope_actor_and_correlation(ctx: dict[str, Any]) -> None:
    response = ctx["eng"].patch(
        f"{BASE}/equipment/{ctx['eq'].pk}/",
        {"criticality": "critical"},
        format="json",
    )
    assert response.status_code == 200
    event = AuditEvent.objects.get(action="assets.equipment_updated")
    assert event.username == "u.eng"
    assert (event.company_id, event.plant_id) == (ctx["a"].pk, ctx["plant_a1"].pk)
    assert event.changes == {"criticality": {"before": "medium", "after": "critical"}}
    assert event.correlation_id == response["X-Request-ID"]
    # Guardar sin cambios no genera eventos.
    patch(ctx["eng"], f"equipment/{ctx['eq'].pk}/", {"criticality": "critical"})
    assert AuditEvent.objects.filter(action="assets.equipment_updated").count() == 1
    post(
        ctx["eng"],
        f"equipment/{ctx['eq'].pk}/transition/",
        {"target_status": "out_of_service", "reason": REASON},
    )
    moved = AuditEvent.objects.get(action="assets.equipment_transitioned")
    assert moved.details["reason"] == REASON
    assert (moved.details["from_status"], moved.details["to_status"]) == (
        "active",
        "out_of_service",
    )


def test_me_exposes_capabilities(ctx: dict[str, Any]) -> None:
    body = ctx["op"].get("/api/v1/auth/me/").json()
    caps = (body.get("user") or body)["capabilities"]
    assert caps["view_resources"] and not caps["manage_equipment"]
    assert not caps["publish_configuration"]
