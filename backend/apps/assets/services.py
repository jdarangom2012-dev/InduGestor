"""Servicios de escritura: autorización, reglas, transacción, borrador y auditoría.

Cada escritura de una planta bloquea primero su ``PlantConfiguration``: las ediciones y la
publicación de la misma planta se ejecutan una tras otra y la revisión del borrador aumenta en
la misma transacción. PostgreSQL repite las reglas críticas; una violación se traduce a 409.

Ningún servicio abre conexiones ni importa código a partir de ``planned_driver``.
"""

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from typing import Any
from uuid import UUID

from django.db import IntegrityError, transaction
from django.db.models import Model, ProtectedError, Q
from django.http import HttpRequest
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from apps.audit.models import AuditEvent
from apps.audit.services import diff
from apps.catalog.validators import REASON_MIN
from apps.common.correlation import get_correlation_id
from apps.common.errors import MESSAGES, Conflict
from apps.organization.models import Company, Plant
from apps.organization.rules import first_inactive_ancestor, inactive_message

from . import access as perms
from . import configuration
from .access import AssetsAccess
from .audit import audit, scope_of, snapshot
from .integration import mark_plants_dirty
from .models import (
    MAX_DEPTH,
    NUMERIC_TYPES,
    STATE_TYPES,
    UOM_PURPOSES,
    AssetModel,
    DeviceDefinition,
    EdgeNodeDefinition,
    Equipment,
    EquipmentCapabilityValue,
    EquipmentDeviceAssociation,
    EquipmentType,
    EquipmentTypeCapability,
    LogicalSignal,
    PlantConfiguration,
    PlantConfigurationVersion,
    SignalStateMapping,
)
from .validators import canonical_raw_value

Action = AuditEvent.Action
NOT_VISIBLE = "No existe o no tienes acceso."

_DUPLICATE = "duplicate_code"
CYCLE = ("equipment_cycle", "El equipo no puede quedar dentro de su propia rama.")
DEPTH = ("max_depth", f"El árbol de equipos supera {MAX_DEPTH} niveles.")
NOT_ASSOCIATED = (
    "device_not_associated",
    "El dispositivo no está asociado al equipo de la señal.",
)
ASSOCIATION_IN_USE = (
    "association_in_use",
    "Hay señales activas que usan este dispositivo en el equipo.",
)
HAS_MAPPINGS = (
    "signal_has_mappings",
    "Desactiva los mapeos de estado antes de cambiar el propósito o el tipo de dato.",
)
TYPE_IN_USE = ("type_has_active_equipment", "No se puede desactivar: hay equipos activos del tipo.")
INACTIVE_TYPE = ("inactive_type", "El tipo de equipo está inactivo y no se asigna a equipos.")
TYPE_REFERENCED = (
    "has_dependents",
    "No se puede eliminar: el tipo tiene referencias. Desactívalo para conservar el histórico.",
)
RETIRED = ("retired_is_final", "Un registro retirado no se reactiva ni se modifica.")
CAPABILITY_IN_USE = (
    "capability_in_use",
    "La capacidad ya tiene valores: no cambian su tipo de dato ni su dimensión.",
)
RANGE_IN_USE = ("capability_in_use", "Hay equipos con valores fuera de los límites nuevos.")
SECOND_PRIMARY = ("primary_exists", "El equipo ya tiene un dispositivo principal activo.")

# Restricciones de PostgreSQL → (código estable, mensaje).
CONSTRAINTS: dict[str, tuple[str, str]] = {
    "ast_type_code_ci_uniq": (_DUPLICATE, "Ya existe un tipo con este código en la empresa."),
    "ast_cap_code_ci_uniq": (_DUPLICATE, "El tipo ya tiene una capacidad con este código."),
    "ast_eq_code_ci_uniq": (_DUPLICATE, "Ya existe un equipo con este código en la planta."),
    "ast_eq_serial_ci_uniq": (
        "duplicate_serial",
        "Ya existe un equipo con este número de serie en la planta.",
    ),
    "ast_eq_asset_tag_ci_uniq": (
        "duplicate_asset_tag",
        "Ya existe un equipo con esta placa de activo en la planta.",
    ),
    "ast_node_code_ci_uniq": (_DUPLICATE, "Ya existe un nodo con este código en la planta."),
    "ast_dev_code_ci_uniq": (_DUPLICATE, "Ya existe un dispositivo con este código en la planta."),
    "ast_sig_code_ci_uniq": (_DUPLICATE, "El equipo ya tiene una señal con este código."),
    "ast_assoc_active_uniq": (
        "duplicate_association",
        "El dispositivo ya está asociado al equipo con ese rol.",
    ),
    "ast_assoc_one_primary": SECOND_PRIMARY,
    "ast_map_raw_value_uniq": ("duplicate_raw_value", "La señal ya tiene un mapeo para ese valor."),
    "ast_eq_not_own_parent": CYCLE,
    "ast_eq_no_cycle": CYCLE,
    "ast_eq_max_depth": DEPTH,
    "ast_eq_type_active": INACTIVE_TYPE,
    "ast_type_has_active_equipment": TYPE_IN_USE,
    "ast_type_has_references": TYPE_REFERENCED,
    "ast_cap_has_references": TYPE_REFERENCED,
    "ast_retired_is_final": RETIRED,
    "ast_cap_in_use": CAPABILITY_IN_USE,
    "ast_cap_range_in_use": RANGE_IN_USE,
    "ast_sig_device_associated": NOT_ASSOCIATED,
    "ast_sig_has_mappings": HAS_MAPPINGS,
    "ast_assoc_in_use": ASSOCIATION_IN_USE,
    "ast_assoc_retired": RETIRED,
}

