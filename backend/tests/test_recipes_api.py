"""Flujo completo de recetas por la API: borrador, revisión, rechazo, clon, aprobación y consulta."""

from typing import Any

import pytest

from apps.audit.models import AuditEvent
from apps.recipes.models import ApprovalDecision, RecipeVersion

from .recipes_support import (
    REASON,
    get,
    material,
    patch,
    post,
    put,
    recipe_type,
    rows,
    unit,
    users,
)
from .recipes_support import product as make_product

pytestmark = pytest.mark.django_db


@pytest.fixture
def ctx(org: dict[str, Any]) -> dict[str, Any]:
    clients = users(org)
    a = org["a"]
    kind = recipe_type(a, "MEZCLA")
    prod = make_product(a, "ALIM-01")
    mats = [material(a, code) for code in ("MAIZ", "SOYA", "PREMEZCLA")]
    return {**org, **clients, "kind": kind, "product": prod, "mats": mats}


def create_recipe(ctx: dict[str, Any], code: str = "REC-ALIM") -> dict[str, Any]:
    response = post(
        ctx["form"],
        "recipes/",
        {
            "company": str(ctx["a"].pk),
            "code": code,
            "name": "Alimento balanceado",
            "product": str(ctx["product"].pk),
            "recipe_type": str(ctx["kind"].pk),
        },
    )
    assert response.status_code == 201, response.json()
    return response.json()


def new_version(ctx: dict[str, Any], recipe_id: str, **extra: Any) -> dict[str, Any]:
    body = {"base_quantity": "1000", "base_uom": str(unit("kg").pk), "effective_from": "2027-01-01"}
    body.update(extra)
    response = post(ctx["form"], f"recipes/{recipe_id}/versions/", body)
    assert response.status_code == 201, response.json()
    return response.json()


def test_full_flow_reject_clone_approve(ctx: dict[str, Any]) -> None:
    maiz, soya, premix = ctx["mats"]
    recipe = create_recipe(ctx)
    draft = new_version(ctx, recipe["id"])
    assert draft["status"] == "draft" and draft["version_no"] == 1
    assert draft["capabilities"]["edit"] is True
    vid = draft["id"]

    # Suma incompleta: se guarda el borrador, pero no se envía.
    response = put(
        ctx["form"], f"recipe-versions/{vid}/components/", rows((maiz, "600"), (soya, "350"))
    )
    assert response.status_code == 200, response.json()
    assert {issue["code"] for issue in response.json()["issues"]} == {"sum_out_of_tolerance"}
    response = post(ctx["form"], f"recipe-versions/{vid}/submit/")
    assert response.status_code == 409 and response.json()["code"] == "sum_out_of_tolerance"

    response = put(
        ctx["form"],
        f"recipe-versions/{vid}/components/",
        rows((maiz, "600"), (soya, "350"), (premix, "50")),
    )
    body = response.json()
    assert body["total"] == "1000" and body["issues"] == []
    assert [line["percent"] for line in body["components"]] == ["60", "35", "5"]

    assert post(ctx["form"], f"recipe-versions/{vid}/submit/").status_code == 200
    # En revisión el contenido queda bloqueado.
    response = put(ctx["form"], f"recipe-versions/{vid}/components/", rows((maiz, "1000")))
    assert response.status_code == 409 and response.json()["code"] == "version_not_draft"

    # El rechazo exige motivo.
    assert post(ctx["appr"], f"recipe-versions/{vid}/reject/", {"reason": ""}).status_code == 400
    response = post(ctx["appr"], f"recipe-versions/{vid}/reject/", {"reason": REASON})
    assert response.status_code == 200 and response.json()["status"] == "rejected"

    # Corregir = clonar la rechazada en un borrador nuevo.
    response = post(
        ctx["form"], f"recipe-versions/{vid}/clone/", {"change_summary": "Corrige soya"}
    )
    assert response.status_code == 201, response.json()
    clone = response.json()
    assert clone["version_no"] == 2 and clone["cloned_from"]["id"] == vid
    assert len(clone["components"]) == 3
    put(
        ctx["form"],
        f"recipe-versions/{clone['id']}/components/",
        rows((maiz, "620"), (soya, "330"), (premix, "50")),
    )
    assert post(ctx["form"], f"recipe-versions/{clone['id']}/submit/").status_code == 200

    # Doble control: el formulador no aprueba (sin permiso) y el corporativo que no la editó sí.
    assert post(ctx["form"], f"recipe-versions/{clone['id']}/approve/").status_code == 403
    response = post(ctx["appr"], f"recipe-versions/{clone['id']}/approve/", {"comment": "Conforme"})
    assert response.status_code == 200, response.json()
    approved = response.json()
    assert approved["status"] == "approved"
    assert len(approved["content_hash"]) == 64 and approved["hash_schema"] == 1
    assert approved["policy"]["source"] == "snapshot"
    assert [d["decision"] for d in approved["decisions"]] == ["submit", "approve"]

    # Intentar editar la versión aprobada.
    for call in (
        put(ctx["corp"], f"recipe-versions/{clone['id']}/components/", rows((maiz, "1000"))),
        patch(ctx["corp"], f"recipe-versions/{clone['id']}/", {"base_quantity": "2000"}),
    ):
        assert call.status_code == 409 and call.json()["code"] == "version_not_draft"

    # Versión elegible por fecha.
    path = f"catalog/products/{ctx['product'].pk}/eligible-recipe-versions/"
    assert [v["id"] for v in get(ctx["sup"], path, date="2027-03-01").json()["results"]] == [
        clone["id"]
    ]
    assert get(ctx["sup"], path, date="2026-12-31").json()["results"] == []

    # Comparar con la rechazada.
    response = get(ctx["aud"], f"recipe-versions/{vid}/compare/", other=clone["id"])
    assert response.status_code == 200
    diff = response.json()
    assert diff["summary"]["lines"] == 2
    changed = {row["line_no"]: row["fields"] for row in diff["lines"] if row["change"] == "changed"}
    assert changed == {1: ["quantity"], 2: ["quantity"]}

    # Obsoletar exige motivo y solo cambia el estado.
    assert (
        post(ctx["appr"], f"recipe-versions/{clone['id']}/obsolete/", {"reason": "x"}).status_code
        == 400
    )
    response = post(ctx["appr"], f"recipe-versions/{clone['id']}/obsolete/", {"reason": REASON})
    assert response.status_code == 200
    assert response.json()["status"] == "obsolete"
    assert response.json()["content_hash"] == approved["content_hash"]
    assert get(ctx["sup"], path, date="2027-03-01").json()["results"] == []

    actions = set(AuditEvent.objects.values_list("action", flat=True))
    for name in (
        "recipes.recipe_created",
        "recipes.version_created",
        "recipes.components_replaced",
        "recipes.version_submitted",
        "recipes.version_rejected",
        "recipes.version_cloned",
        "recipes.version_approved",
        "recipes.version_obsoleted",
    ):
        assert name in actions, name
    assert ApprovalDecision.objects.filter(decision="reject").get().comment == REASON


