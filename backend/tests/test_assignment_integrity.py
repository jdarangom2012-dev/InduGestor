"""PostgreSQL garantiza la coherencia de las asignaciones de rol, sin depender de la API.

La asignación decide el aislamiento multiempresa: "empresa A + planta de la empresa B" daría
alcance en A a quien solo debería tener una planta de B. Estas pruebas escriben fuera de la API
(``create``, ``bulk_create``, ``update`` y SQL directo) y comprueban que la base lo impide.
"""

from datetime import timedelta
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.organization.models import Plant, Site
from apps.security.models import Role, RoleAssignment
from tests.conftest import make_user


@pytest.fixture
def person(db: None) -> Any:
    return make_user("persona.integridad")


@pytest.fixture
def role(db: None) -> Role:
    return Role.objects.get(code="supervisor")


def assignment(person: Any, role: Role, company: Any, plant: Any = None, **extra: Any) -> Any:
    return RoleAssignment(
        user=person,
        role=role,
        scope_type=extra.pop("scope_type", "plant" if plant else "company"),
        company=company,
        plant=plant,
        valid_from=extra.pop("valid_from", timezone.now()),
        **extra,
    )


def test_create_rechaza_planta_de_otra_empresa(person: Any, role: Role, org: dict) -> None:
    row = assignment(person, role, org["a"], org["plant_b"])
    with pytest.raises(IntegrityError), transaction.atomic():
        # save() toma la empresa de la planta; se fuerza la incoherencia con bulk_create.
        RoleAssignment.objects.bulk_create([row])
    assert not RoleAssignment.objects.filter(user=person).exists()


def test_save_toma_la_empresa_de_la_planta(person: Any, role: Role, org: dict) -> None:
    row = assignment(person, role, org["a"], org["plant_b"])
    row.save()
    assert row.company_id == org["b"].pk


def test_update_no_puede_desalinear_empresa_y_planta(person: Any, role: Role, org: dict) -> None:
    row = assignment(person, role, org["a"], org["plant_a1"])
    row.save()
    with pytest.raises(IntegrityError), transaction.atomic():
        RoleAssignment.objects.filter(pk=row.pk).update(company=org["b"])
    with pytest.raises(IntegrityError), transaction.atomic():
        RoleAssignment.objects.filter(pk=row.pk).update(plant=org["plant_b"])
    row.refresh_from_db()
    assert (row.company_id, row.plant_id) == (org["a"].pk, org["plant_a1"].pk)


def test_tipo_de_alcance_coherente(person: Any, role: Role, org: dict) -> None:
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        RoleAssignment.objects.bulk_create([assignment(person, role, org["a"], scope_type="plant")])
    assert "security_assignment_scope_coherent" in str(error.value)
    row = assignment(person, role, org["a"], org["plant_a1"])
    row.scope_type = "company"
    with pytest.raises(IntegrityError), transaction.atomic():
        row.save()


def test_vigencia_valida(person: Any, role: Role, org: dict) -> None:
    now = timezone.now()
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        assignment(person, role, org["a"], valid_from=now, valid_until=now).save()
    assert "security_assignment_validity" in str(error.value)
    assignment(person, role, org["a"], valid_from=now, valid_until=now + timedelta(days=1)).save()


def test_una_sola_asignacion_activa_igual(person: Any, role: Role, org: dict) -> None:
    assignment(person, role, org["a"]).save()
    with pytest.raises(IntegrityError), transaction.atomic():
        assignment(person, role, org["a"]).save()
    # Una retirada no impide volver a asignar.
    RoleAssignment.objects.filter(user=person).update(status="revoked", revoked_at=timezone.now())
    assignment(person, role, org["a"]).save()


def test_retirada_exige_fecha(person: Any, role: Role, org: dict) -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        assignment(person, role, org["a"], status="revoked").save()


def test_sql_directo_tambien_se_rechaza(person: Any, role: Role, org: dict) -> None:
    sql = (
        "INSERT INTO security_roleassignment (id, user_id, role_id, scope_type, company_id, "
        "plant_id, valid_from, status, revoke_reason, created_at, updated_at) "
        "VALUES (NEWID(), %s, %s, 'plant', %s, %s, SYSUTCDATETIME(), 'active', '', "
        "SYSUTCDATETIME(), SYSUTCDATETIME())"
    )
    with connection.cursor() as cursor:  # la misma sentencia con datos coherentes funciona
        cursor.execute(sql, [person.pk, role.pk, org["a"].pk, org["plant_a1"].pk])
    with pytest.raises(IntegrityError) as error, transaction.atomic(), connection.cursor() as c:
        c.execute(sql, [person.pk, role.pk, org["a"].pk, org["plant_b"].pk])
    assert "security_assignment_plant_same_company_fk" in str(error.value)


def test_la_empresa_de_la_planta_se_toma_de_la_sede(org: dict[str, Any]) -> None:
    plant = Plant(site=org["site_a"], code="P9", name="Nueva", timezone="UTC", company=org["b"])
    plant.save()
    assert plant.company_id == org["a"].pk


def test_la_copia_de_empresa_de_la_planta_no_puede_diferir_de_su_sede(
    org: dict[str, Any],
) -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        Plant.objects.filter(pk=org["plant_a1"].pk).update(company=org["b"])
    with pytest.raises(IntegrityError), transaction.atomic():
        Site.objects.filter(pk=org["site_a"].pk).update(company=org["b"])