EQUIPMENT_TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"active", "retired"}),
    "active": frozenset({"out_of_service", "retired"}),
    "out_of_service": frozenset({"active", "retired"}),
    "retired": frozenset(),
}
NODE_TRANSITIONS: dict[str, frozenset[str]] = {
    "planned": frozenset({"installed", "retired"}),
    "installed": frozenset({"suspended", "retired"}),
    "suspended": frozenset({"installed", "retired"}),
    "retired": frozenset(),
}
DEVICE_TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"active", "retired"}),
    "active": frozenset({"suspended", "retired"}),
    "suspended": frozenset({"active", "retired"}),
    "retired": frozenset(),
}


class AssetsDenied(PermissionDenied):
    """403 con los datos que se auditan como ``assets.denied``."""

    def __init__(
        self,
        entity_type: str,
        operation: str,
        obj: Model | None = None,
        *,
        company_id: UUID | None = None,
        plant_id: UUID | None = None,
    ) -> None:
        super().__init__(MESSAGES["permission_denied"], code="permission_denied")
        self.entity_type = entity_type
        self.operation = operation
        if obj is not None:
            company_id, plant_id = scope_of(obj)
        self.company_id = company_id
        self.plant_id = plant_id
        self.entity_id = str(getattr(obj, "pk", "") or "")


def conflict(pair: tuple[str, str], **kwargs: Any) -> Conflict:
    return Conflict(pair[1], code=pair[0], **kwargs)


def field_error(name: str, message: str = NOT_VISIBLE) -> ValidationError:
    return ValidationError({name: [message]})


def _save(obj: Model, **kwargs: Any) -> None:
    try:
        with transaction.atomic():
            obj.save(**kwargs)
    except IntegrityError as error:
        diag = getattr(getattr(error, "__cause__", None), "diag", None)
        name = getattr(diag, "constraint_name", "") or ""
        raise conflict(
            CONSTRAINTS.get(
                name, ("integrity_error", "Los datos no cumplen las reglas de integridad.")
            )
        ) from None


def _assign(obj: Model, data: dict[str, Any], allowed: Iterable[str]) -> None:
    for name in allowed:
        if name in data:
            setattr(obj, name, data[name])


def _changed(obj: Any, data: dict[str, Any], name: str) -> bool:
    return name in data and getattr(data[name], "pk", None) != getattr(obj, f"{name}_id", None)


def _require(
    access: AssetsAccess, perm: str, plant: Plant, entity: str, op: str, obj: Model | None = None
) -> None:
    if not access.can_in_plant(perm, plant):
        raise AssetsDenied(entity, op, obj if obj is not None else plant)


# --- Borrador de la planta ----------------------------------------------------------------------


def lock_configuration(plant: Plant, user: Any) -> PlantConfiguration:
    """Fila de la planta bloqueada hasta el fin de la transacción."""
    PlantConfiguration.objects.get_or_create(
        plant=plant, defaults={"created_by": user, "updated_by": user}
    )
    return PlantConfiguration.objects.select_for_update(of=("self",)).get(plant=plant)


def check_plant_active(plant: Plant) -> None:
    plant = Plant.objects.select_related("site__company").get(pk=plant.pk)
    blocker = plant if not plant.is_active else first_inactive_ancestor(plant)
    if blocker is not None:
        raise Conflict(inactive_message(blocker), code="inactive_plant")


@contextmanager
def plant_write(request: HttpRequest, plant: Plant) -> Iterator[None]:
    """Transacción de una edición: planta activa, escrituras en serie y borrador con cambios."""
    with transaction.atomic():
        config = lock_configuration(plant, request.user)
        check_plant_active(plant)
        yield
        config.draft_revision += 1
        config.dirty = True
        config.updated_by = request.user  # type: ignore[assignment]
        config.save(update_fields=["draft_revision", "dirty", "updated_by", "updated_at"])


def _locked[T: Model](obj: T) -> T:
    current = type(obj)._default_manager.select_for_update(of=("self",)).filter(pk=obj.pk).first()
    if current is None:  # Otra sesión lo eliminó mientras se esperaba el bloqueo.
        raise NotFound()
    return current  # type: ignore[return-value]


def _create(request: HttpRequest, obj: AssetModel, action: str, **details: Any) -> Any:
    obj.created_by = obj.updated_by = request.user  # type: ignore[assignment]
    _save(obj)
    audit(request, action, obj, before={}, **details)
    return obj


def _update(
    request: HttpRequest,
    obj: AssetModel,
    action: str,
    before: dict[str, Any],
    reason: str = "",
    **details: Any,
) -> Any:
    obj.updated_by = request.user  # type: ignore[assignment]
    _save(obj)
    audit(request, action, obj, before=before, reason=reason, **details)
    return obj


def _set_active(
    request: HttpRequest, obj: Any, active: bool, reason: str, actions: tuple[str, str]
) -> Any:
    if obj.is_active == active:
        raise Conflict(
            "El registro ya está activo." if active else "El registro ya está inactivo.",
            code="already_active" if active else "already_inactive",
        )
    before = snapshot(obj)
    obj.is_active = active
    return _update(request, obj, actions[0 if active else 1], before, reason)


def _check_transition(
    table: dict[str, frozenset[str]], current: str, target: str, labels: dict[str, str]
) -> None:
    if current == "retired":
        raise conflict(RETIRED)
    if target not in table[current]:
        raise Conflict(
            f"No se puede pasar de «{labels[current]}» a «{labels[target]}».",
            code="invalid_transition",
        )


# --- Tipos y definiciones de capacidad -----------------------------------------------------------


def _require_types(access: AssetsAccess, company_id: UUID, op: str, obj: Any = None) -> None:
    if not access.can_in_company(perms.MANAGE_TYPES, company_id):
        entity = obj.entity_type if obj is not None else EquipmentType.entity_type
        raise AssetsDenied(entity, op, obj, company_id=company_id)


