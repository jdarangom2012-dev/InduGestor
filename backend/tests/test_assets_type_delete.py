"""Eliminar un tipo de equipo: solo si nunca se usó, sin cascada y con auditoría."""

import threading
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.assets.models import (
    Equipment,
    EquipmentCapabilityValue,
    EquipmentType,
    EquipmentTypeCapability,
    PlantConfigurationVersion,
)
from apps.audit.models import AuditEvent

from .assets_support import (
    ENGINEER,
    REASON,
    capability,
    code_of,
    equipment,
    get,
    kind,
    patch,
    post,
    seed_roles,
)
from .catalog_support import unit
from .conftest import client_for, make_role, make_user

pytestmark = pytest.mark.django_db
DELETED = "assets.equipment_type_deleted"


def build(org: dict[str, Any]) -> dict[str, Any]:
    seed_roles()
    corp = make_user("corp", "Administrador corporativo", access=((org["a"], None),))
    eng = make_user("eng", ENGINEER, access=((org["a"], org["plant_a1"]),))
    return {
        **org,
        "corp_user": corp,
        "eng_user": eng,
        "corp": client_for(corp),
        "eng": client_for(eng),
        "type": kind(org["a"], "NUEVO"),
    }


@pytest.fixture
def ctx(org: dict[str, Any]) -> dict[str, Any]:
    return build(org)


def delete(client: Any, item: EquipmentType) -> Any:
    return client.delete(f"/api/v1/assets/equipment-types/{item.pk}/")


def body(ctx: dict[str, Any], item: EquipmentType, code: str = "EQ-1") -> dict[str, Any]:
    return {
        "plant": str(ctx["plant_a1"].pk),
        "area": str(ctx["area_a"].pk),
        "equipment_type": str(item.pk),
        "code": code,
        "name": code,
    }


def version(plant: Any, item: EquipmentType, user: Any) -> PlantConfigurationVersion:
    return PlantConfigurationVersion.objects.create(
        plant=plant,
        version_number=1,
        source_draft_revision=1,
        schema_version=1,
        snapshot={"equipment_types": [{"id": str(item.pk), "code": item.code}]},
        sha256="0" * 64,
        published_at=timezone.now(),
        change_summary="Versión de prueba",
        published_by=user,
    )


def assert_kept(response: Any, item: EquipmentType, text: str) -> None:
    assert response.status_code == 409, response.content
    assert code_of(response) == "has_dependents"
    message = response.json()["message"]
    assert text in message and "Desactívalo" in message
    assert EquipmentType.objects.filter(pk=item.pk).exists()
    assert not AuditEvent.objects.filter(action=DELETED).exists()


def test_unused_type_is_deleted_and_audited(ctx: dict[str, Any]) -> None:
    item, other = ctx["type"], kind(ctx["a"], "OTRO")
    path = f"equipment-types/{item.pk}/"
    # Modificarlo o desactivarlo no cuenta como uso.
    assert patch(ctx["corp"], path, {"name": "Con otro nombre"}).status_code == 200
    assert post(ctx["corp"], f"{path}deactivate/", {"reason": REASON}).status_code == 200
    assert get(ctx["corp"], path).json()["capabilities"]["change"] is True
    response = delete(ctx["corp"], item)
    assert response.status_code == 204 and response.content == b""
    assert list(EquipmentType.objects.values_list("pk", flat=True)) == [other.pk]
    event = AuditEvent.objects.get(action=DELETED)
    assert (event.username, event.company_id, event.entity_id) == (
        "corp",
        ctx["a"].pk,
        str(item.pk),
    )
    assert event.changes["code"] == {"before": "NUEVO", "after": None}
    assert event.correlation_id == response["X-Request-ID"]
    # La auditoría anterior del tipo se conserva.
    assert AuditEvent.objects.filter(entity_id=str(item.pk)).count() == 3
    assert delete(ctx["corp"], item).status_code == 404


def test_type_with_equipment_is_kept(ctx: dict[str, Any]) -> None:
    eq = equipment(ctx["area_a"], ctx["type"])
    assert_kept(delete(ctx["corp"], ctx["type"]), ctx["type"], "1 equipo")
    Equipment.objects.filter(pk=eq.pk).update(lifecycle_status="retired")
    assert_kept(delete(ctx["corp"], ctx["type"]), ctx["type"], "1 equipo")
    assert Equipment.objects.filter(pk=eq.pk, equipment_type=ctx["type"]).exists()


def test_type_with_definitions_and_values_is_kept(ctx: dict[str, Any]) -> None:
    item = ctx["type"]
    definition = capability(item, "VOL", "volume")
    EquipmentTypeCapability.objects.filter(pk=definition.pk).update(is_active=False)
    assert_kept(delete(ctx["corp"], item), item, "1 capacidad definida")
    EquipmentTypeCapability.objects.filter(pk=definition.pk).update(is_active=True)
    EquipmentCapabilityValue.objects.create(
        equipment=equipment(ctx["area_a"], item),
        definition=definition,
        equipment_type=item,
        value_number=1,
        uom=unit("L"),
    )
    assert_kept(
        delete(ctx["corp"], item), item, "1 equipo, 1 capacidad definida y 1 valor de capacidad"
    )
    assert EquipmentCapabilityValue.objects.count() == 1