def test_dual_control_blocks_author(ctx: dict[str, Any]) -> None:
    maiz, soya, _ = ctx["mats"]
    recipe = create_recipe(ctx)
    vid = new_version(ctx, recipe["id"])["id"]
    put(ctx["form"], f"recipe-versions/{vid}/components/", rows((maiz, "500"), (soya, "500")))
    # El administrador corporativo edita el borrador: pasa a ser autor.
    put(ctx["corp"], f"recipe-versions/{vid}/components/", rows((maiz, "600"), (soya, "400")))
    assert post(ctx["form"], f"recipe-versions/{vid}/submit/").status_code == 200
    response = post(ctx["corp"], f"recipe-versions/{vid}/approve/")
    assert response.status_code == 403 and response.json()["code"] == "dual_control"
    assert AuditEvent.objects.filter(action="recipes.denied", entity_id=vid).exists()
    # Sin doble control en la política de la empresa, el mismo autor aprueba.
    body = {"require_dual_control": False, "reason": REASON}
    assert patch(ctx["corp"], f"recipe-policies/{ctx['a'].pk}/", body).status_code == 200
    response = post(ctx["corp"], f"recipe-versions/{vid}/approve/")
    assert response.status_code == 200
    assert response.json()["policy"]["require_dual_control"] is False


def _approved_twin(ctx: dict[str, Any], source: str, start: str) -> dict[str, Any]:
    """Clona ``source`` con otra vigencia (fuera del hash), la envía y la aprueba."""
    clone = post(
        ctx["form"],
        f"recipe-versions/{source}/clone/",
        {"effective_from": start, "effective_to": None},
    )
    assert clone.status_code == 201, clone.json()
    vid = clone.json()["id"]
    assert post(ctx["form"], f"recipe-versions/{vid}/submit/").status_code == 200
    response = post(ctx["appr"], f"recipe-versions/{vid}/approve/")
    assert response.status_code == 200, response.json()
    return dict(response.json())