@contextmanager
def _type_write(kind: EquipmentType) -> Iterator[EquipmentType]:
    """Marca primero los borradores afectados y luego bloquea el tipo (mismo orden que equipos)."""
    with transaction.atomic():
        mark_plants_dirty(
            Equipment.objects.filter(equipment_type=kind)
            .exclude(lifecycle_status="retired")
            .values("plant_id")
        )
        yield _locked(kind)


def _active_company(company: Company) -> None:
    if not company.is_active:
        raise Conflict(
            f"La empresa «{company.code}» está inactiva y no acepta registros nuevos.",
            code="inactive_company",
        )


def create_type(request: HttpRequest, access: AssetsAccess, data: dict[str, Any]) -> EquipmentType:
    company: Company = data["company"]
    _require_types(access, company.pk, "create")
    with transaction.atomic():
        _active_company(_locked(company))
        return _create(request, EquipmentType(**data), Action.EQUIPMENT_TYPE_CREATED)


def update_type(
    request: HttpRequest, access: AssetsAccess, kind: EquipmentType, data: dict[str, Any]
) -> EquipmentType:
    _require_types(access, kind.company_id, "update", kind)
    with _type_write(kind) as locked:
        before = snapshot(locked)
        _assign(locked, data, ("name", "description"))
        return _update(request, locked, Action.EQUIPMENT_TYPE_UPDATED, before)


def set_type_active(
    request: HttpRequest, access: AssetsAccess, kind: EquipmentType, active: bool, reason: str
) -> EquipmentType:
    _require_types(access, kind.company_id, "activate" if active else "deactivate", kind)
    actions = (Action.EQUIPMENT_TYPE_ACTIVATED, Action.EQUIPMENT_TYPE_DEACTIVATED)
    with _type_write(kind) as locked:
        if (
            not active
            and locked.is_active
            and locked.equipment.filter(lifecycle_status="active").exists()
        ):
            raise conflict(TYPE_IN_USE)
        return _set_active(request, locked, active, reason, actions)


