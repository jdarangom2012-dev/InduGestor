"""Migración desde ``main`` (Sprint 01) con datos existentes, y desde una base vacía.

La base vacía la cubre la propia creación de la base de pruebas (``migrate`` desde cero). Aquí
se retrocede a los estados de ``main`` (accounts 0002, audit 0002, organization 0004, sin
security), se cargan usuarios, grupos, accesos y auditoría como en producción y se migra
hacia adelante.
"""

import uuid
from typing import Any

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

MAIN = [
    ("security", None),
    ("organization", "0004_access_company_integrity"),
    ("audit", "0002_organization_events"),
    ("accounts", "0002_roles"),
]


def latest(executor: MigrationExecutor) -> list[tuple[str, str]]:
    return executor.loader.graph.leaf_nodes()


def migrate(targets: list[Any]) -> Any:
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(targets)
    executor.loader.build_graph()
    return executor.loader.project_state([t for t in targets if t[1] is not None]).apps


def seed_main(apps: Any) -> dict[str, Any]:
    user_model = apps.get_model("accounts", "User")
    group_model = apps.get_model("auth", "Group")
    company_model = apps.get_model("organization", "Company")
    site_model = apps.get_model("organization", "Site")
    plant_model = apps.get_model("organization", "Plant")
    access_model = apps.get_model("organization", "OrganizationAccess")
    event_model = apps.get_model("audit", "AuditEvent")

    company = company_model.objects.create(
        id=uuid.uuid4(),
        code="MIG",
        legal_name="Migración S.A.S.",
        trade_name="Migración",
        tax_id="1",
        country="CO",
        timezone="America/Bogota",
    )
    site = site_model.objects.create(
        id=uuid.uuid4(),
        company=company,
        code="S",
        name="Sede",
        city="C",
        country="CO",
        timezone="America/Bogota",
    )
    plant = plant_model.objects.create(
        id=uuid.uuid4(),
        site=site,
        company=company,
        code="P",
        name="Planta",
        timezone="America/Bogota",
    )
    corp = user_model.objects.create(
        username="Corp.Mixto", email="Corp@Mig.TEST", password="x", is_active=True
    )
    plant_user = user_model.objects.create(username="planta.mig", email="p@mig.test", password="x")
    inactive = user_model.objects.create(
        username="inactivo", email="i@mig.test", password="x", is_active=False
    )
    no_group = user_model.objects.create(username="sin.grupo", email="s@mig.test", password="x")
    corp.groups.add(group_model.objects.get(name="Administrador corporativo"))
    plant_user.groups.add(group_model.objects.get(name="Administrador de planta"))
    plant_user.groups.add(group_model.objects.get(name="Supervisor"))
    access_model.objects.create(user=corp, company=company)
    access_model.objects.create(user=plant_user, company=company, plant=plant, granted_by=corp)
    access_model.objects.create(user=no_group, company=company, granted_by=corp)
    event_model.objects.create(
        action="organization.updated",
        details={"correlation_id": "corr-main-0001", "result": "success"},
        company_id=company.id,
    )
    event_model.objects.create(action="organization.denied", details={"result": "denied"})
    event_model.objects.create(action="auth.login_failed", username="x")
    return {
        "pks": {u.username: u.pk for u in (corp, plant_user, inactive, no_group)},
        "company": company.id,
        "plant": plant.id,
        "accesses": accesses(apps),
    }


