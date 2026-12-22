"""Reglas que garantiza PostgreSQL aunque se escriba sin pasar por la API, y el hash canónico."""

import json
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.recipes.hashing import canonical_bytes, canonical_content, content_hash
from apps.recipes.models import ApprovalDecision, ProcessParameter, RecipeVersion

from .conftest import make_user
from .recipes_support import line, material, recipe, recipe_type, unit, version

pytestmark = pytest.mark.django_db


def raises(constraint: str, sql: str, params: Any = ()) -> None:
    with pytest.raises(IntegrityError) as error, transaction.atomic(), connection.cursor() as cur:
        cur.execute(sql, params)
    assert error.value.__cause__.diag.constraint_name == constraint  # type: ignore[union-attr]


def approve_raw(ver: RecipeVersion, user: Any, policy: dict[str, Any] | None = None) -> None:
    """Aprueba como lo hace el servicio, sin pasar por la API."""
    ver.status = "in_review"
    ver.submitted_by = user
    ver.submitted_at = timezone.now()
    ver.save()
    policy = policy or ver.recipe.recipe_type.policy()
    ver.policy_snapshot = policy
    ver.dual_control_applied = True
    ver.hash_schema = 1
    ver.content_hash = content_hash(ver, policy)
    ver.status = "approved"
    ver.approved_by = user
    ver.approved_at = timezone.now()
    ver.save()


@pytest.fixture
def approved(org: dict[str, Any]) -> dict[str, Any]:
    a = org["a"]
    user = make_user("aprobador")
    item = recipe(a)
    ver = version(item)
    mats = [material(a, "M1"), material(a, "M2")]
    line(ver, 1, mats[0], "600")
    line(ver, 2, mats[1], "400")
    ProcessParameter.objects.create(
        company=a, version=ver, code="T", name="Tiempo", target=1, min_value=0, max_value=2
    )
    approve_raw(ver, user)
    return {**org, "user": user, "recipe": item, "version": ver, "mats": mats}


def test_approved_version_is_immutable_in_the_database(approved: dict[str, Any]) -> None:
    ver = approved["version"]
    table = "recipes_recipeversion"
    raises("rcp_ver_immutable", f"UPDATE {table} SET base_quantity = 2000 WHERE id = %s", [ver.pk])
    raises(
        "rcp_ver_immutable",
        f"UPDATE {table} SET effective_to = '2030-01-01' WHERE id = %s",
        [ver.pk],
    )
    raises(
        "rcp_ver_immutable",
        f"UPDATE {table} SET content_hash = repeat('0', 64) WHERE id = %s",
        [ver.pk],
    )
    raises("rcp_ver_immutable", f"UPDATE {table} SET updated_at = now() WHERE id = %s", [ver.pk])
    raises("rcp_ver_transition", f"UPDATE {table} SET status = 'draft' WHERE id = %s", [ver.pk])
    raises("rcp_ver_immutable", f"DELETE FROM {table} WHERE id = %s", [ver.pk])
    for child in ("recipes_recipecomponent", "recipes_processparameter"):
        raises("rcp_child_not_draft", f"DELETE FROM {child} WHERE version_id = %s", [ver.pk])
    raises(
        "rcp_child_not_draft",
        "UPDATE recipes_recipecomponent SET quantity = 1 WHERE version_id = %s",
        [ver.pk],
    )


def test_obsolete_is_the_only_change_allowed(approved: dict[str, Any]) -> None:
    ver = approved["version"]
    with connection.cursor() as cur:
        cur.execute(
            "UPDATE recipes_recipeversion SET status = 'obsolete', obsoleted_by_id = %s, "
            "obsoleted_at = now(), updated_at = now() WHERE id = %s",
            [approved["user"].pk, ver.pk],
        )
    ver.refresh_from_db()
    assert ver.status == "obsolete"
    raises(
        "rcp_ver_immutable",
        "UPDATE recipes_recipeversion SET updated_at = updated_at + interval '1 second' WHERE id = %s",
        [ver.pk],
    )
    raises(
        "rcp_ver_transition",
        "UPDATE recipes_recipeversion SET status = 'approved' WHERE id = %s",
        [ver.pk],
    )


