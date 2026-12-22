"""Migraciones de órdenes e importación: se aplican sobre el Sprint 05, se revierten y se reaplican."""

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
