"""Integridad de recursos industriales en PostgreSQL: ORM, bulk, update, SQL y concurrencia."""

import threading
import uuid
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.assets.models import (
    DeviceDefinition,
    EdgeNodeDefinition,
    Equipment,
    EquipmentCapabilityValue,
    EquipmentDeviceAssociation,
    EquipmentStateDefinition,
    EquipmentType,
    EquipmentTypeCapability,
    LogicalSignal,
    PlantConfiguration,
    PlantConfigurationVersion,
    SignalStateMapping,
)
from apps.organization.models import Area, ProductionLine

from .assets_support import associate, capability, device, equipment, kind, node, signal
from .catalog_support import unit
from .test_catalog_data import violates

pytestmark = pytest.mark.django_db


@pytest.fixture
def base(org: dict[str, Any]) -> dict[str, Any]:
    return {
        **org,
        "type_a": kind(org["a"]),
        "type_b": kind(org["b"]),
        "area_2": Area.objects.create(plant=org["plant_a2"], code="PROD", name="Producción 2"),
    }


def test_codes_are_unique_ignoring_case_within_their_owner(base: dict[str, Any]) -> None:
    with violates("ast_type_code_ci_uniq"):
        kind(base["a"], "mez")
    capability(base["type_a"], "VOL")
    with violates("ast_cap_code_ci_uniq"):
        capability(base["type_a"], "vol")
    item = equipment(base["area_a"], base["type_a"], "EQ-1", serial_number="SN1", asset_tag="T1")
    with violates("ast_eq_code_ci_uniq"):
        equipment(base["area_a"], base["type_a"], "eq-1")
    equipment(base["area_2"], base["type_a"], "eq-1", serial_number="sn1", asset_tag="t1")
    with violates("ast_eq_serial_ci_uniq"):
        equipment(base["area_a"], base["type_a"], "EQ-2", serial_number="sn1")
    with violates("ast_eq_asset_tag_ci_uniq"):
        equipment(base["area_a"], base["type_a"], "EQ-2", asset_tag="t1")
    # Vacíos no compiten entre sí.
    equipment(base["area_a"], base["type_a"], "EQ-3")
    equipment(base["area_a"], base["type_a"], "EQ-4")
    node(base["plant_a1"], "N1")
    with violates("ast_node_code_ci_uniq"):
        node(base["plant_a1"], "n1")
    device(base["plant_a1"], "D1")
    with violates("ast_dev_code_ci_uniq"):
        device(base["plant_a1"], "d1")
    signal(item, "S1")
    with violates("ast_sig_code_ci_uniq"):
        signal(item, "s1")


def test_composite_keys_prevent_crossing_company_and_plant(base: dict[str, Any]) -> None:
    item = equipment(base["area_a"], base["type_a"])
    other = equipment(base["area_2"], base["type_a"], "OTRO")
    rows = Equipment.objects.filter(pk=item.pk)
    with violates("ast_eq_type_company_fk"):
        rows.update(equipment_type=base["type_b"])
    with violates("ast_eq_area_plant_fk"):
        rows.update(area=base["area_2"])
    with violates("ast_eq_parent_plant_fk"):
        rows.update(parent=other)
    with violates("ast_eq_plant_company_fk"):
        rows.update(company=base["b"], equipment_type=base["type_b"])
    with violates("ast_eq_area_plant_fk"):
        Equipment.objects.bulk_create(
            [
                Equipment(
                    plant=base["plant_a1"],
                    company=base["a"],
                    area=base["area_2"],
                    equipment_type=base["type_a"],
                    code="B",
                    name="Bulk",
                )
            ]
        )
    with violates("ast_eq_replaced_plant_fk"):
        rows.update(lifecycle_status="retired", replaced_by=other)
    with violates("ast_eq_area_plant_fk"), connection.cursor() as cursor:
        cursor.execute(
            "UPDATE assets_equipment SET area_id = %s WHERE id = %s",
            [base["area_2"].pk, item.pk],
        )
    foreign = device(base["plant_a2"])
    with violates("ast_dev_node_plant_fk"):
        DeviceDefinition.objects.filter(pk=foreign.pk).update(edge_node=node(base["plant_a1"]))
    with violates("ast_assoc_device_plant_fk"):
        associate(item, foreign)
    with violates("ast_assoc_equipment_plant_fk"):
        EquipmentDeviceAssociation.objects.create(
            plant=base["plant_a2"], equipment=item, device=foreign, role="primary"
        )
    with violates("ast_sig_equipment_plant_fk"):
        LogicalSignal.objects.create(
            plant=base["plant_a2"],
            equipment=item,
            code="X",
            name="X",
            purpose="other",
            data_type="string",
        )