def test_obsolete_requires_actor(approved: dict[str, Any]) -> None:
    raises(
        "rcp_ver_obsolete_has_actor",
        "UPDATE recipes_recipeversion SET status = 'obsolete' WHERE id = %s",
        [approved["version"].pk],
    )


def test_versions_are_born_as_drafts(org: dict[str, Any]) -> None:
    item = recipe(org["a"])
    with pytest.raises(IntegrityError), transaction.atomic():
        version(item, status="approved")


def test_transitions_follow_the_state_machine(org: dict[str, Any]) -> None:
    ver = version(recipe(org["a"]))
    raises(
        "rcp_ver_transition",
        "UPDATE recipes_recipeversion SET status = 'approved' WHERE id = %s",
        [ver.pk],
    )
    raises(
        "rcp_ver_transition",
        "UPDATE recipes_recipeversion SET status = 'rejected' WHERE id = %s",
        [ver.pk],
    )
    with connection.cursor() as cur:
        cur.execute("UPDATE recipes_recipeversion SET status = 'in_review' WHERE id = %s", [ver.pk])
    raises(
        "rcp_ver_immutable",
        "UPDATE recipes_recipeversion SET base_quantity = 1 WHERE id = %s",
        [ver.pk],
    )
    raises(
        "rcp_ver_approved_has_hash",
        "UPDATE recipes_recipeversion SET status = 'approved' WHERE id = %s",
        [ver.pk],
    )
    with connection.cursor() as cur:
        cur.execute("UPDATE recipes_recipeversion SET status = 'rejected' WHERE id = %s", [ver.pk])
    raises(
        "rcp_ver_immutable",
        "UPDATE recipes_recipeversion SET change_summary = 'x' WHERE id = %s",
        [ver.pk],
    )


def test_overlapping_approved_versions_are_excluded(approved: dict[str, Any]) -> None:
    second = version(approved["recipe"], 2, effective_from=date(2027, 6, 1))
    line(second, 1, approved["mats"][0], "1000")
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        approve_raw(second, approved["user"])
    assert error.value.__cause__.diag.constraint_name == "rcp_ver_no_overlap"  # type: ignore[union-attr]


def test_decisions_are_append_only(approved: dict[str, Any]) -> None:
    ApprovalDecision.objects.create(
        company=approved["a"],
        version=approved["version"],
        decision="approve",
        actor=approved["user"],
    )
    raises("rcp_decision_immutable", "UPDATE recipes_approvaldecision SET comment = 'x'")
    raises("rcp_decision_immutable", "DELETE FROM recipes_approvaldecision")
    with pytest.raises(IntegrityError), transaction.atomic():
        ApprovalDecision.objects.create(
            company=approved["a"],
            version=approved["version"],
            decision="reject",
            actor=approved["user"],
        )


def test_identity_is_immutable(approved: dict[str, Any]) -> None:
    item = approved["recipe"]
    other = recipe_type(approved["a"], "OTRO")
    raises(
        "rcp_identity_immutable",
        "UPDATE recipes_recipe SET code = 'NUEVO' WHERE id = %s",
        [item.pk],
    )
    raises(
        "rcp_identity_immutable",
        "UPDATE recipes_recipe SET recipe_type_id = %s WHERE id = %s",
        [other.pk, item.pk],
    )
    raises(
        "rcp_identity_immutable",
        "UPDATE recipes_recipetype SET code = 'X' WHERE id = %s",
        [other.pk],
    )


def test_same_company_foreign_keys(approved: dict[str, Any]) -> None:
    foreign = material(approved["b"], "AJENO")
    draft = version(approved["recipe"], 2, effective_from=date(2030, 1, 1))
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        line(draft, 1, foreign, "10")
    assert error.value.__cause__.diag.constraint_name == "rcp_comp_material_same_company_fk"  # type: ignore[union-attr]
    with pytest.raises(IntegrityError), transaction.atomic():
        recipe(approved["b"], "MIXTA", product=approved["recipe"].product)