def test_type_in_a_published_version_is_kept(ctx: dict[str, Any]) -> None:
    item = ctx["type"]
    published = version(ctx["plant_a1"], item, ctx["eng_user"])
    before = published.snapshot
    assert_kept(delete(ctx["corp"], item), item, "1 versión publicada")
    published.refresh_from_db()
    assert published.snapshot == before


def test_type_once_used_by_a_draft_is_kept(ctx: dict[str, Any]) -> None:
    """El equipo cambió de tipo: solo queda en la auditoría, y también es una referencia."""
    item, other, unused = ctx["type"], kind(ctx["a"], "OTRO"), kind(ctx["a"], "SIN-USO")
    created = post(ctx["eng"], "equipment/", body(ctx, item))
    assert created.status_code == 201, created.content
    path = f"equipment/{created.json()['id']}/"
    assert patch(ctx["eng"], path, {"equipment_type": str(other.pk)}).status_code == 200
    assert_kept(delete(ctx["corp"], item), item, "historial de equipos")
    assert delete(ctx["corp"], unused).status_code == 204


def test_only_corporate_scope_deletes(ctx: dict[str, Any], org: dict[str, Any]) -> None:
    item = ctx["type"]
    make_role("tipos", "assets.view_resources", "assets.manage_equipment_types", name="Tipos")
    make_role("equipos", "assets.view_resources", "assets.manage_equipment", name="Equipos")
    plant = make_user("planta", "Tipos", "Equipos", access=((org["a"], org["plant_a1"]),))
    foreign = make_user("ajeno", "Tipos", access=((org["b"], None),))
    for client in (ctx["eng"], client_for(plant)):
        detail = get(client, f"equipment-types/{item.pk}/")
        assert detail.status_code == 200 and detail.json()["capabilities"]["change"] is False
        response = delete(client, item)
        assert response.status_code == 403 and code_of(response) == "permission_denied"
    denied = AuditEvent.objects.filter(action="assets.denied", entity_id=str(item.pk))
    assert denied.count() == 2
    assert {event.details["operation"] for event in denied} == {"delete"}
    assert delete(client_for(foreign), item).status_code == 404
    assert EquipmentType.objects.filter(pk=item.pk).exists()


def test_inactive_type_is_not_assigned_but_stays_in_history(ctx: dict[str, Any]) -> None:
    item = ctx["type"]
    old = equipment(ctx["area_a"], item)
    off = post(ctx["corp"], f"equipment-types/{item.pk}/deactivate/", {"reason": REASON})
    assert off.status_code == 200
    rejected = post(ctx["eng"], "equipment/", body(ctx, item, "EQ-2"))
    assert rejected.status_code == 409 and code_of(rejected) == "inactive_type"
    detail = get(ctx["eng"], f"equipment/{old.pk}/").json()
    assert detail["equipment_type_detail"]["code"] == "NUEVO"
    assert get(ctx["eng"], f"equipment-types/{item.pk}/").json()["is_active"] is False


def test_postgres_rejects_the_deletion_without_the_api(ctx: dict[str, Any]) -> None:
    used, defined, published = ctx["type"], kind(ctx["a"], "DEF"), kind(ctx["a"], "PUB")
    equipment(ctx["area_a"], used)
    capability(defined, "VOL")
    version(ctx["plant_a1"], published, ctx["eng_user"])
    for item in (used, defined, published):
        with (
            pytest.raises(IntegrityError, match="referencias"),
            transaction.atomic(),
            connection.cursor() as cursor,
        ):
            cursor.execute("DELETE FROM assets_equipmenttype WHERE id = %s", [item.pk])
    assert EquipmentType.objects.count() == 3
    assert EquipmentTypeCapability.objects.count() == Equipment.objects.count() == 1


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_delete_and_assignment_at_the_same_time(org: dict[str, Any]) -> None:
    """Gana uno de los dos: nunca queda un equipo sin tipo ni un error interno."""
    ctx = build(org)
    for index in range(4):
        item = kind(ctx["a"], f"T{index}")
        barrier = threading.Barrier(2)
        statuses: dict[str, int] = {}

        def run(
            name: str,
            item: EquipmentType = item,
            barrier: threading.Barrier = barrier,
            statuses: dict[str, int] = statuses,
            code: str = f"EQ-{index}",
        ) -> None:
            try:
                client = client_for(ctx[f"{name}_user"])
                barrier.wait(timeout=20)
                if name == "corp":
                    statuses[name] = delete(client, item).status_code
                else:
                    statuses[name] = post(client, "equipment/", body(ctx, item, code)).status_code
            finally:
                connection.close()

        threads = [threading.Thread(target=run, args=(name,)) for name in ("corp", "eng")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        exists = EquipmentType.objects.filter(pk=item.pk).exists()
        assert statuses == ({"corp": 409, "eng": 201} if exists else {"corp": 204, "eng": 400})
