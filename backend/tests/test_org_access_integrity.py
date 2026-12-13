"""PostgreSQL rechaza accesos organizacionales inconsistentes, sin depender de ``clean()``.

``OrganizationAccess`` decide el aislamiento multiempresa: un acceso "empresa A + planta de la
empresa B" daría visibilidad de A a quien solo debería ver una planta de B. Estas pruebas
escriben fuera del formulario de administración (``create``, ``bulk_create``, ``update`` y SQL
directo) y comprueban que la base de datos lo impide.
"""

from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction

from apps.organization.models import OrganizationAccess, Plant, Site
from tests.conftest import make_user


@pytest.fixture
def person(db: None) -> Any:
    return make_user("persona.integridad")


def test_create_rechaza_planta_de_otra_empresa(person: Any, org: dict[str, Any]) -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        OrganizationAccess.objects.create(user=person, company=org["a"], plant=org["plant_b"])
    assert not OrganizationAccess.objects.filter(user=person).exists()


def test_bulk_create_rechaza_planta_de_otra_empresa(person: Any, org: dict[str, Any]) -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        OrganizationAccess.objects.bulk_create(
            [OrganizationAccess(user=person, company=org["b"], plant=org["plant_a1"])]
        )


def test_update_no_puede_desalinear_empresa_y_planta(person: Any, org: dict[str, Any]) -> None:
    access = OrganizationAccess.objects.create(user=person, company=org["a"], plant=org["plant_a1"])
    with pytest.raises(IntegrityError), transaction.atomic():
        OrganizationAccess.objects.filter(pk=access.pk).update(company=org["b"])
    with pytest.raises(IntegrityError), transaction.atomic():
        OrganizationAccess.objects.filter(pk=access.pk).update(plant=org["plant_b"])
    access.refresh_from_db()
    assert (access.company_id, access.plant_id) == (org["a"].pk, org["plant_a1"].pk)


def test_sql_directo_tambien_se_rechaza(person: Any, org: dict[str, Any]) -> None:
    sql = (
        "INSERT INTO organization_organizationaccess "
        "(user_id, company_id, plant_id, created_at) VALUES (%s, %s, %s, now())"
    )
    with connection.cursor() as cursor:  # la misma sentencia con datos coherentes funciona
        cursor.execute(sql, [person.pk, org["a"].pk, org["plant_a1"].pk])
    with pytest.raises(IntegrityError) as error, transaction.atomic(), connection.cursor() as c:
        c.execute(sql, [person.pk, org["a"].pk, org["plant_b"].pk])
    assert "org_access_plant_same_company_fk" in str(error.value)


def test_accesos_validos_se_aceptan(person: Any, org: dict[str, Any]) -> None:
    OrganizationAccess.objects.create(user=person, company=org["a"])
    OrganizationAccess.objects.create(user=person, company=org["a"], plant=org["plant_a1"])
    OrganizationAccess.objects.create(user=person, company=org["b"], plant=org["plant_b"])
    assert OrganizationAccess.objects.filter(user=person).count() == 3


def test_la_empresa_de_la_planta_se_toma_de_la_sede(org: dict[str, Any]) -> None:
    plant = Plant(site=org["site_a"], code="P9", name="Nueva", timezone="UTC", company=org["b"])
    plant.save()
    assert plant.company_id == org["a"].pk


def test_la_copia_de_empresa_de_la_planta_no_puede_diferir_de_su_sede(
    org: dict[str, Any],
) -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        Plant.objects.filter(pk=org["plant_a1"].pk).update(company=org["b"])
    # Tampoco se puede mover la sede a otra empresa dejando sus plantas atrás.
    with pytest.raises(IntegrityError), transaction.atomic():
        Site.objects.filter(pk=org["site_a"].pk).update(company=org["b"])


def test_clean_mantiene_el_mensaje_para_el_formulario(person: Any, org: dict[str, Any]) -> None:
    from django.core.exceptions import ValidationError

    access = OrganizationAccess(user=person, company=org["a"], plant=org["plant_b"])
    with pytest.raises(ValidationError) as error:
        access.full_clean()
    assert "plant" in error.value.message_dict