def test_dual_control_is_governance_not_content(ctx: dict[str, Any]) -> None:
    """Misma fórmula con control dual activo e inactivo: mismo hash; se conserva y audita."""
    maiz, soya, _ = ctx["mats"]
    recipe = create_recipe(ctx)
    vid = new_version(ctx, recipe["id"], effective_to="2027-03-31")["id"]
    put(ctx["form"], f"recipe-versions/{vid}/components/", rows((maiz, "500"), (soya, "500")))
    post(ctx["form"], f"recipe-versions/{vid}/submit/")
    first = post(ctx["appr"], f"recipe-versions/{vid}/approve/").json()
    assert first["policy"]["require_dual_control"] is True
    assert "require_dual_control" not in RecipeVersion.objects.get(pk=vid).policy_snapshot

    body = {"require_dual_control": False, "reason": REASON}
    assert patch(ctx["corp"], f"recipe-policies/{ctx['a'].pk}/", body).status_code == 200
    second = _approved_twin(ctx, vid, "2027-04-01")
    assert second["content_hash"] == first["content_hash"]
    assert second["policy"]["require_dual_control"] is False

    applied = dict(
        RecipeVersion.objects.filter(pk__in=[vid, second["id"]]).values_list(
            "id", "dual_control_applied"
        )
    )
    assert {str(k): v for k, v in applied.items()} == {vid: True, second["id"]: False}
    events = AuditEvent.objects.filter(action="recipes.version_approved")
    audited = {e.entity_id: e.details["dual_control"] for e in events}
    assert audited == {vid: True, second["id"]: False}
    # Cambiar la política después no toca lo aprobado.
    body["require_dual_control"] = True
    patch(ctx["corp"], f"recipe-policies/{ctx['a'].pk}/", body)
    detail = get(ctx["aud"], f"recipe-versions/{second['id']}/").json()
    assert detail["policy"]["require_dual_control"] is False
    assert detail["content_hash"] == first["content_hash"]


def test_productive_policy_changes_the_hash(ctx: dict[str, Any]) -> None:
    maiz, soya, _ = ctx["mats"]
    recipe = create_recipe(ctx)
    vid = new_version(ctx, recipe["id"], effective_to="2027-03-31")["id"]
    put(ctx["form"], f"recipe-versions/{vid}/components/", rows((maiz, "500"), (soya, "500")))
    post(ctx["form"], f"recipe-versions/{vid}/submit/")
    first = post(ctx["appr"], f"recipe-versions/{vid}/approve/").json()
    change = {"sum_tolerance_percent": "0.5"}
    assert patch(ctx["corp"], f"recipe-types/{ctx['kind'].pk}/", change).status_code == 200
    second = _approved_twin(ctx, vid, "2027-04-01")
    assert second["policy"]["sum_tolerance_percent"] == "0.500000"
    assert second["content_hash"] != first["content_hash"]


def test_return_to_draft_is_not_final(ctx: dict[str, Any]) -> None:
    maiz, soya, _ = ctx["mats"]
    recipe = create_recipe(ctx)
    vid = new_version(ctx, recipe["id"])["id"]
    path = f"recipe-versions/{vid}"
    put(ctx["form"], f"{path}/components/", rows((maiz, "500"), (soya, "500")))
    assert post(ctx["form"], f"{path}/submit/").status_code == 200
    detail = get(ctx["appr"], f"{path}/").json()
    assert detail["capabilities"]["return"] is True
    # Motivo obligatorio; el formulador no devuelve (no tiene recipes.approve).
    response = post(ctx["appr"], f"{path}/return/", {"reason": ""})
    assert response.status_code == 400 and "reason" in response.json()["fields"]
    assert post(ctx["form"], f"{path}/return/", {"reason": REASON}).status_code == 403
    response = post(ctx["appr"], f"{path}/return/", {"reason": REASON})
    assert response.status_code == 200, response.json()
    body = response.json()
    assert body["status"] == "draft" and body["version_no"] == 1 and body["content_hash"] == ""
    assert [d["decision"] for d in body["decisions"]] == ["submit", "return"]
    decision = ApprovalDecision.objects.get(version_id=vid, decision="return")
    assert decision.comment == REASON
    event = AuditEvent.objects.get(action="recipes.version_returned", entity_id=vid)
    assert event.details["reason"] == REASON
    # Vuelve a editarse, enviarse y aprobarse con el mismo número.
    assert (
        put(ctx["form"], f"{path}/components/", rows((maiz, "600"), (soya, "400"))).status_code
        == 200
    )
    assert post(ctx["form"], f"{path}/submit/").status_code == 200
    response = post(ctx["appr"], f"{path}/approve/")
    assert response.status_code == 200 and response.json()["version_no"] == 1
    # Solo desde «en revisión».
    response = post(ctx["appr"], f"{path}/return/", {"reason": REASON})
    assert response.status_code == 409 and response.json()["code"] == "invalid_transition"