def accesses(apps: Any) -> set[tuple[Any, ...]]:
    """Accesos completos: usuario, empresa, planta, quién lo otorgó y fecha (por PK, que no cambia)."""
    model = apps.get_model("organization", "OrganizationAccess")
    return set(
        model.objects.values_list(
            "user_id", "company_id", "plant_id", "granted_by_id", "created_at"
        )
    )


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_migracion_desde_main_con_datos_existentes() -> None:
    executor = MigrationExecutor(connection)
    final = latest(executor)
    try:
        seeded = seed_main(migrate(MAIN))
        apps = migrate(final)
    finally:
        migrate(final)
    user_model = apps.get_model("accounts", "User")
    users = {u.username: u for u in user_model.objects.all()}
    # PK intactos; usuario y correo normalizados; public_id único.
    assert users["corp.mixto"].pk == seeded["pks"]["Corp.Mixto"]
    assert users["corp.mixto"].email == "corp@mig.test"
    ids = [u.public_id for u in users.values()]
    assert all(ids) and len(set(ids)) == len(ids)
    # Estados: activo con fecha de activación; inactivo pasa a bloqueado con motivo.
    assert users["corp.mixto"].status == "active" and users["corp.mixto"].activated_at
    assert users["inactivo"].status == "blocked" and users["inactivo"].block_reason
    # Accesos convertidos en asignaciones (una por rol). Un acceso sin grupo se conserva con el
    # rol del sistema «Acceso sin rol», que no tiene permisos. Fecha y otorgante se conservan.
    assignment_model = apps.get_model("security", "RoleAssignment")
    rows = {
        (
            a.user.username,
            a.role.code,
            a.scope_type,
            a.plant_id,
            getattr(a.created_by, "username", None),
        )
        for a in assignment_model.objects.select_related("user", "role", "created_by")
    }
    assert rows == {
        ("corp.mixto", "corporate-admin", "company", None, None),
        ("planta.mig", "plant-admin", "plant", seeded["plant"], "corp.mixto"),
        ("planta.mig", "supervisor", "plant", seeded["plant"], "corp.mixto"),
        ("sin.grupo", "legacy-access", "company", None, "corp.mixto"),
    }
    created = {user_id: at for user_id, _, _, _, at in seeded["accesses"]}
    for row in assignment_model.objects.all():
        assert row.valid_from == created[row.user_id]
    legacy = apps.get_model("security", "Role").objects.get(code="legacy-access")
    assert not legacy.group.permissions.exists() and legacy.system_role
    # Roles del sistema sobre los grupos existentes y el nuevo Auditor.
    role_model = apps.get_model("security", "Role")
    assert set(role_model.objects.values_list("code", flat=True)) >= {
        "corporate-admin",
        "plant-admin",
        "admin",
        "supervisor",
        "operator",
        "quality",
        "auditor",
    }
    # Auditoría: public_id, correlación consultable y resultado.
    event_model = apps.get_model("audit", "AuditEvent")
    events = list(event_model.objects.all())
    assert all(e.public_id for e in events)
    assert event_model.objects.get(correlation_id="corr-main-0001").outcome == "success"
    assert event_model.objects.get(action="organization.denied").outcome == "denied"
    assert event_model.objects.get(action="auth.login_failed").outcome == "failure"
    # La tabla de accesos ya no existe.
    assert "organization_organizationaccess" not in connection.introspection.table_names()


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_migracion_se_detiene_si_hay_duplicados_sin_mayusculas() -> None:
    executor = MigrationExecutor(connection)
    final = latest(executor)
    try:
        apps = migrate(MAIN)
        user_model = apps.get_model("accounts", "User")
        user_model.objects.create(username="Duplicado", email="d1@mig.test", password="x")
        user_model.objects.create(username="duplicado", email="d2@mig.test", password="x")
        with pytest.raises(RuntimeError, match="duplicado"):
            migrate(final)
        user_model.objects.filter(username="Duplicado").delete()
    finally:
        migrate(final)
    assert timezone.now()  # la base queda en el último estado


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_migracion_reversible_reconstruye_los_accesos() -> None:
    executor = MigrationExecutor(connection)
    final = latest(executor)
    try:
        seeded = seed_main(migrate(MAIN))
        migrate(final)
        apps = migrate(MAIN)
        # Los tres accesos vuelven idénticos: usuario, empresa, planta, otorgante y fecha.
        assert accesses(apps) == seeded["accesses"]
        group_names = set(apps.get_model("auth", "Group").objects.values_list("name", flat=True))
        assert "Acceso sin rol (Sprint 01)" not in group_names and "Auditor" not in group_names
        # Y se puede volver a migrar hacia adelante sin pérdida.
        apps = migrate(final)
        assert apps.get_model("security", "RoleAssignment").objects.count() == 4
    finally:
        migrate(final)