def test_line_constraints(org: dict[str, Any]) -> None:
    ver = version(recipe(org["a"]))
    mat = material(org["a"])
    line(ver, 1, mat, "10", is_balance=True)
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        line(ver, 2, material(org["a"], "M2"), "10", is_balance=True)
    assert error.value.__cause__.diag.constraint_name == "rcp_comp_one_balance"  # type: ignore[union-attr]
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        line(ver, 3, mat, "5", sequence=1)
    assert error.value.__cause__.diag.constraint_name == "rcp_comp_distinguishable"  # type: ignore[union-attr]
    with pytest.raises(IntegrityError), transaction.atomic():
        line(ver, 4, mat, "5", tolerance_mode="percentage", upper_tolerance=Decimal(101))
    with pytest.raises(IntegrityError), transaction.atomic():
        line(ver, 5, mat, "0")


# --- Hash canónico ------------------------------------------------------------------------------


def test_hash_matches_canonical_document(approved: dict[str, Any]) -> None:
    ver = approved["version"]
    content = canonical_content(ver, ver.policy_snapshot)
    assert ver.content_hash == content_hash(ver, ver.policy_snapshot)
    text = canonical_bytes(content).decode()
    assert " " not in text.replace("Tiempo", "")  # sin espacios de formato
    parsed = json.loads(text)
    assert parsed["version"]["base_quantity"] == "1000.000000"
    assert parsed["components"][0]["quantity"] == "600.000000"
    assert parsed["version"]["expected_yield_percent"] is None
    # Solo la política productiva; el control dual es gobernanza y queda fuera.
    assert parsed["policy"] == {
        "sum_rule": "equal_base",
        "sum_tolerance_percent": "0.000000",
        "allow_repeated_materials": False,
    }
    for excluded in ("id", "version_no", "status", "effective_from", "effective_to", "created_by"):
        assert excluded not in parsed["version"]
    assert set(parsed) == {
        "hash_schema",
        "recipe",
        "policy",
        "version",
        "components",
        "parameters",
        "binding_attachments",
    }


def test_same_content_same_hash_any_change_differs(approved: dict[str, Any]) -> None:
    ver = approved["version"]
    policy = ver.policy_snapshot
    twin = version(
        approved["recipe"], 2, effective_from=date(2031, 1, 1), effective_to=date(2031, 12, 31)
    )
    line(twin, 1, approved["mats"][0], "600.0")
    line(twin, 2, approved["mats"][1], "400")
    ProcessParameter.objects.create(
        company=approved["a"],
        version=twin,
        code="T",
        name="Tiempo",
        target=1,
        min_value=0,
        max_value=2,
    )
    # Distinta vigencia, número, estado y autor: mismo contenido productivo, mismo hash.
    assert content_hash(twin, policy) == ver.content_hash
    first = twin.components.get(line_no=1)
    for name, value in (
        ("quantity", Decimal("600.000001")),
        ("lower_tolerance", Decimal(1)),
        ("tolerance_mode", "absolute"),
        ("phase", "A"),
        ("optional", True),
        ("is_balance", True),
    ):
        original = getattr(first, name)
        setattr(first, name, value)
        first.save()
        assert content_hash(twin, policy) != ver.content_hash, name
        setattr(first, name, original)
        first.save()
    assert content_hash(twin, policy) == ver.content_hash
    # La política de aprobación no cambia el hash; la productiva sí.
    for dual in (True, False):
        assert content_hash(twin, {**policy, "require_dual_control": dual}) == ver.content_hash
    for key, value in (
        ("sum_tolerance_percent", "0.100000"),
        ("sum_rule", "none"),
        ("allow_repeated_materials", True),
    ):
        assert content_hash(twin, {**policy, key: value}) != ver.content_hash, key
    twin.expected_yield_percent = Decimal(98)
    assert content_hash(twin, policy) != ver.content_hash
    twin.expected_yield_percent = None
    twin.base_uom = unit("g")
    assert content_hash(twin, policy) != ver.content_hash
