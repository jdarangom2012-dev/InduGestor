"""Migraciones de órdenes e importación: se aplican sobre el Sprint 05, se revierten y se reaplican."""

from typing import Any

import pytest
from django.db import connection

from .test_migrations_sprint03 import final_nodes, migrate

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def names(sql: str) -> set[str]:
    with connection.cursor() as cursor:
        cursor.execute(sql)
        return {row[0] for row in cursor.fetchall()}


def tables() -> set[str]:
    return names(
        "SELECT tablename FROM pg_tables WHERE tablename LIKE 'orders_%%' OR tablename LIKE 'imports_%%'"
    )


def triggers() -> set[str]:
    return names("SELECT tgname FROM pg_trigger WHERE tgname LIKE 'ord_%%' OR tgname LIKE 'imp_%%'")


def test_orders_and_imports_migrations_are_reversible() -> None:
    final = final_nodes()
    try:
        migrate([("imports", None), ("orders", None)])
        assert tables() == set() and triggers() == set()
        migrate(final)
        assert {
            "orders_productionorder",
            "orders_ordernumbersequence",
            "orders_executionoutbox",
            "imports_importbatch",
            "imports_storedfile",
        } <= tables()
        assert {
            "ord_order_guard",
            "ord_seq_guard",
            "ord_outbox_guard",
            "imp_pver_guard",
        } <= triggers()
    finally:
        migrate(final)


def test_composite_relations_apply_over_existing_data(org: dict[str, Any]) -> None:
    """Desde el estado de ``main`` (0002) con lotes y órdenes reales, las 0003 se aplican."""
    from apps.imports.models import ImportBatch
    from apps.orders.models import ProductionOrder

    from .imports_support import masters
    from .orders_support import approved_recipe, seed_all, sequence
    from .test_orders_imports_relations import upload

    final = final_nodes()
    try:
        seed_all()
        masters(org["a"])
        approved_recipe(org["a"])
        sequence(org["a"], org["plant_a1"])
        # Los modelos actuales ya tienen columnas de migraciones posteriores (Sprint 08), así que
        # los datos se crean con el esquema final y se revierte a 0002 conservándolos: un lote
        # confirmado y otro en vista previa.
        upload(org["a"], org["plant_a1"], "MIGR", "1", confirm=True)
        upload(org["a"], org["plant_a1"], "MIGR", "2")
        migrate([("imports", "0002_integrity"), ("orders", "0002_integrity")])
        assert "ord_order_sequence_guard" not in triggers()
        migrate(final)
        assert {"ord_order_sequence_guard", "imp_map_target_guard"} <= triggers()
        assert ImportBatch.objects.count() == 2
        assert ProductionOrder.objects.count() == 2
    finally:
        migrate(final)
