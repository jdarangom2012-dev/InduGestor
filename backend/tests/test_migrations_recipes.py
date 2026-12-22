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