def test_line_belongs_to_the_selected_area(base: dict[str, Any]) -> None:
    other_area = Area.objects.create(plant=base["plant_a1"], code="ENV", name="Envasado")
    with violates("ast_eq_line_area_fk"):
        equipment(other_area, base["type_a"], line=base["line_a"])
    item = equipment(base["area_a"], base["type_a"], line=base["line_a"])
    # Mover la línea con equipos dejaría una ubicación incoherente.
    with violates("ast_eq_line_area_fk"):
        ProductionLine.objects.filter(pk=base["line_a"].pk).update(area=other_area)
    item.line = None
    item.save()
    ProductionLine.objects.filter(pk=base["line_a"].pk).update(area=other_area)


def chain(base: dict[str, Any], length: int, prefix: str = "C") -> list[Equipment]:
    items: list[Equipment] = []
    for index in range(length):
        parent = items[-1] if items else None
        items.append(equipment(base["area_a"], base["type_a"], f"{prefix}{index}", parent=parent))
    return items


def test_cycles_and_depth(base: dict[str, Any]) -> None:
    items = chain(base, 10)
    with violates("ast_eq_max_depth"):
        equipment(base["area_a"], base["type_a"], "ONCE", parent=items[-1])
    with violates("ast_eq_no"):  # El disparador o la regla declarativa: ambos lo impiden.
        Equipment.objects.filter(pk=items[0].pk).update(parent=items[0])
    with violates("ast_eq_no_cycle"):
        Equipment.objects.filter(pk=items[0].pk).update(parent=items[5])
    # Mover una rama cuenta su altura.
    branch = chain(base, 3, "R")
    with violates("ast_eq_max_depth"):
        Equipment.objects.filter(pk=branch[0].pk).update(parent=items[7])
    Equipment.objects.filter(pk=branch[0].pk).update(parent=items[6])


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_concurrent_moves_cannot_form_a_cycle(base: dict[str, Any]) -> None:
    first = equipment(base["area_a"], base["type_a"], "X")
    second = equipment(base["area_a"], base["type_a"], "Y")
    barrier = threading.Barrier(2)
    outcomes: list[str] = []

    def move(child: Equipment, parent: Equipment) -> None:
        try:
            with transaction.atomic():
                barrier.wait(timeout=10)
                Equipment.objects.filter(pk=child.pk).update(parent=parent)
            outcomes.append("ok")
        except IntegrityError:
            outcomes.append("rechazado")
        finally:
            connection.close()

    threads = [
        threading.Thread(target=move, args=(first, second)),
        threading.Thread(target=move, args=(second, first)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(outcomes) == ["ok", "rechazado"]


def test_retired_is_final(base: dict[str, Any]) -> None:
    item = equipment(base["area_a"], base["type_a"], lifecycle_status="retired")
    edge = node(base["plant_a1"], lifecycle_status="retired")
    dev = device(base["plant_a1"], lifecycle_status="retired")
    for model, obj, target in (
        (Equipment, item, "active"),
        (EdgeNodeDefinition, edge, "installed"),
        (DeviceDefinition, dev, "active"),
    ):
        with violates("ast_retired_is_final"):
            model.objects.filter(pk=obj.pk).update(lifecycle_status=target)
    alive = equipment(base["area_a"], base["type_a"], "VIVO")
    with violates("ast_assoc_retired"):
        associate(alive, dev)
    with violates("ast_eq_replaced_only_retired"):
        Equipment.objects.filter(pk=alive.pk).update(replaced_by=item)
    Equipment.objects.filter(pk=item.pk).update(replaced_by=alive)


def test_draft_can_be_retired_and_is_final(base: dict[str, Any]) -> None:
    item = equipment(base["area_a"], base["type_a"])
    rows = Equipment.objects.filter(pk=item.pk)
    assert item.lifecycle_status == "draft" and rows.update(lifecycle_status="retired") == 1
    for target in ("draft", "active", "out_of_service"):
        with violates("ast_retired_is_final"):
            rows.update(lifecycle_status=target)
        with violates("ast_retired_is_final"), connection.cursor() as cursor:
            cursor.execute(
                "UPDATE assets_equipment SET lifecycle_status = %s WHERE id = %s", [target, item.pk]
            )
    with violates("ast_assoc_retired"):
        associate(rows.get(), device(base["plant_a1"]))


def test_rotational_speed_is_enforced(base: dict[str, Any]) -> None:
    item = equipment(base["area_a"], base["type_a"])
    speed = capability(base["type_a"], "VEL", "rotational_speed", maximum_value=3000)
    for uom in (None, unit("ea"), unit("s")):
        with violates("ast_val_unit_dimension"):
            value(item, speed, value_number=60, uom=uom)
    with violates("ast_val_range"):
        value(item, speed, value_number="50.01", uom=unit("rps"))
    value(item, speed, value_number=50, uom=unit("rps"))
    # Reducir el límite también compara en rpm: 50 rps son 3.000 rpm.
    rows = EquipmentTypeCapability.objects.filter(pk=speed.pk)
    with violates("ast_cap_range_in_use"):
        rows.update(maximum_value="2999.99")
    rows.update(minimum_value=3000)
    # Con offset: un máximo de 100 °C acepta 212 °F y rechaza 213 °F.
    heat = capability(base["type_a"], "TEMP", "temperature", maximum_value=100)
    with violates("ast_val_range"):
        value(item, heat, value_number=213, uom=unit("degF"))
    value(item, heat, value_number=212, uom=unit("degF"))


def test_inactive_type_and_types_in_use(base: dict[str, Any]) -> None:
    item = equipment(base["area_a"], base["type_a"], lifecycle_status="active")
    types = EquipmentType.objects.filter(pk=base["type_a"].pk)
    with violates("ast_type_has_active_equipment"):
        types.update(is_active=False)
    Equipment.objects.filter(pk=item.pk).update(lifecycle_status="out_of_service")
    types.update(is_active=False)
    with violates("ast_eq_type_active"):
        equipment(base["area_a"], base["type_a"], "NUEVO")
    with violates("ast_eq_type_active"):
        Equipment.objects.filter(pk=item.pk).update(lifecycle_status="active")


def value(item: Equipment, definition: EquipmentTypeCapability, **extra: Any) -> Any:
    return EquipmentCapabilityValue.objects.create(
        equipment=item, definition=definition, equipment_type=item.equipment_type, **extra
    )


def test_capability_values(base: dict[str, Any]) -> None:
    item = equipment(base["area_a"], base["type_a"])
    volume = capability(
        base["type_a"], "VOL", "volume", minimum_value="1.5", maximum_value="100.25"
    )
    count = capability(base["type_a"], "N", data_type="integer")
    flag = capability(base["type_a"], "F", data_type="boolean")
    capability(base["type_a"], "T", data_type="text")
    litre, kilo = unit("L"), unit("kg")
    with violates("ast_val_data_type"):
        value(item, volume, value_text="doce")
    with violates("ast_val_data_type"):
        value(item, count, value_number="1.5")
    with violates("ast_val_data_type"):
        value(item, flag, value_text="sí")
    with violates("ast_val_range"):
        value(item, volume, value_number="1.499999999", uom=litre)
    with violates("ast_val_range"):
        value(item, volume, value_number="100.250000001", uom=litre)
    with violates("ast_val_unit_dimension"):
        value(item, volume, value_number=50, uom=kilo)
    with violates("ast_val_unit_dimension"):
        value(item, volume, value_number=50)
    with violates("ast_val_unit_dimension"):
        value(item, count, value_number=2, uom=litre)
    type(litre).objects.filter(pk=unit("mL").pk).update(is_active=False)
    with violates("ast_val_unit_active"):
        value(item, volume, value_number=50, uom=unit("mL"))
    value(item, volume, value_number="100.25", uom=litre)
    with violates("ast_val_one_per_definition"):
        value(item, volume, value_number=2, uom=litre)
    foreign = capability(kind(base["a"], "OTRO"), "Z")
    with violates("ast_val_definition_type_fk"):
        value(item, foreign, value_number=1)
    with violates("ast_val_equipment_type_fk"):
        Equipment.objects.filter(pk=item.pk).update(equipment_type=foreign.equipment_type)
    definitions = EquipmentTypeCapability.objects.filter(pk=volume.pk)
    with violates("ast_cap_in_use"):
        definitions.update(data_type="integer")
    with violates("ast_cap_range_in_use"):
        definitions.update(maximum_value=50)
    with violates("ast_cap_range_valid"):
        EquipmentTypeCapability.objects.filter(pk=count.pk).update(minimum_value=5, maximum_value=1)
    with violates("ast_cap_numeric_only"):
        EquipmentTypeCapability.objects.filter(pk=flag.pk).update(minimum_value=5)


def test_primary_association_and_signals(base: dict[str, Any]) -> None:
    item = equipment(base["area_a"], base["type_a"])
    first, second = device(base["plant_a1"], "D1"), device(base["plant_a1"], "D2")
    with violates("ast_sig_device_associated"):
        signal(item, device_definition=first)
    link = associate(item, first)
    with violates("ast_assoc_one_primary"):
        associate(item, second)
    with violates("ast_assoc_active_uniq"):
        EquipmentDeviceAssociation.objects.bulk_create(
            [
                EquipmentDeviceAssociation(
                    plant=item.plant, equipment=item, device=second, role="monitoring"
                )
                for _ in range(2)
            ]
        )
    sig = signal(item, device_definition=first)
    links = EquipmentDeviceAssociation.objects.filter(pk=link.pk)
    with violates("ast_assoc_in_use"):
        links.update(is_active=False)
    with violates("ast_assoc_in_use"):
        links.delete()
    LogicalSignal.objects.filter(pk=sig.pk).update(is_active=False)
    links.update(is_active=False)
    associate(item, second)  # El principal anterior quedó inactivo.
    with violates("ast_sig_device_associated"):
        LogicalSignal.objects.filter(pk=sig.pk).update(is_active=True)


def test_signal_rules_and_mappings(base: dict[str, Any]) -> None:
    item = equipment(base["area_a"], base["type_a"])
    with violates("ast_sig_state_data_type"):
        signal(item, purpose="state", data_type="decimal")
    with violates("ast_sig_command_writable"):
        signal(item, purpose="command_request")
    with violates("ast_sig_uom_required"):
        signal(item, purpose="measurement", data_type="decimal")
    with violates("ast_sig_uom_numeric"):
        signal(item, uom=unit("kg"))
    signal(item, "PH", purpose="measurement", data_type="decimal", dimensionless_reason="pH")
    state = signal(item, "EST", purpose="state", data_type="integer")
    plain = signal(item, "OTRA")
    running = EquipmentStateDefinition.objects.get(code="running")

    def mapping(sig: LogicalSignal, raw: str) -> SignalStateMapping:
        return SignalStateMapping.objects.create(
            logical_signal=sig, raw_value=raw, state_definition=running
        )

    with violates("ast_map_signal_is_state"):
        mapping(plain, "true")
    for raw in ("01", "1.0", "uno", " 1", "-0"):
        with violates("ast_map_raw_value_type"):
            mapping(state, raw)
    mapping(state, "1")
    with violates("ast_map_raw_value_uniq"):
        mapping(state, "1")
    with violates("ast_sig_has_mappings"):
        LogicalSignal.objects.filter(pk=state.pk).update(data_type="string")


def version(plant: Any, number: int, user: User, **extra: Any) -> PlantConfigurationVersion:
    return PlantConfigurationVersion.objects.create(
        plant=plant,
        version_number=number,
        snapshot={"metadata": {}},
        sha256="a" * 64,
        change_summary="Resumen de prueba",
        published_by=user,
        published_at=timezone.now(),
        source_draft_revision=1,
        **extra,
    )


def test_versions_are_consecutive_and_immutable(base: dict[str, Any], user: User) -> None:
    plant = base["plant_a1"]
    with violates("ast_ver_consecutive"):
        version(plant, 2, user)
    first = version(plant, 1, user)
    with violates("ast_ver_one_published"):
        version(plant, 2, user)
    table = PlantConfigurationVersion._meta.db_table
    for statement in (
        "SET snapshot = '{}'",
        f"SET sha256 = '{'b' * 64}'",
        "SET change_summary = 'Otro resumen distinto'",
        "SET version_number = 9",
        "SET published_at = now() + interval '1 day'",
    ):
        with violates("ast_ver_immutable"), connection.cursor() as cursor:
            cursor.execute(f"UPDATE {table} {statement} WHERE id = %s", [first.pk])
    with violates("ast_ver_immutable"), connection.cursor() as cursor:
        cursor.execute(f"DELETE FROM {table} WHERE id = %s", [first.pk])
    PlantConfigurationVersion.objects.filter(pk=first.pk).supersede()
    with violates("ast_ver_immutable"), connection.cursor() as cursor:
        cursor.execute(f"UPDATE {table} SET status = 'published' WHERE id = %s", [first.pk])
    second = version(plant, 2, user)
    config = PlantConfiguration.objects.create(plant=base["plant_a2"])
    with violates("ast_conf_version_plant_fk"):
        PlantConfiguration.objects.filter(pk=config.pk).update(last_published_version=second)
    for attempt in (second.save, second.delete):
        with pytest.raises(PermissionError):
            attempt()
    with pytest.raises(PermissionError):
        PlantConfigurationVersion.objects.all().delete()
    with pytest.raises(PermissionError):
        PlantConfigurationVersion.objects.update(sha256="c" * 64)


def test_device_profile_reference_shape(base: dict[str, Any]) -> None:
    for bad in ("../perfil", "/abs", "a b", "usuario:clave@x", "opc.tcp://x"):
        with violates("ast_dev_profile_ref_valid"):
            device(base["plant_a1"], f"D-{uuid.uuid4().hex[:6]}", connection_profile_ref=bad)
    device(base["plant_a1"], connection_profile_ref="linea-1/mezcla_01")
