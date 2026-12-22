"""Migraciones de recetas: se aplican sobre el Sprint 04, se revierten y se vuelven a aplicar."""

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