def _plural(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


def type_references(kind: EquipmentType) -> list[str]:
    """Qué impide eliminar el tipo, en palabras. Vacía solo si nunca se usó.

    Definir capacidades no es usarlo: cuentan sus valores, y solo un equipo del tipo los tiene.
    """
    found = []
    if equipment := kind.equipment.count():
        found.append(_plural(equipment, "equipo", "equipos"))
    if values := EquipmentCapabilityValue.objects.filter(equipment_type=kind).count():
        found.append(_plural(values, "valor de capacidad", "valores de capacidad"))
    published = PlantConfigurationVersion.objects.filter(
        plant__company=kind.company_id,
        snapshot__equipment_types__contains=[{"id": str(kind.pk)}],
    ).count()
    if published:
        found.append(_plural(published, "versión publicada", "versiones publicadas"))
    # Un equipo en borrador pudo tener este tipo y cambiarlo: solo queda en la auditoría.
    key = str(kind.pk)
    if not equipment and (
        AuditEvent.objects.filter(entity_type=Equipment.entity_type, company_id=kind.company_id)
        .filter(
            Q(changes__equipment_type__before=key) | Q(changes__equipment_type__after=key),
        )
        .exists()
    ):
        found.append("historial de equipos que lo usaron")
    return found


def delete_type(request: HttpRequest, access: AssetsAccess, kind: EquipmentType) -> None:
    """Borra un tipo que nunca se usó y sus capacidades: todo o nada, sin cascada.

    El bloqueo del tipo impide que entre un equipo o una capacidad a mitad del borrado. Las
    capacidades se borran de forma explícita; si PostgreSQL rechaza algo, se revierte todo,
    también la auditoría.
    """
    _require_types(access, kind.company_id, "delete", kind)
    with transaction.atomic():
        locked = _locked(kind)
        if found := type_references(locked):
            listed = " y ".join([", ".join(found[:-1]), found[-1]] if len(found) > 1 else found)
            raise Conflict(
                f"No se puede eliminar «{locked.code}» porque tiene {listed}. Desactívalo: "
                "se conserva en los históricos y no se asigna a equipos nuevos.",
                code="has_dependents",
            )
        definitions = list(locked.capabilities.select_for_update(of=("self",)).order_by("code"))
        for item in definitions:
            audit(
                request,
                Action.TYPE_CAPABILITY_DELETED,
                item,
                changes=diff(snapshot(item), {}),
                type_code=locked.code,
            )
        audit(
            request,
            Action.EQUIPMENT_TYPE_DELETED,
            locked,
            changes=diff(snapshot(locked), {}),
            deleted_capabilities=[item.code for item in definitions],
        )
        try:
            with transaction.atomic():
                for item in definitions:
                    item.delete()
                locked.delete()
        except ProtectedError, IntegrityError:
            raise conflict(TYPE_REFERENCED) from None


def _lock_type(kind: EquipmentType) -> EquipmentType:
    """Impide que el tipo se elimine o se desactive mientras se asigna a un equipo."""
    current = EquipmentType.objects.select_for_update(no_key=True).filter(pk=kind.pk).first()
    if current is None:
        raise field_error("equipment_type")
    return current


def _check_definition(item: EquipmentTypeCapability) -> None:
    errors: dict[str, list[str]] = {}
    if item.data_type not in NUMERIC_TYPES:
        for name in ("unit_dimension", "minimum_value", "maximum_value"):
            if getattr(item, name) is not None:
                errors[name] = ["Solo aplica a capacidades numéricas."]
    else:
        low, high = item.minimum_value, item.maximum_value
        if item.data_type == "integer":
            for name, value in (("minimum_value", low), ("maximum_value", high)):
                if value is not None and value != value.to_integral_value():
                    errors[name] = ["Debe ser un número entero."]
        if low is not None and high is not None and low > high:
            errors["maximum_value"] = ["El máximo debe ser mayor o igual que el mínimo."]
    if errors:
        raise ValidationError(errors)


def create_capability(
    request: HttpRequest, access: AssetsAccess, kind: EquipmentType, data: dict[str, Any]
) -> EquipmentTypeCapability:
    _require_types(access, kind.company_id, "create_capability", kind)
    with _type_write(kind) as locked:
        if not locked.is_active:
            raise conflict(INACTIVE_TYPE)
        item = EquipmentTypeCapability(equipment_type=locked, **data)
        _check_definition(item)
        return _create(request, item, Action.TYPE_CAPABILITY_CREATED, type_code=kind.code)


def update_capability(
    request: HttpRequest, access: AssetsAccess, item: EquipmentTypeCapability, data: dict[str, Any]
) -> EquipmentTypeCapability:
    kind = item.equipment_type
    _require_types(access, kind.company_id, "update", item)
    with _type_write(kind):
        item = _locked(item)
        before = snapshot(item)
        _assign(
            item,
            data,
            (
                "name",
                "description",
                "data_type",
                "unit_dimension",
                "required",
                "minimum_value",
                "maximum_value",
                "sort_order",
            ),
        )
        _check_definition(item)
        return _update(request, item, Action.TYPE_CAPABILITY_UPDATED, before, type_code=kind.code)


def set_capability_active(
    request: HttpRequest,
    access: AssetsAccess,
    item: EquipmentTypeCapability,
    active: bool,
    reason: str,
) -> EquipmentTypeCapability:
    kind = item.equipment_type
    _require_types(access, kind.company_id, "activate" if active else "deactivate", item)
    actions = (Action.TYPE_CAPABILITY_ACTIVATED, Action.TYPE_CAPABILITY_DEACTIVATED)
    with _type_write(kind):
        return _set_active(request, _locked(item), active, reason, actions)


# --- Equipos ------------------------------------------------------------------------------------

EQUIPMENT_FIELDS = (
    "name",
    "description",
    "area",
    "line",
    "parent",
    "equipment_type",
    "criticality",
    "manufacturer",
    "model",
    "serial_number",
    "asset_tag",
    "installation_date",
    "cycle_capacity",
    "cycle_capacity_uom",
    "storage_capacity",
    "storage_capacity_uom",
)


def _check_location(item: Equipment, changed: bool) -> None:
    """Área de la planta y línea del área seleccionada; activas si se asignan ahora."""
    if item.area.plant_id != item.plant_id:
        raise field_error("area")
    if item.line is not None:
        if item.line.plant_id != item.plant_id:
            raise field_error("line")
        if item.line.area_id != item.area_id:
            raise field_error("line", "La línea no pertenece al área seleccionada.")
    if changed:
        for place in (item.area, item.line):
            if place is not None and not place.is_active:
                raise Conflict(inactive_message(place), code="inactive_location")


def _check_parent(item: Equipment) -> None:
    parent = item.parent
    if parent is None:
        return
    if parent.plant_id != item.plant_id:
        raise field_error("parent")
    if parent.lifecycle_status == "retired":
        raise Conflict(
            f"El equipo «{parent.code}» está retirado y no acepta hijos.", code="retired_parent"
        )
    if parent.pk == item.pk:
        raise conflict(CYCLE)
    # Ciclos indirectos y profundidad: los decide el disparador, con la planta bloqueada.


def create_equipment(request: HttpRequest, access: AssetsAccess, data: dict[str, Any]) -> Equipment:
    plant: Plant = data["plant"]
    _require(access, perms.MANAGE_EQUIPMENT, plant, Equipment.entity_type, "create")
    with plant_write(request, plant):
        item = Equipment(**data)
        if item.equipment_type.company_id != plant.company_id:
            raise field_error("equipment_type")
        if not _lock_type(item.equipment_type).is_active:
            raise conflict(INACTIVE_TYPE)
        _check_location(item, changed=True)
        _check_parent(item)
        return _create(request, item, Action.EQUIPMENT_CREATED)


def update_equipment(
    request: HttpRequest, access: AssetsAccess, item: Equipment, data: dict[str, Any]
) -> Equipment:
    _require(access, perms.MANAGE_EQUIPMENT, item.plant, item.entity_type, "update", item)
    with plant_write(request, item.plant):
        item = _locked(item)
        before = snapshot(item)
        if item.lifecycle_status == "retired" and set(data) - {"replaced_by"}:
            raise conflict(RETIRED)
        if "replaced_by" in data:
            _check_replacement(item, data["replaced_by"])
            item.replaced_by = data["replaced_by"]
        moved = _changed(item, data, "area") or _changed(item, data, "line")
        new_parent = _changed(item, data, "parent")
        if _changed(item, data, "equipment_type"):
            _check_type_change(item, data["equipment_type"])
        _assign(item, data, EQUIPMENT_FIELDS)
        _check_location(item, changed=moved)
        if new_parent:
            _check_parent(item)
        return _update(request, item, Action.EQUIPMENT_UPDATED, before)


def _check_replacement(item: Equipment, replacement: Equipment | None) -> None:
    if replacement is None:
        return
    if item.lifecycle_status != "retired":
        raise Conflict("Solo un equipo retirado se reemplaza por otro.", code="not_retired")
    if replacement.plant_id != item.plant_id:
        raise field_error("replaced_by")
    if replacement.pk == item.pk or replacement.lifecycle_status == "retired":
        raise Conflict("El reemplazo debe ser otro equipo no retirado.", code="invalid_replacement")


def _check_type_change(item: Equipment, kind: EquipmentType) -> None:
    if item.lifecycle_status != "draft":
        raise Conflict(
            "El tipo solo cambia mientras el equipo está en borrador.", code="type_locked"
        )
    if kind.company_id != item.company_id:
        raise field_error("equipment_type")
    if not _lock_type(kind).is_active:
        raise conflict(INACTIVE_TYPE)
    if item.capability_values.exists():
        raise Conflict(
            "El equipo tiene capacidades del tipo actual. Vacíalas antes de cambiar el tipo.",
            code="capabilities_incompatible",
        )


def transition_equipment(
    request: HttpRequest, access: AssetsAccess, item: Equipment, target: str, reason: str
) -> Equipment:
    _require(access, perms.MANAGE_EQUIPMENT, item.plant, item.entity_type, "transition", item)
    with plant_write(request, item.plant):
        item = _locked(item)
        before = snapshot(item)
        labels = dict(Equipment._meta.get_field("lifecycle_status").choices)  # type: ignore[union-attr,arg-type]
        _check_transition(EQUIPMENT_TRANSITIONS, item.lifecycle_status, target, labels)
        optional = item.lifecycle_status == "draft" and target == "active"
        # El servicio también exige el mínimo: no depende de que la API haya validado antes.
        if len(reason.strip()) < REASON_MIN and (reason or not optional):
            raise field_error("reason", f"Indica el motivo (mínimo {REASON_MIN} caracteres).")
        if target == "retired" and item.children.exclude(lifecycle_status="retired").exists():
            raise Conflict(
                "No se puede retirar: tiene equipos hijos que no están retirados.",
                code="has_active_children",
            )
        previous = item.lifecycle_status
        item.lifecycle_status = target
        _update(
            request,
            item,
            Action.EQUIPMENT_TRANSITIONED,
            before,
            reason,
            from_status=previous,
            to_status=target,
        )
        if target == "active":
            report = configuration.validate(configuration.load_plant(item.plant, only=item))
            if not report.valid:
                raise invalid_configuration(
                    report, "El equipo no se puede activar: corrige su configuración."
                )
        return item


def invalid_configuration(report: configuration.Report, message: str) -> Conflict:
    return Conflict(message, code="configuration_invalid", fields=report.conflict_fields())


def replace_capabilities(
    request: HttpRequest, access: AssetsAccess, item: Equipment, rows: list[dict[str, Any]]
) -> Equipment:
    """Reemplaza el conjunto completo. Un valor inválido revierte todos.

    Los valores de definiciones ya inactivas se conservan como historial, salvo que la lista
    llegue vacía: entonces se quitan todos (paso previo para cambiar el tipo).
    """
    _require(access, perms.MANAGE_EQUIPMENT, item.plant, item.entity_type, "capabilities", item)
    with plant_write(request, item.plant):
        item = _locked(item)
        if item.lifecycle_status == "retired":
            raise conflict(RETIRED)
        definitions = {
            d.pk: d for d in item.equipment_type.capabilities.select_related("unit_dimension")
        }
        current = {
            v.definition_id: v for v in item.capability_values.select_related("definition", "uom")
        }
        before = _values_audit(current.values())
        wanted: dict[UUID, EquipmentCapabilityValue] = {}
        errors: dict[str, list[str]] = {}
        for index, row in enumerate(rows):
            problem = _build_value(item, row, definitions, current, wanted)
            if problem:
                errors[f"values[{index}]"] = [problem]
        if errors:
            raise ValidationError(errors)
        if item.lifecycle_status in configuration.PUBLISHED_EQUIPMENT:
            for definition in definitions.values():
                if definition.is_active and definition.required and definition.pk not in wanted:
                    errors[definition.code] = [
                        f"La capacidad «{definition.name}» es obligatoria en un equipo en uso."
                    ]
            if errors:
                raise ValidationError(errors)
        drop = [
            value.pk
            for key, value in current.items()
            if key not in wanted and (not rows or definitions[key].is_active)
        ]
        item.capability_values.filter(pk__in=drop).delete()
        for value in wanted.values():
            value.updated_by = request.user  # type: ignore[assignment]
            if value._state.adding:
                value.created_by = request.user  # type: ignore[assignment]
            _save(value)
        after = _values_audit(item.capability_values.select_related("definition", "uom"))
        changes = {
            key: {"before": before.get(key), "after": after.get(key)}
            for key in sorted(set(before) | set(after))
            if before.get(key) != after.get(key)
        }
        if changes:
            audit(request, Action.CAPABILITIES_REPLACED, item, changes=changes)
        return item


def _values_audit(values: Iterable[EquipmentCapabilityValue]) -> dict[str, Any]:
    return {
        value.definition.code: {
            "value": configuration.capability_value(value),
            "unit": value.uom.code if value.uom else None,
        }
        for value in values
    }


def _build_value(
    item: Equipment,
    row: dict[str, Any],
    definitions: dict[UUID, EquipmentTypeCapability],
    current: dict[UUID, EquipmentCapabilityValue],
    wanted: dict[UUID, EquipmentCapabilityValue],
) -> str | None:
    definition = definitions.get(row["definition"])
    if definition is None:
        return "La definición no pertenece al tipo del equipo."
    if definition.pk in wanted:
        return f"La capacidad «{definition.name}» está repetida."
    existing = current.get(definition.pk)
    if not definition.is_active and existing is None:
        return f"La capacidad «{definition.name}» está inactiva."
    value = existing or EquipmentCapabilityValue(
        equipment=item, definition=definition, equipment_type_id=item.equipment_type_id
    )
    raw = row["value"]
    value.value_number = raw if definition.data_type in NUMERIC_TYPES else None
    value.value_boolean = raw if definition.data_type == "boolean" else None
    value.value_text = raw if definition.data_type == "text" else None
    value.uom = row.get("uom")
    problem = configuration.definition_problem(definition, value)
    if problem is not None:
        return problem[1]
    wanted[definition.pk] = value
    return None


# --- Nodos y dispositivos ------------------------------------------------------------------------


def create_node(
    request: HttpRequest, access: AssetsAccess, data: dict[str, Any]
) -> EdgeNodeDefinition:
    plant: Plant = data["plant"]
    _require(access, perms.MANAGE_DEVICES, plant, EdgeNodeDefinition.entity_type, "create")
    with plant_write(request, plant):
        return _create(request, EdgeNodeDefinition(**data), Action.EDGE_NODE_CREATED)


def update_node(
    request: HttpRequest, access: AssetsAccess, node: EdgeNodeDefinition, data: dict[str, Any]
) -> EdgeNodeDefinition:
    _require(access, perms.MANAGE_DEVICES, node.plant, node.entity_type, "update", node)
    with plant_write(request, node.plant):
        node = _locked(node)
        if node.lifecycle_status == "retired":
            raise conflict(RETIRED)
        before = snapshot(node)
        _assign(node, data, ("name", "description", "location_description"))
        return _update(request, node, Action.EDGE_NODE_UPDATED, before)


def transition_node(
    request: HttpRequest, access: AssetsAccess, node: EdgeNodeDefinition, target: str, reason: str
) -> EdgeNodeDefinition:
    _require(access, perms.MANAGE_DEVICES, node.plant, node.entity_type, "transition", node)
    with plant_write(request, node.plant):
        node = _locked(node)
        labels = dict(node._meta.get_field("lifecycle_status").choices)  # type: ignore[union-attr,arg-type]
        _check_transition(NODE_TRANSITIONS, node.lifecycle_status, target, labels)
        if target == "retired" and node.devices.exclude(lifecycle_status="retired").exists():
            raise Conflict(
                "No se puede retirar: tiene dispositivos que no están retirados.",
                code="has_dependents",
            )
        return _transition(request, node, target, reason, Action.EDGE_NODE_TRANSITIONED)


def _transition(request: HttpRequest, obj: Any, target: str, reason: str, action: str) -> Any:
    if not reason:
        raise field_error("reason", "Indica el motivo (mínimo 10 caracteres).")
    before = snapshot(obj)
    previous = obj.lifecycle_status
    obj.lifecycle_status = target
    return _update(request, obj, action, before, reason, from_status=previous, to_status=target)


def _check_node(plant: Plant, node: EdgeNodeDefinition | None) -> None:
    if node is None:
        return
    if node.plant_id != plant.pk:
        raise field_error("edge_node")
    if node.lifecycle_status == "retired":
        raise Conflict(
            f"El nodo «{node.code}» está retirado y no acepta dispositivos.", code="retired_node"
        )


def create_device(
    request: HttpRequest, access: AssetsAccess, data: dict[str, Any]
) -> DeviceDefinition:
    plant: Plant = data["plant"]
    _require(access, perms.MANAGE_DEVICES, plant, DeviceDefinition.entity_type, "create")
    with plant_write(request, plant):
        _check_node(plant, data.get("edge_node"))
        device = DeviceDefinition(**data)
        device.profile_revision = 1 if device.connection_profile_ref else 0
        return _create(request, device, Action.DEVICE_CREATED)


def update_device(
    request: HttpRequest, access: AssetsAccess, device: DeviceDefinition, data: dict[str, Any]
) -> DeviceDefinition:
    _require(access, perms.MANAGE_DEVICES, device.plant, device.entity_type, "update", device)
    with plant_write(request, device.plant):
        device = _locked(device)
        if device.lifecycle_status == "retired":
            raise conflict(RETIRED)
        before = snapshot(device)
        if _changed(device, data, "edge_node"):
            _check_node(device.plant, data["edge_node"])
        new_ref = data.get("connection_profile_ref", device.connection_profile_ref)
        if new_ref != device.connection_profile_ref:
            device.profile_revision += 1
        _assign(
            device,
            data,
            (
                "name",
                "description",
                "edge_node",
                "planned_driver",
                "connection_profile_ref",
                "enabled_requested",
            ),
        )
        return _update(request, device, Action.DEVICE_UPDATED, before)


def transition_device(
    request: HttpRequest, access: AssetsAccess, device: DeviceDefinition, target: str, reason: str
) -> DeviceDefinition:
    _require(access, perms.MANAGE_DEVICES, device.plant, device.entity_type, "transition", device)
    with plant_write(request, device.plant):
        device = _locked(device)
        labels = dict(device._meta.get_field("lifecycle_status").choices)  # type: ignore[union-attr,arg-type]
        _check_transition(DEVICE_TRANSITIONS, device.lifecycle_status, target, labels)
        if target == "retired" and (
            device.equipment_associations.filter(is_active=True)
            .exclude(equipment__lifecycle_status="retired")
            .exists()
        ):
            raise Conflict(
                "No se puede retirar: tiene equipos asociados. Desactiva esas asociaciones.",
                code="has_dependents",
            )
        return _transition(request, device, target, reason, Action.DEVICE_TRANSITIONED)


# --- Asociaciones -------------------------------------------------------------------------------


def _check_primary(equipment: Equipment, role: str, exclude: UUID | None = None) -> None:
    if (
        role == "primary"
        and equipment.device_associations.filter(is_active=True, role="primary")
        .exclude(pk=exclude)
        .exists()
    ):
        raise conflict(SECOND_PRIMARY)


def create_association(
    request: HttpRequest, access: AssetsAccess, equipment: Equipment, data: dict[str, Any]
) -> EquipmentDeviceAssociation:
    entity = EquipmentDeviceAssociation.entity_type
    if not access.can_in_plant(perms.MANAGE_DEVICES, equipment.plant):
        raise AssetsDenied(entity, "create", equipment)
    device: DeviceDefinition = data["device"]
    with plant_write(request, equipment.plant):
        equipment = _locked(equipment)
        if device.plant_id != equipment.plant_id:
            raise field_error("device")
        if "retired" in (equipment.lifecycle_status, device.lifecycle_status):
            raise Conflict(
                "Un equipo o dispositivo retirado no admite asociaciones nuevas.",
                code="retired_is_final",
            )
        _check_primary(equipment, data["role"])
        item = EquipmentDeviceAssociation(
            plant=equipment.plant, equipment=equipment, device=device, role=data["role"]
        )
        return _create(
            request,
            item,
            Action.DEVICE_ASSOCIATION_CREATED,
            equipment_code=equipment.code,
            device_code=device.code,
        )


def _association_for_write(
    item: EquipmentDeviceAssociation,
) -> EquipmentDeviceAssociation:
    item = _locked(item)
    if not item.is_active:
        raise Conflict("La asociación ya está inactiva.", code="already_inactive")
    if item.equipment.lifecycle_status == "retired":
        raise conflict(RETIRED)
    return item


def update_association(
    request: HttpRequest,
    access: AssetsAccess,
    item: EquipmentDeviceAssociation,
    data: dict[str, Any],
) -> EquipmentDeviceAssociation:
    _require(access, perms.MANAGE_DEVICES, item.plant, item.entity_type, "update", item)
    with plant_write(request, item.plant):
        item = _association_for_write(item)
        before = snapshot(item)
        if "role" in data:
            _check_primary(item.equipment, data["role"], exclude=item.pk)
            item.role = data["role"]
        return _update(request, item, Action.DEVICE_ASSOCIATION_UPDATED, before)


def deactivate_association(
    request: HttpRequest, access: AssetsAccess, item: EquipmentDeviceAssociation, reason: str
) -> EquipmentDeviceAssociation:
    _require(access, perms.MANAGE_DEVICES, item.plant, item.entity_type, "deactivate", item)
    with plant_write(request, item.plant):
        item = _association_for_write(item)
        return _set_active(
            request,
            item,
            False,
            reason,
            (Action.DEVICE_ASSOCIATION_UPDATED, Action.DEVICE_ASSOCIATION_DEACTIVATED),
        )


# --- Señales y mapeos ---------------------------------------------------------------------------


def _check_signal(signal: LogicalSignal) -> None:
    numeric = signal.data_type in NUMERIC_TYPES
    errors: dict[str, list[str]] = {}
    if signal.purpose == "state" and signal.data_type not in STATE_TYPES:
        errors["data_type"] = ["Una señal de estado usa sí/no, entero o texto."]
    if signal.purpose == "command_request" and not signal.writable_requested:
        errors["writable_requested"] = [
            "Una solicitud de comando exige escritura solicitada. No habilita escritura PLC."
        ]
    if signal.uom is not None and not numeric:
        errors["uom"] = ["La unidad solo aplica a señales numéricas."]
    if signal.uom is not None and signal.dimensionless_reason:
        errors["dimensionless_reason"] = ["Déjala vacía si la señal tiene unidad."]
    needs_unit = numeric and signal.purpose in UOM_PURPOSES
    if signal.uom is None and needs_unit and not signal.dimensionless_reason:
        errors["uom"] = ["Indica la unidad o justifica que la magnitud es adimensional."]
    if errors:
        raise ValidationError(errors)


def _check_signal_references(signal: LogicalSignal, new_unit: bool) -> None:
    if signal.equipment.lifecycle_status == "retired":
        raise conflict(RETIRED)
    if new_unit and signal.uom is not None and not signal.uom.is_active:
        raise Conflict(
            f"La unidad «{signal.uom.code}» está inactiva y no se asigna.", code="inactive_unit"
        )
    device = signal.device_definition
    if device is None:
        return
    if device.plant_id != signal.plant_id:
        raise field_error("device_definition")
    if (
        signal.is_active
        and not signal.equipment.device_associations.filter(device=device, is_active=True).exists()
    ):
        raise conflict(NOT_ASSOCIATED)


def create_signal(
    request: HttpRequest, access: AssetsAccess, data: dict[str, Any]
) -> LogicalSignal:
    equipment: Equipment = data["equipment"]
    plant = equipment.plant
    if not access.can_in_plant(perms.MANAGE_SIGNALS, plant):
        raise AssetsDenied(LogicalSignal.entity_type, "create", equipment)
    with plant_write(request, plant):
        data = {**data, "equipment": _locked(equipment)}
        signal = LogicalSignal(plant=plant, **data)
        _check_signal(signal)
        _check_signal_references(signal, new_unit=True)
        return _create(request, signal, Action.SIGNAL_CREATED, equipment_code=equipment.code)


def update_signal(
    request: HttpRequest, access: AssetsAccess, signal: LogicalSignal, data: dict[str, Any]
) -> LogicalSignal:
    _require(access, perms.MANAGE_SIGNALS, signal.plant, signal.entity_type, "update", signal)
    with plant_write(request, signal.plant):
        signal = _locked(signal)
        before = snapshot(signal)
        new_unit = _changed(signal, data, "uom")
        identity = (signal.purpose, signal.data_type)
        _assign(
            signal,
            data,
            (
                "name",
                "description",
                "purpose",
                "data_type",
                "uom",
                "dimensionless_reason",
                "device_definition",
                "writable_requested",
                "is_required_for_operation",
            ),
        )
        _check_signal(signal)
        if (signal.purpose, signal.data_type) != identity and signal.state_mappings.filter(
            is_active=True
        ).exists():
            raise conflict(HAS_MAPPINGS)
        _check_signal_references(signal, new_unit)
        return _update(request, signal, Action.SIGNAL_UPDATED, before)


def set_signal_active(
    request: HttpRequest, access: AssetsAccess, signal: LogicalSignal, active: bool, reason: str
) -> LogicalSignal:
    op = "activate" if active else "deactivate"
    _require(access, perms.MANAGE_SIGNALS, signal.plant, signal.entity_type, op, signal)
    with plant_write(request, signal.plant):
        signal = _locked(signal)
        if active and not signal.is_active:
            signal.is_active = True
            _check_signal_references(signal, new_unit=True)
            signal.is_active = False
        return _set_active(
            request, signal, active, reason, (Action.SIGNAL_ACTIVATED, Action.SIGNAL_DEACTIVATED)
        )


def _check_mapping(signal: LogicalSignal, item: SignalStateMapping) -> None:
    from django.core.exceptions import ValidationError as DjangoValidationError

    try:
        item.raw_value = canonical_raw_value(item.raw_value, signal.data_type)
    except DjangoValidationError as error:
        raise ValidationError({"raw_value": list(error.messages)}) from None
    duplicates = signal.state_mappings.filter(is_active=True, raw_value__iexact=item.raw_value)
    if duplicates.exclude(pk=item.pk).exists():
        raise conflict(CONSTRAINTS["ast_map_raw_value_uniq"])


def create_mapping(
    request: HttpRequest, access: AssetsAccess, signal: LogicalSignal, data: dict[str, Any]
) -> SignalStateMapping:
    if not access.can_in_plant(perms.MANAGE_SIGNALS, signal.plant):
        raise AssetsDenied(SignalStateMapping.entity_type, "create", signal)
    with plant_write(request, signal.plant):
        signal = _locked(signal)
        if signal.equipment.lifecycle_status == "retired":
            raise conflict(RETIRED)
        if signal.purpose != "state":
            raise Conflict("Solo las señales de estado tienen mapeos.", code="signal_not_state")
        item = SignalStateMapping(logical_signal=signal, **data)
        _check_mapping(signal, item)
        return _create(request, item, Action.STATE_MAPPING_CREATED, signal_code=signal.code)


def update_mapping(
    request: HttpRequest, access: AssetsAccess, item: SignalStateMapping, data: dict[str, Any]
) -> SignalStateMapping:
    signal = item.logical_signal
    _require(access, perms.MANAGE_SIGNALS, signal.plant, item.entity_type, "update", item)
    with plant_write(request, signal.plant):
        signal = _locked(signal)
        item = _locked(item)
        if not item.is_active:
            raise Conflict("El mapeo está inactivo.", code="already_inactive")
        if signal.equipment.lifecycle_status == "retired":
            raise conflict(RETIRED)
        before = snapshot(item)
        _assign(item, data, ("raw_value", "state_definition", "label"))
        _check_mapping(signal, item)
        return _update(request, item, Action.STATE_MAPPING_UPDATED, before, signal_code=signal.code)


def deactivate_mapping(
    request: HttpRequest, access: AssetsAccess, item: SignalStateMapping, reason: str
) -> SignalStateMapping:
    signal = item.logical_signal
    _require(access, perms.MANAGE_SIGNALS, signal.plant, item.entity_type, "deactivate", item)
    with plant_write(request, signal.plant):
        return _set_active(
            request,
            _locked(item),
            False,
            reason,
            (Action.STATE_MAPPING_UPDATED, Action.STATE_MAPPING_DEACTIVATED),
        )


# --- Validación y publicación --------------------------------------------------------------------


def validate_configuration(
    request: HttpRequest, access: AssetsAccess, plant: Plant
) -> tuple[configuration.Report, PlantConfiguration]:
    entity = PlantConfiguration.entity_type
    _require(access, perms.VALIDATE, plant, entity, "validate")
    report = configuration.validate(configuration.load_plant(plant))
    config, _ = PlantConfiguration.objects.select_related("last_published_version").get_or_create(
        plant=plant, defaults={"created_by": request.user, "updated_by": request.user}
    )
    audit(
        request,
        Action.CONFIGURATION_VALIDATED,
        config,
        valid=report.valid,
        errors=len(report.errors),
        warnings=len(report.warnings),
        draft_revision=config.draft_revision,
    )
    return report, config


def publish_configuration(
    request: HttpRequest, access: AssetsAccess, plant: Plant, change_summary: str
) -> tuple[PlantConfigurationVersion, configuration.Report]:
    """Crea el snapshot siguiente. No sincroniza ni activa dispositivos."""
    _require(access, perms.PUBLISH, plant, PlantConfiguration.entity_type, "publish")
    with transaction.atomic():
        config = lock_configuration(plant, request.user)
        check_plant_active(plant)
        data = configuration.load_plant(plant)
        report = configuration.validate(data)
        if not report.valid:
            raise invalid_configuration(
                report, "La configuración tiene errores y no se puede publicar."
            )
        content = configuration.build_content(data)
        sha256 = configuration.content_hash(content, plant)
        last = config.last_published_version
        if last is not None and last.sha256 == sha256:
            raise Conflict("No hay cambios desde la última versión publicada.", code="no_changes")
        now = timezone.now()
        number = (last.version_number if last else 0) + 1
        if last is not None:
            PlantConfigurationVersion.objects.filter(pk=last.pk).supersede()
        version = PlantConfigurationVersion(
            plant=plant,
            version_number=number,
            snapshot=configuration.build_snapshot(content, plant, number, now),
            sha256=sha256,
            change_summary=change_summary,
            published_by=request.user,  # type: ignore[misc]
            published_at=now,
            source_draft_revision=config.draft_revision,
            correlation_id=get_correlation_id(request),
        )
        _save(version)
        config.last_published_version = version
        config.dirty = False
        config.updated_by = request.user  # type: ignore[assignment]
        config.save()
        audit(
            request,
            Action.CONFIGURATION_PUBLISHED,
            version,
            changes={
                "version_number": {
                    "before": last.version_number if last else None,
                    "after": number,
                },
                "sha256": {"before": last.sha256 if last else None, "after": sha256},
            },
            change_summary=change_summary,
            source_draft_revision=config.draft_revision,
            summary=report.summary,
            warnings=[
                {"code": item["code"], "entity_code": item["entity_code"]}
                for item in report.warnings[:200]
            ],
        )
        return version, report