def test_rejected_stays_final_and_is_cloned(ctx: dict[str, Any]) -> None:
    maiz, soya, _ = ctx["mats"]
    recipe = create_recipe(ctx)
    vid = new_version(ctx, recipe["id"])["id"]
    put(ctx["form"], f"recipe-versions/{vid}/components/", rows((maiz, "500"), (soya, "500")))
    post(ctx["form"], f"recipe-versions/{vid}/submit/")
    post(ctx["appr"], f"recipe-versions/{vid}/reject/", {"reason": REASON})
    for action in ("return", "submit"):
        response = post(ctx["appr"], f"recipe-versions/{vid}/{action}/", {"reason": REASON})
        assert response.status_code in (403, 409), action
    assert RecipeVersion.objects.get(pk=vid).status == "rejected"
    response = post(ctx["form"], f"recipe-versions/{vid}/clone/", {})
    assert response.status_code == 201 and response.json()["status"] == "draft"


def test_dual_control_also_blocks_return(ctx: dict[str, Any]) -> None:
    maiz, soya, _ = ctx["mats"]
    recipe = create_recipe(ctx)
    vid = new_version(ctx, recipe["id"])["id"]
    put(ctx["corp"], f"recipe-versions/{vid}/components/", rows((maiz, "500"), (soya, "500")))
    post(ctx["form"], f"recipe-versions/{vid}/submit/")
    response = post(ctx["corp"], f"recipe-versions/{vid}/return/", {"reason": REASON})
    assert response.status_code == 403 and response.json()["code"] == "dual_control"


def test_company_policy(ctx: dict[str, Any]) -> None:
    path = f"recipe-policies/{ctx['a'].pk}/"
    # Sin registro: valor por defecto, control dual activo.
    body = get(ctx["form"], path).json()
    assert body["require_dual_control"] is True and body["is_default"] is True
    assert body["capabilities"]["edit"] is False
    assert get(ctx["corp"], path).json()["capabilities"]["edit"] is True
    # Solo el corporativo con recipes.manage_policy; con motivo; auditado.
    change = {"require_dual_control": False, "reason": REASON}
    assert patch(ctx["form"], path, change).status_code == 403
    assert patch(ctx["appr"], path, change).status_code == 403
    assert AuditEvent.objects.filter(action="recipes.denied", entity_type="recipe_policy").exists()
    response = patch(ctx["corp"], path, {"require_dual_control": False, "reason": ""})
    assert response.status_code == 400
    response = patch(ctx["corp"], path, {"require_dual_control": "no", "reason": REASON})
    assert response.status_code == 400
    response = patch(ctx["corp"], path, change)
    assert response.status_code == 200 and response.json()["is_default"] is False
    event = AuditEvent.objects.get(action="recipes.policy_updated")
    assert event.details["reason"] == REASON and event.company_id == ctx["a"].pk
    assert get(ctx["form"], path).json()["require_dual_control"] is False
    # Otra empresa: inexistente. Planta: la consulta pero no la cambia.
    assert get(ctx["b"], path).status_code == 404
    assert get(ctx["sup"], path).status_code == 200
    assert patch(ctx["sup"], path, change).status_code == 403
    # El tipo ya no tiene control dual propio.
    response = patch(ctx["corp"], f"recipe-types/{ctx['kind'].pk}/", {"require_dual_control": True})
    assert response.status_code == 400


