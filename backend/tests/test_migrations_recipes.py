"""Migraciones de recetas: se aplican sobre el Sprint 04, se revierten y se vuelven a aplicar."""

from typing import Any

import pytest
from django.db import connection

from .test_migrations_sprint03 import final_nodes, migrate

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def tables() -> set[str]:
    with connection.cursor() as cursor:
        cursor.execute("SELECT tablename FROM pg_tables WHERE tablename LIKE 'recipes_%%'")
        return {row[0] for row in cursor.fetchall()}


def triggers() -> set[str]:
    with connection.cursor() as cursor:
        cursor.execute("SELECT tgname FROM pg_trigger WHERE tgname LIKE 'rcp_%%'")
        return {row[0] for row in cursor.fetchall()}


def test_recipes_migrations_are_reversible() -> None:
    final = final_nodes()
    try:
        migrate([("recipes", None)])
        assert tables() == set() and triggers() == set()
        migrate(final)
        assert {
            "recipes_recipeversion",
            "recipes_recipecomponent",
            "recipes_approvaldecision",
        } <= tables()
        assert {
            "rcp_ver_guard",
            "rcp_comp_guard",
            "rcp_dec_guard",
            "rcp_recipe_identity",
        } <= triggers()
    finally:
        migrate(final)


def test_dual_control_moves_to_company_policy_and_back() -> None:
    """0003: cada empresa con tipos recibe su política (la más estricta); al revertir, vuelve."""
    import uuid

    final = final_nodes()
    try:
        old = migrate([("recipes", "0002_integrity")])
        companies = old.get_model("organization", "Company").objects
        types = old.get_model("recipes", "RecipeType").objects
        made = {}
        for code in ("MIX", "OFF", "NONE"):
            made[code] = companies.create(
                id=uuid.uuid4(),
                code=f"M3{code}",
                legal_name=f"Empresa {code}",
                trade_name=code,
                tax_id=code,
                country="CO",
                timezone="America/Bogota",
            )
        for company, code, dual in (
            (made["MIX"], "T1", False),
            (made["MIX"], "T2", True),
            (made["OFF"], "T1", False),
        ):
            types.create(
                id=uuid.uuid4(), company=company, code=code, name=code, require_dual_control=dual
            )

        apps = migrate(final)
        policies = apps.get_model("recipes", "RecipePolicy").objects
        found = dict(policies.values_list("company_id", "require_dual_control"))
        assert found == {made["MIX"].pk: True, made["OFF"].pk: False}

        # Cambia la política y se revierte: los tipos toman el valor de su empresa.
        policies.filter(company_id=made["MIX"].pk).update(require_dual_control=False)
        old = migrate([("recipes", "0002_integrity")])
        types = old.get_model("recipes", "RecipeType").objects
        assert set(types.values_list("company_id", "require_dual_control")) == {
            (made["MIX"].pk, False),
            (made["OFF"].pk, False),
        }
        types.all().delete()
        companies.filter(pk__in=[c.pk for c in made.values()]).delete()
    finally:
        migrate(final)


def test_dual_control_leaves_the_policy_snapshot_and_back(org: dict[str, Any]) -> None:
    """0004: lo aprobado pasa el control dual de la política copiada a su propio campo."""
    from django.utils import timezone

    from .conftest import make_user
    from .recipes_support import line, material, recipe, version

    final = final_nodes()
    a = org["a"]
    user = make_user("aprobador")
    ver = version(recipe(a))
    line(ver, 1, material(a, "M1"), "1000")
    try:
        old = migrate([("recipes", "0003_review_return_policy")])
        versions = old.get_model("recipes", "RecipeVersion").objects
        versions.filter(pk=ver.pk).update(
            status="in_review", submitted_by_id=user.pk, submitted_at=timezone.now()
        )
        snapshot = {
            "sum_rule": "equal_base",
            "sum_tolerance_percent": "0.000000",
            "allow_repeated_materials": False,
            "require_dual_control": False,
        }
        versions.filter(pk=ver.pk).update(
            status="approved",
            policy_snapshot=snapshot,
            hash_schema=1,
            content_hash="c" * 64,
            approved_by_id=user.pk,
            approved_at=timezone.now(),
        )
        apps = migrate(final)
        moved = apps.get_model("recipes", "RecipeVersion").objects.get(pk=ver.pk)
        assert moved.dual_control_applied is False
        assert "require_dual_control" not in moved.policy_snapshot
        assert moved.content_hash == "c" * 64  # un hash guardado no se reescribe

        old = migrate([("recipes", "0003_review_return_policy")])
        back = old.get_model("recipes", "RecipeVersion").objects.get(pk=ver.pk)
        assert back.policy_snapshot == snapshot
    finally:
        migrate(final)
