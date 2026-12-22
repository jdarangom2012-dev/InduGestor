"""Autorización, aislamiento entre empresas y alcance de planta en recetas."""

from typing import Any

import pytest
from rest_framework.test import APIClient

from apps.audit.models import AuditEvent
from apps.recipes.models import RecipeVersion

from .conftest import client_for, make_role, make_user
from .recipes_support import (
    REASON,
    get,
    line,
    material,
    patch,
    post,
    put,
    recipe,
    rows,
    users,
    version,
)
from .test_recipes_integrity import approve_raw

pytestmark = pytest.mark.django_db


@pytest.fixture
def ctx(org: dict[str, Any]) -> dict[str, Any]:
    clients = users(org)
    a = org["a"]
    item = recipe(a, "REC-A")
    mats = [material(a, "MA"), material(a, "MB")]
    draft = version(item, 1)
    line(draft, 1, mats[0], "500")
    line(draft, 2, mats[1], "500")
    published = version(item, 2)
    line(published, 1, mats[0], "1000")
    approve_raw(published, make_user("aprobador.raw"))
    foreign = recipe(org["b"], "REC-B")
    foreign_version = version(foreign, 1)
    return {
        **org,
        **clients,
        "company_b": org["b"],
        "recipe": item,
        "mats": mats,
        "draft": draft,
        "published": published,
        "foreign": foreign,
        "foreign_version": foreign_version,
    }


def test_anonymous_gets_401(ctx: dict[str, Any]) -> None:
    anonymous = APIClient()
    for path in (
        "recipe-types/",
        "recipes/",
        f"recipes/{ctx['recipe'].pk}/",
        "recipe-versions/",
        f"recipe-versions/{ctx['draft'].pk}/",
        f"recipe-versions/{ctx['draft'].pk}/scale/?quantity=1",
        f"catalog/products/{ctx['recipe'].product_id}/eligible-recipe-versions/",
    ):
        assert anonymous.get(f"/api/v1/{path}").status_code == 401, path
    assert post(anonymous, f"recipe-versions/{ctx['draft'].pk}/submit/").status_code == 401


# Operación → roles que la pueden ejecutar. El resto recibe 403 (o 404 si no ve la versión).
ALLOWED = {
    "view": {"corp", "form", "form2", "appr", "aud", "sup"},
    "create": {"corp", "form", "form2"},
    "edit": {"corp", "form", "form2"},
    "types": {"corp"},
    "obsolete": {"corp", "appr"},
    "compare": {"corp", "form", "form2", "appr", "aud"},
}


@pytest.mark.parametrize("role", ["corp", "form", "appr", "aud", "sup", "op"])
def test_role_matrix(ctx: dict[str, Any], role: str) -> None:
    client = ctx[role]
    draft, published = ctx["draft"].pk, ctx["published"].pk
    can_view = role in ALLOWED["view"]
    sees_drafts = can_view and role != "sup"

    response = get(client, f"recipe-versions/{published}/")
    assert response.status_code == (200 if can_view else 403), role
    response = get(client, f"recipe-versions/{draft}/")
    assert response.status_code == (200 if sees_drafts else 404 if can_view else 403), role
    if not can_view:
        return

    expected = 200 if role in ALLOWED["edit"] else 403
    body = rows((ctx["mats"][0], "400"), (ctx["mats"][1], "600"))
    assert put(client, f"recipe-versions/{draft}/components/", body).status_code == (
        expected if sees_drafts else 404
    )
    expected = 201 if role in ALLOWED["create"] else 403
    assert (
        post(
            client, f"recipe-versions/{published}/clone/", {"effective_from": "2040-01-01"}
        ).status_code
        == expected
    )
    expected = 200 if role in ALLOWED["types"] else 403
    assert (
        patch(
            client, f"recipe-types/{ctx['recipe'].recipe_type_id}/", {"name": "Cambio"}
        ).status_code
        == expected
    )
    expected = 200 if role in ALLOWED["compare"] else 403
    other = draft if sees_drafts else published
    assert get(client, f"recipe-versions/{published}/compare/", other=other).status_code == expected
    expected = 200 if role in ALLOWED["obsolete"] else 403
    assert (
        post(client, f"recipe-versions/{published}/obsolete/", {"reason": REASON}).status_code
        == expected
    )


def test_denials_are_audited(ctx: dict[str, Any]) -> None:
    response = post(
        ctx["aud"], f"recipe-versions/{ctx['published'].pk}/obsolete/", {"reason": REASON}
    )
    assert response.status_code == 403
    event = AuditEvent.objects.get(action="recipes.denied")
    assert event.entity_id == str(ctx["published"].pk)
    assert event.company_id == ctx["a"].pk
    assert event.details["operation"] == "obsolete"