def test_effective_overlap_is_rejected(ctx: dict[str, Any]) -> None:
    maiz, soya, _ = ctx["mats"]
    recipe = create_recipe(ctx)
    ids = []
    for start in ("2027-01-01", "2027-06-01"):
        vid = new_version(ctx, recipe["id"], effective_from=start)["id"]
        put(ctx["form"], f"recipe-versions/{vid}/components/", rows((maiz, "500"), (soya, "500")))
        assert post(ctx["form"], f"recipe-versions/{vid}/submit/").status_code == 200
        ids.append(vid)
    assert post(ctx["appr"], f"recipe-versions/{ids[0]}/approve/").status_code == 200
    response = post(ctx["appr"], f"recipe-versions/{ids[1]}/approve/")
    assert response.status_code == 409 and response.json()["code"] == "effective_overlap"
    assert RecipeVersion.objects.get(pk=ids[1]).status == "in_review"
    # Tras obsoletar la anterior, la nueva se aprueba.
    post(ctx["appr"], f"recipe-versions/{ids[0]}/obsolete/", {"reason": REASON})
    assert post(ctx["appr"], f"recipe-versions/{ids[1]}/approve/").status_code == 200


def test_closed_ranges_do_not_overlap(ctx: dict[str, Any]) -> None:
    maiz, soya, _ = ctx["mats"]
    recipe = create_recipe(ctx)
    for start, end in (("2027-01-01", "2027-05-31"), ("2027-06-01", None)):
        vid = new_version(ctx, recipe["id"], effective_from=start, effective_to=end)["id"]
        put(ctx["form"], f"recipe-versions/{vid}/components/", rows((maiz, "500"), (soya, "500")))
        post(ctx["form"], f"recipe-versions/{vid}/submit/")
        assert post(ctx["appr"], f"recipe-versions/{vid}/approve/").status_code == 200
    path = f"catalog/products/{ctx['product'].pk}/eligible-recipe-versions/"
    first = get(ctx["sup"], path, date="2027-05-31").json()["results"]
    second = get(ctx["sup"], path, date="2027-06-01").json()["results"]
    assert [v["version_no"] for v in first] == [1] and [v["version_no"] for v in second] == [2]


def test_invalid_transitions(ctx: dict[str, Any]) -> None:
    recipe = create_recipe(ctx)
    vid = new_version(ctx, recipe["id"])["id"]
    for path in ("approve", "reject", "obsolete"):
        body = {"reason": REASON} if path != "approve" else {}
        response = post(ctx["corp"], f"recipe-versions/{vid}/{path}/", body)
        assert response.status_code == 409, path
        assert response.json()["code"] == "invalid_transition"
    response = post(ctx["form"], f"recipe-versions/{vid}/submit/")
    assert response.status_code == 409 and response.json()["code"] == "no_components"


def test_repeated_materials_follow_policy(ctx: dict[str, Any]) -> None:
    maiz, soya, _ = ctx["mats"]
    recipe = create_recipe(ctx)
    vid = new_version(ctx, recipe["id"])["id"]
    body = rows((maiz, "300"), (soya, "400"), (maiz, "300"))
    body["components"][2]["phase"] = "FINAL"
    response = put(ctx["form"], f"recipe-versions/{vid}/components/", body)
    assert response.status_code == 409 and response.json()["code"] == "repeated_material"
    patch(ctx["corp"], f"recipe-types/{ctx['kind'].pk}/", {"allow_repeated_materials": True})
    assert put(ctx["form"], f"recipe-versions/{vid}/components/", body).status_code == 200
    # Dos líneas que no se distinguen se rechazan siempre.
    body["components"][2]["phase"] = ""
    body["components"][2]["sequence"] = 1
    response = put(ctx["form"], f"recipe-versions/{vid}/components/", body)
    assert response.status_code == 409 and response.json()["code"] == "indistinguishable_lines"


def test_line_rules(ctx: dict[str, Any]) -> None:
    maiz, soya, _ = ctx["mats"]
    recipe = create_recipe(ctx)
    vid = new_version(ctx, recipe["id"])["id"]
    path = f"recipe-versions/{vid}/components/"
    body = rows((maiz, "500"), (soya, "500"))
    body["components"][0]["uom"] = str(unit("L").pk)
    response = put(ctx["form"], path, body)
    assert response.status_code == 409 and response.json()["code"] == "uom_not_convertible"
    body = rows((maiz, "500"), (soya, "500"), tolerance_mode="percentage", upper_tolerance="150")
    response = put(ctx["form"], path, body)
    assert response.status_code == 409 and response.json()["code"] == "invalid_tolerance"
    body = rows((maiz, "500"), (soya, "500"), is_balance=True)
    response = put(ctx["form"], path, body)
    assert response.status_code == 409 and response.json()["code"] == "multiple_balance_lines"
    body = rows((maiz, "500"), (soya, True))
    assert put(ctx["form"], path, body).status_code == 400  # ni booleanos ni float
    body = rows((maiz, "500.0000001"), (soya, "500"))
    assert put(ctx["form"], path, body).status_code == 400  # más de 6 decimales
    body = rows((maiz, "500"), (soya, "500"))
    body["components"][0]["source_attributes"] = "x"
    assert put(ctx["form"], path, body).status_code == 400  # campo no reconocido
    maiz.is_active = False
    maiz.save()
    response = put(ctx["form"], path, rows((maiz, "500"), (soya, "500")))
    assert response.status_code == 409 and response.json()["code"] == "inactive_material"
    # Nada de lo anterior quedó guardado.
    assert get(ctx["form"], f"recipe-versions/{vid}/").json()["components"] == []


