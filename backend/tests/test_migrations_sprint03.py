"""Migración del catálogo desde el estado del Sprint 02 con datos, y su reversión.

La base vacía la cubre la creación de la base de pruebas (``migrate`` desde cero, incluidas
las unidades iniciales). Aquí se retrocede al estado de ``main`` del Sprint 02 (sin catálogo,
auditoría 0003), se cargan datos como en producción y se migra hacia adelante y hacia atrás.
"""

import uuid
from datetime import timedelta
from typing import Any

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

SPRINT02 = [("catalog", None), ("audit", "0003_audit_extension")]


def migrate(targets: list[Any]) -> Any:
    """Migra a ``targets`` y devuelve los modelos históricos de todo el proyecto en ese estado."""
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(targets)
    executor.loader.build_graph()
    pinned = {app: name for app, name in targets}
    graph = executor.loader.graph
    applied = set(executor.loader.applied_migrations)
    nodes = []
    for app, name in graph.leaf_nodes():
        if app in pinned:
            if pinned[app] is not None:
                nodes.append((app, pinned[app]))
            continue
        # Revertir una app también revierte las que dependen de ella (p. ej. recipes → orders):
        # su estado es el último nodo aplicado, o ninguno.
        done = [node for node in applied if node[0] == app]
        if (app, name) in applied or not done:
            if (app, name) in applied:
                nodes.append((app, name))
            continue
        nodes.append(max(done, key=lambda node: len(graph.forwards_plan(node))))
    return executor.loader.project_state(nodes).apps


def final_nodes() -> list[tuple[str, str]]:
    executor = MigrationExecutor(connection)
    return executor.loader.graph.leaf_nodes()


def seed_sprint02(apps: Any) -> dict[str, Any]:
    company = apps.get_model("organization", "Company").objects.create(
        id=uuid.uuid4(),
        code="S02",
        legal_name="Sprint Dos S.A.S.",
        trade_name="Sprint Dos",
        tax_id="2",
        country="CO",
        timezone="America/Bogota",
    )
    user = apps.get_model("accounts", "User").objects.create(
        username="corp.s02", email="corp@s02.test", password="x", public_id=uuid.uuid4()
    )
    role = apps.get_model("security", "Role").objects.get(code="corporate-admin")
    apps.get_model("security", "RoleAssignment").objects.create(
        user=user,
        role=role,
        scope_type="company",
        company=company,
        valid_from=timezone.now() - timedelta(days=1),
    )
    apps.get_model("audit", "AuditEvent").objects.create(
        action="organization.updated", correlation_id="corr-s02-0001", company_id=company.id
    )
    return {"company": company.id, "user": user.pk, "perms": role_perms(apps)}


def role_perms(apps: Any) -> set[tuple[str, str]]:
    group = apps.get_model("auth", "Group")
    return set(group.objects.values_list("name", "permissions__codename"))


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_upgrade_from_sprint02_keeps_data_and_roles() -> None:
    final = final_nodes()
    try:
        seeded = seed_sprint02(migrate(SPRINT02))
        apps = migrate(final)
        # Unidades y dimensiones iniciales.
        unit_model = apps.get_model("catalog", "UnitOfMeasure")
        assert unit_model.objects.count() == 17
        assert unit_model.objects.filter(is_base=True).count() == 7
        # Los roles existentes no cambian: los permisos se asignan con seed_catalog_roles.
        assert {row for row in role_perms(apps) if not str(row[1]).startswith("view_catalog")} >= (
            seeded["perms"]
        )
        assert (
            not apps.get_model("auth", "Group")
            .objects.filter(permissions__content_type__app_label="catalog")
            .exists()
        )
        assert (
            apps.get_model("security", "RoleAssignment")
            .objects.filter(user_id=seeded["user"])
            .exists()
        )
        event = apps.get_model("audit", "AuditEvent").objects.get(correlation_id="corr-s02-0001")
        assert event.company_id == seeded["company"]
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM pg_extension WHERE extname = 'btree_gist'")
            assert cursor.fetchone() is not None
    finally:
        migrate(final)


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_catalog_migrations_are_reversible() -> None:
    final = final_nodes()
    try:
        seeded = seed_sprint02(migrate(SPRINT02))
        apps = migrate(final)
        company = apps.get_model("organization", "Company").objects.get(pk=seeded["company"])
        kg = apps.get_model("catalog", "UnitOfMeasure").objects.get(code="kg")
        apps.get_model("catalog", "Material").objects.create(
            id=uuid.uuid4(),
            company=company,
            code="M",
            name="M",
            base_uom=kg,
            material_type="other",
        )
        # Con materiales o productos registrados la reversión se detiene sin perder nada.
        with pytest.raises(RuntimeError, match="materiales o productos"):
            migrate(SPRINT02)
        apps = migrate(final)
        assert apps.get_model("catalog", "Material").objects.count() == 1
        apps.get_model("catalog", "Material").objects.all().delete()
        # Sin ellos, revertir quita tablas, disparadores y funciones del catálogo.
        apps = migrate(SPRINT02)
        tables = connection.introspection.table_names()
        assert not [name for name in tables if name.startswith("catalog_")]
        assert apps.get_model("organization", "Company").objects.filter(pk=company.pk).exists()
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM pg_proc WHERE proname = 'catalog_category_tree_guard'")
            assert cursor.fetchone() is None
        # Y se vuelve a aplicar sin errores.
        apps = migrate(final)
        assert apps.get_model("catalog", "UnitOfMeasure").objects.count() == 17
    finally:
        migrate(final)