def test_other_company_is_invisible(ctx: dict[str, Any]) -> None:
    client = ctx["corp"]
    assert get(client, f"recipes/{ctx['foreign'].pk}/").status_code == 404
    assert get(client, f"recipe-versions/{ctx['foreign_version'].pk}/").status_code == 404
    assert post(client, f"recipe-versions/{ctx['foreign_version'].pk}/submit/").status_code == 404
    codes = {item["code"] for item in get(client, "recipes/").json()["results"]}
    assert codes == {"REC-A"}
    # Referencias ajenas en el cuerpo: 400 neutral.
    foreign_material = material(ctx["company_b"], "AJENO")
    body = rows((foreign_material, "1000"))
    response = put(client, f"recipe-versions/{ctx['draft'].pk}/components/", body)
    assert response.status_code == 400
    assert response.json()["fields"]["components"] == ["No existe o no tienes acceso."]
    response = post(
        client,
        "recipes/",
        {
            "company": str(ctx["a"].pk),
            "code": "MIXTA",
            "name": "Mixta",
            "product": str(ctx["foreign"].product_id),
            "recipe_type": str(ctx["recipe"].recipe_type_id),
        },
    )
    assert response.status_code == 400 and "product" in response.json()["fields"]
    # Comparar con una versión de otra empresa: no existe.
    response = get(
        client, f"recipe-versions/{ctx['published'].pk}/compare/", other=ctx["foreign_version"].pk
    )
    assert response.status_code == 404


def test_plant_scope_sees_only_published_and_active(ctx: dict[str, Any]) -> None:
    client = ctx["sup"]
    statuses = {item["status"] for item in get(client, "recipe-versions/").json()["results"]}
    assert statuses == {"approved"}
    recipe_versions = get(client, f"recipes/{ctx['recipe'].pk}/versions/").json()
    assert [item["version_no"] for item in recipe_versions["results"]] == [2]
    ctx["recipe"].is_active = False
    ctx["recipe"].save()
    assert get(client, f"recipes/{ctx['recipe'].pk}/").status_code == 404
    assert get(ctx["corp"], f"recipes/{ctx['recipe'].pk}/").status_code == 200


def test_plant_assignment_cannot_write(ctx: dict[str, Any]) -> None:
    """Con alcance de planta los permisos de escritura no tienen efecto aunque el rol los tenga."""
    role = make_role(
        "rec-all", "recipes.view", "recipes.create", "recipes.edit_draft", "recipes.approve"
    )
    user = make_user("planta.total")
    from .conftest import assign

    assign(user, role.group.name, ctx["a"], ctx["plant_a1"])  # type: ignore[attr-defined]
    client = client_for(user)
    published = ctx["published"].pk
    assert get(client, f"recipe-versions/{published}/").status_code == 200
    response = post(client, f"recipe-versions/{published}/clone/", {"effective_from": "2040-01-01"})
    assert response.status_code == 403
    me = client.get("/api/v1/auth/me/").json()
    assert me["capabilities"]["view_recipes"] is True
    assert me["capabilities"]["create_recipes"] is False


def test_capabilities_in_me(ctx: dict[str, Any]) -> None:
    caps = ctx["form"].get("/api/v1/auth/me/").json()["capabilities"]
    assert caps["view_recipes"] and caps["create_recipes"] and caps["submit_recipes"]
    assert not caps["approve_recipes"] and not caps["manage_recipe_types"]
    caps = ctx["appr"].get("/api/v1/auth/me/").json()["capabilities"]
    assert caps["approve_recipes"] and caps["obsolete_recipes"] and not caps["create_recipes"]
    caps = ctx["op"].get("/api/v1/auth/me/").json()["capabilities"]
    assert not caps["view_recipes"]


def test_unknown_params_and_fields(ctx: dict[str, Any]) -> None:
    client = ctx["corp"]
    assert get(client, "recipes/", foo="1").status_code == 400
    response = patch(client, f"recipes/{ctx['recipe'].pk}/", {"code": "OTRO"})
    assert response.status_code == 400
    response = patch(
        client, f"recipes/{ctx['recipe'].pk}/", {"product": str(ctx["recipe"].product_id)}
    )
    assert response.status_code == 400
    assert RecipeVersion.objects.filter(recipe=ctx["recipe"]).count() == 2