def test_parameters_and_validation(ctx: dict[str, Any]) -> None:
    recipe = create_recipe(ctx)
    vid = new_version(ctx, recipe["id"])["id"]
    path = f"recipe-versions/{vid}/parameters/"
    good = {
        "code": "T-MEZCLA",
        "name": "Tiempo de mezcla",
        "target": "180",
        "min_value": "150",
        "max_value": "240",
    }
    response = put(ctx["form"], path, {"parameters": [good]})
    assert response.status_code == 200
    assert response.json()["parameters"][0]["target"] == "180"
    bad = {**good, "target": "300"}
    assert put(ctx["form"], path, {"parameters": [bad]}).status_code == 400
    dup = {**good, "code": "t-mezcla"}
    response = put(ctx["form"], path, {"parameters": [good, dup]})
    assert response.status_code == 409 and response.json()["code"] == "duplicate_code"
    response = get(ctx["form"], f"recipe-versions/{vid}/validate/")
    assert response.json() == {
        "valid": False,
        "issues": [
            {
                "code": "no_components",
                "message": "La versión no tiene componentes.",
                "line_no": None,
            }
        ],
    }


def test_attachments(ctx: dict[str, Any]) -> None:
    from django.core.files.uploadedfile import SimpleUploadedFile

    recipe = create_recipe(ctx)
    vid = new_version(ctx, recipe["id"])["id"]
    url = f"/api/v1/recipe-versions/{vid}/attachments/"
    pdf = SimpleUploadedFile("ficha.pdf", b"%PDF-1.4 contenido de prueba", "application/pdf")
    response = ctx["form"].post(
        url, {"file": pdf, "document_type": "specification", "is_binding": "true"}
    )
    assert response.status_code == 201, response.json()
    item = response.json()
    assert item["is_binding"] is True and len(item["sha256"]) == 64
    fake = SimpleUploadedFile("falso.pdf", b"MZ ejecutable", "application/pdf")
    response = ctx["form"].post(url, {"file": fake, "document_type": "other"})
    assert response.status_code == 400
    exe = SimpleUploadedFile("script.exe", b"MZ", "application/octet-stream")
    assert ctx["form"].post(url, {"file": exe, "document_type": "other"}).status_code == 400
    download = ctx["aud"].get(f"/api/v1/recipe-attachments/{item['id']}/download/")
    assert download.status_code == 200
    assert download["X-Content-Type-Options"] == "nosniff"
    assert download["Content-Disposition"].startswith("attachment;")
    assert download.content == b"%PDF-1.4 contenido de prueba"
    assert ctx["form"].delete(f"/api/v1/recipe-attachments/{item['id']}/").status_code == 204


def test_scale_endpoint(ctx: dict[str, Any]) -> None:
    maiz, soya, premix = ctx["mats"]
    recipe = create_recipe(ctx)
    vid = new_version(ctx, recipe["id"])["id"]
    put(
        ctx["form"],
        f"recipe-versions/{vid}/components/",
        rows((maiz, "600"), (soya, "350"), (premix, "50")),
    )
    response = get(ctx["form"], f"recipe-versions/{vid}/scale/", quantity="4000")
    assert response.status_code == 200, response.json()
    body = response.json()
    assert body["factor"] == "4"
    assert [line["quantity"] for line in body["lines"]] == ["2400", "1400", "200"]
    assert body["total"] == "4000" and body["residual"] == "0"
    response = get(
        ctx["form"], f"recipe-versions/{vid}/scale/", quantity="4", uom=str(unit("t").pk)
    )
    assert response.json()["quantity"] == "4000"
    assert get(ctx["form"], f"recipe-versions/{vid}/scale/", quantity="-1").status_code == 400
    assert (
        get(
            ctx["form"], f"recipe-versions/{vid}/scale/", quantity="1", uom=str(unit("L").pk)
        ).status_code
        == 400
    )
