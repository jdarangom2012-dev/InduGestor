"""Servicios de escritura del catálogo: autorización, reglas, transacción y auditoría.

Las vistas solo validan el formato de la solicitud y llaman a estas funciones. Cada escritura:

1. Autoriza con ``CatalogAccess`` (403 si el registro es visible pero falta el permiso).
2. Bloquea las filas que decide (``select_for_update``) dentro de ``transaction.atomic``.
3. Aplica las reglas (estado, jerarquía, dependencias) y guarda.
4. Audita con cambios ``{campo: {before, after}}``, motivo y correlación.

PostgreSQL repite las reglas críticas (restricciones, FK compuestas, disparadores); una
violación se traduce a 409 con un código estable.
"""

from collections.abc import Iterable
from datetime import datetime
from typing import Any
from uuid import UUID

from django.db import IntegrityError, connection, transaction
from django.db.models import Model, Q
from django.http import HttpRequest
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.audit.models import AuditEvent
from apps.common.errors import MESSAGES, Conflict
from apps.organization.models import Company

from . import access as perms
from .access import CatalogAccess
from .audit import audit, changes_between, snapshot
from .dependencies import external_unit_usage, protected_dependencies
from .models import (
    AlternateCode,
    CatalogItem,
    Category,
    Material,
    MaterialCategory,
    Product,
    ProductCategory,
    ThirdParty,
    UnitOfMeasure,
)

MAX_DEPTH = 10
Action = AuditEvent.Action

# Restricciones de PostgreSQL → (código estable, mensaje).
CONSTRAINTS: dict[str, tuple[str, str]] = {
    "cat_unit_code_ci_uniq": ("duplicate_code", "Ya existe una unidad con este código."),
    "cat_unit_one_base_per_dim": (
        "base_exists",
        "La dimensión ya tiene una unidad base.",
    ),
    "cat_mcat_code_ci_uniq": (
        "duplicate_code",
        "Ya existe una categoría de materiales con este código en la empresa.",
    ),
    "cat_pcat_code_ci_uniq": (
        "duplicate_code",
        "Ya existe una categoría de productos con este código en la empresa.",
    ),
    "cat_mat_code_ci_uniq": (
        "duplicate_code",
        "Ya existe un material con este código en la empresa.",
    ),
    "cat_prod_code_ci_uniq": (
        "duplicate_code",
        "Ya existe un producto con este código en la empresa.",
    ),
    "cat_mcat_no_cycle": ("category_cycle", "La categoría no puede quedar dentro de su rama."),
    "cat_pcat_no_cycle": ("category_cycle", "La categoría no puede quedar dentro de su rama."),
    "cat_mcat_max_depth": ("max_depth", f"La jerarquía supera {MAX_DEPTH} niveles."),
    "cat_pcat_max_depth": ("max_depth", f"La jerarquía supera {MAX_DEPTH} niveles."),
    "cat_tp_code_ci_uniq": (
        "duplicate_code",
        "Ya existe un tercero con este código en la empresa.",
    ),
    "cat_alt_no_overlap": (
        "alternate_code_overlap",
        "Ese sistema y código ya están vigentes en otro registro durante ese periodo.",
    ),
}


def constraint_name(error: IntegrityError) -> str:
    diag = getattr(getattr(error, "__cause__", None), "diag", None)
    return getattr(diag, "constraint_name", "") or ""


def integrity_conflict(error: IntegrityError) -> Conflict:
    code, message = CONSTRAINTS.get(
        constraint_name(error),
        ("integrity_error", "Los datos no cumplen las reglas de integridad del catálogo."),
    )
    return Conflict(message, code=code)


class CatalogDenied(PermissionDenied):
    """403 con los datos que se auditan como ``catalog.denied``."""

    def __init__(
        self, entity_type: str, operation: str, company_id: UUID | None = None, obj: Any = None
    ):
        super().__init__(MESSAGES["permission_denied"], code="permission_denied")
        self.entity_type = entity_type
        self.operation = operation
        self.company_id = company_id
        self.entity_id = str(getattr(obj, "pk", "") or "")


def field_error(name: str, message: str) -> ValidationError:
    return ValidationError({name: [message]})


def _require(
    access: CatalogAccess, perm: str, company_id: UUID, entity: str, op: str, obj: Any = None
) -> None:
    if not access.can(perm, company_id):
        raise CatalogDenied(entity, op, company_id, obj)


def _active_company(company: Company) -> None:
    if not company.is_active:
        raise Conflict(
            f"La empresa «{company.code}» está inactiva y no acepta registros nuevos.",
            code="inactive_company",
        )


def _save(obj: Model, **kwargs: Any) -> None:
    try:
        with transaction.atomic():
            obj.save(**kwargs)
    except IntegrityError as error:
        raise integrity_conflict(error) from None


def _set_fields(obj: Model, data: dict[str, Any], allowed: Iterable[str]) -> None:
    for name in allowed:
        if name in data:
            setattr(obj, name, data[name])


def _status_change(
    request: HttpRequest, obj: Any, active: bool, reason: str, actions: tuple[str, str]
) -> Any:
    if obj.is_active == active:
        raise Conflict(
            "El registro ya está activo." if active else "El registro ya está inactivo.",
            code="already_active" if active else "already_inactive",
        )
    before = snapshot(obj)
    obj.is_active = active
    obj.updated_by = request.user
    _save(obj)
    audit(
        request,
        actions[0] if active else actions[1],
        obj,
        changes=changes_between(before, snapshot(obj)),
        reason=reason,
    )
    return obj


# --- Unidades ----------------------------------------------------------------------------------

UNIT_ACTIONS = (Action.UNIT_ACTIVATED, Action.UNIT_DEACTIVATED)
UNIT_LOCKED_WHEN_USED = ("code", "dimension", "factor", "offset", "is_base")


def unit_usage(unit: UnitOfMeasure) -> int:
    return (
        Material.objects.filter(base_uom=unit).count()
        + Product.objects.filter(Q(base_uom=unit) | Q(presentation_uom=unit)).count()
        + external_unit_usage(unit)
    )


def _require_units(access: CatalogAccess, op: str, obj: Any = None) -> None:
    if not access.can_manage_units():
        raise CatalogDenied("unit", op, None, obj)


def _check_unit_identity(data: dict[str, Any]) -> None:
    if data.get("is_base"):
        errors = {}
        if data.get("factor") != 1:
            errors["factor"] = ["La unidad base tiene factor 1."]
        if data.get("offset", 0) != 0:
            errors["offset"] = ["La unidad base tiene offset 0."]
        if errors:
            raise ValidationError(errors)


def create_unit(request: HttpRequest, access: CatalogAccess, data: dict[str, Any]) -> UnitOfMeasure:
    _require_units(access, "create")
    _check_unit_identity(data)
    with transaction.atomic():
        unit = UnitOfMeasure(created_by=request.user, updated_by=request.user, **data)
        _save(unit)
        audit(request, Action.UNIT_CREATED, unit, changes=changes_between({}, snapshot(unit)))
    return unit


def update_unit(
    request: HttpRequest, access: CatalogAccess, unit: UnitOfMeasure, data: dict[str, Any]
) -> UnitOfMeasure:
    _require_units(access, "update", unit)
    with transaction.atomic():
        unit = UnitOfMeasure.objects.select_for_update().get(pk=unit.pk)
        before = snapshot(unit)
        if "is_base" in data and data["is_base"] != unit.is_base:
            raise Conflict(
                "Cada dimensión conserva una única unidad base; no se cambia por edición.",
                code="base_change_not_allowed",
            )
        changing = [
            name
            for name in UNIT_LOCKED_WHEN_USED
            if name in data and data[name] != getattr(unit, name)
        ]
        if unit.is_base and any(name in changing for name in ("dimension", "factor", "offset")):
            raise Conflict(
                "La unidad base conserva su dimensión, factor 1 y offset 0.", code="base_unit"
            )
        if changing and unit_usage(unit):
            raise Conflict(
                "La unidad está en uso: no cambian su código, dimensión, factor, offset ni "
                "condición de base.",
                code="unit_in_use",
            )
        _set_fields(
            unit,
            data,
            ("code", "name", "symbol", "dimension", "factor", "offset", "display_decimals"),
        )
        unit.updated_by = request.user
        _save(unit)
        changes = changes_between(before, snapshot(unit))
        if changes:
            audit(request, Action.UNIT_UPDATED, unit, changes=changes)
    return unit


def set_unit_active(
    request: HttpRequest, access: CatalogAccess, unit: UnitOfMeasure, active: bool, reason: str
) -> UnitOfMeasure:
    _require_units(access, "activate" if active else "deactivate", unit)
    with transaction.atomic():
        unit = UnitOfMeasure.objects.select_for_update().get(pk=unit.pk)
        if not active and unit.is_base:
            raise Conflict("La unidad base de una dimensión no se desactiva.", code="base_unit")
        return _status_change(request, unit, active, reason, UNIT_ACTIONS)


# --- Categorías --------------------------------------------------------------------------------

CATEGORY_ACTIONS = (Action.CATEGORY_ACTIVATED, Action.CATEGORY_DEACTIVATED)


def _tree_lock(model: type[Category], company_id: UUID) -> None:
    """Mismo bloqueo consultivo que el disparador de jerarquía (migración 0002)."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_advisory_xact_lock(hashtext(%s), hashtext(%s))",
            [model._meta.db_table, str(company_id)],
        )


def ancestors_of(category: Category) -> list[Category]:
    """Del padre inmediato a la raíz (con protección contra datos circulares)."""
    chain: list[Category] = []
    seen: set[UUID] = {category.pk}
    current = category.parent
    while current is not None and current.pk not in seen and len(chain) <= MAX_DEPTH + 1:
        chain.append(current)
        seen.add(current.pk)
        current = current.parent
    return chain


def subtree_height(model: type[Category], category_id: UUID) -> int:
    height, level = 1, [category_id]
    seen = set(level)
    while level and height <= MAX_DEPTH + 1:
        children = [
            pk
            for pk in model.objects.filter(parent_id__in=level).values_list("pk", flat=True)
            if pk not in seen
        ]
        if not children:
            break
        seen.update(children)
        level = children
        height += 1
    return height


def check_parent(
    model: type[Category], category: Category | None, parent: Category | None, company_id: UUID
) -> None:
    if parent is None:
        return
    if parent.company_id != company_id:
        raise field_error("parent", "La categoría padre no existe en esta empresa.")
    if not parent.is_active:
        raise Conflict(
            f"La categoría «{parent.code}» está inactiva y no acepta hijas.",
            code="inactive_parent",
        )
    chain = [parent, *ancestors_of(parent)]
    if category is not None and any(item.pk == category.pk for item in chain):
        raise Conflict(
            "La categoría no puede quedar dentro de su propia rama.", code="category_cycle"
        )
    height = subtree_height(model, category.pk) if category is not None and category.pk else 1
    if len(chain) + height > MAX_DEPTH:
        raise Conflict(f"La jerarquía supera {MAX_DEPTH} niveles.", code="max_depth")


def create_category(
    request: HttpRequest, access: CatalogAccess, model: type[Category], data: dict[str, Any]
) -> Category:
    company: Company = data["company"]
    _require(access, perms.MANAGE_CATEGORIES, company.pk, model.entity_type, "create")
    with transaction.atomic():
        company = Company.objects.select_for_update().get(pk=company.pk)
        _active_company(company)
        _tree_lock(model, company.pk)
        parent = data.get("parent")
        if parent is not None:
            parent = model.objects.get(pk=parent.pk)
        check_parent(model, None, parent, company.pk)
        category = model(created_by=request.user, updated_by=request.user, **data)
        _save(category)
        audit(
            request,
            Action.CATEGORY_CREATED,
            category,
            changes=changes_between({}, snapshot(category)),
            catalog_type=model.catalog_type,
        )
    return category


def update_category(
    request: HttpRequest, access: CatalogAccess, category: Category, data: dict[str, Any]
) -> Category:
    model = type(category)
    _require(
        access, perms.MANAGE_CATEGORIES, category.company_id, model.entity_type, "update", category
    )
    with transaction.atomic():
        _tree_lock(model, category.company_id)
        category = model.objects.select_for_update().get(pk=category.pk)
        before = snapshot(category)
        if "parent" in data and getattr(data["parent"], "pk", None) != category.parent_id:
            parent = data["parent"]
            if parent is not None:
                parent = model.objects.get(pk=parent.pk)
            check_parent(model, category, parent, category.company_id)
        _set_fields(category, data, ("name", "description", "parent", "sort_order"))
        category.updated_by = request.user
        _save(category)
        changes = changes_between(before, snapshot(category))
        if changes:
            audit(
                request,
                Action.CATEGORY_UPDATED,
                category,
                changes=changes,
                catalog_type=model.catalog_type,
            )
    return category


def set_category_active(
    request: HttpRequest, access: CatalogAccess, category: Category, active: bool, reason: str
) -> Category:
    model = type(category)
    op = "activate" if active else "deactivate"
    _require(access, perms.MANAGE_CATEGORIES, category.company_id, model.entity_type, op, category)
    with transaction.atomic():
        _tree_lock(model, category.company_id)
        category = model.objects.select_for_update().get(pk=category.pk)
        if active and category.parent is not None and not category.parent.is_active:
            raise Conflict(
                f"La categoría padre «{category.parent.code}» está inactiva.",
                code="inactive_parent",
            )
        if not active and model.objects.filter(parent=category, is_active=True).exists():
            raise Conflict(
                "No se puede desactivar: tiene subcategorías activas.", code="has_active_children"
            )
        return _status_change(request, category, active, reason, CATEGORY_ACTIONS)


# --- Materiales y productos ----------------------------------------------------------------------

ITEM_ACTIONS: dict[type[CatalogItem], dict[str, str]] = {
    Material: {
        "created": Action.MATERIAL_CREATED,
        "updated": Action.MATERIAL_UPDATED,
        "activated": Action.MATERIAL_ACTIVATED,
        "deactivated": Action.MATERIAL_DEACTIVATED,
    },
    Product: {
        "created": Action.PRODUCT_CREATED,
        "updated": Action.PRODUCT_UPDATED,
        "activated": Action.PRODUCT_ACTIVATED,
        "deactivated": Action.PRODUCT_DEACTIVATED,
    },
}
ITEM_PERMS: dict[type[CatalogItem], str] = {
    Material: perms.MANAGE_MATERIALS,
    Product: perms.MANAGE_PRODUCTS,
}
ITEM_CATEGORY: dict[type[CatalogItem], type[Category]] = {
    Material: MaterialCategory,
    Product: ProductCategory,
}
ITEM_EDITABLE = {
    Material: (
        "name",
        "description",
        "category",
        "base_uom",
        "material_type",
        "lot_control",
        "expiry_control",
        "shelf_life_days",
    ),
    Product: (
        "name",
        "description",
        "category",
        "base_uom",
        "lot_control",
        "expiry_control",
        "shelf_life_days",
        "presentation_description",
        "presentation_quantity",
        "presentation_uom",
    ),
}


def check_item_references(
    model: type[CatalogItem],
    company_id: UUID,
    data: dict[str, Any],
    current: CatalogItem | None = None,
) -> None:
    """Categoría de la misma empresa y activa; unidades activas (solo si cambian)."""
    category = data.get("category")
    if category is not None and (current is None or category.pk != current.category_id):
        if category.company_id != company_id or not isinstance(category, ITEM_CATEGORY[model]):
            raise field_error("category", "La categoría no existe en esta empresa.")
        if not category.is_active:
            raise Conflict(
                f"La categoría «{category.code}» está inactiva y no acepta elementos nuevos.",
                code="inactive_category",
            )
    for name in ("base_uom", "presentation_uom"):
        unit = data.get(name)
        changed = unit is not None and (
            current is None or unit.pk != getattr(current, f"{name}_id")
        )
        if changed and not unit.is_active:
            raise Conflict(
                f"La unidad «{unit.code}» está inactiva y no se asigna a registros.",
                code="inactive_unit",
            )


def create_item(
    request: HttpRequest, access: CatalogAccess, model: type[CatalogItem], data: dict[str, Any]
) -> CatalogItem:
    company: Company = data["company"]
    _require(access, ITEM_PERMS[model], company.pk, model.entity_type, "create")
    with transaction.atomic():
        company = Company.objects.select_for_update().get(pk=company.pk)
        _active_company(company)
        check_item_references(model, company.pk, data)
        item = model(created_by=request.user, updated_by=request.user, **data)
        _save(item)
        audit(
            request,
            ITEM_ACTIONS[model]["created"],
            item,
            changes=changes_between({}, snapshot(item)),
        )
    return item


def update_item(
    request: HttpRequest, access: CatalogAccess, item: CatalogItem, data: dict[str, Any]
) -> CatalogItem:
    model = type(item)
    _require(access, ITEM_PERMS[model], item.company_id, model.entity_type, "update", item)
    with transaction.atomic():
        item = model.objects.select_for_update().get(pk=item.pk)
        before = snapshot(item)
        check_item_references(model, item.company_id, data, item)
        new_uom = data.get("base_uom")
        if new_uom is not None and new_uom.pk != item.base_uom_id:
            blocking = protected_dependencies(item)
            if blocking:
                raise Conflict(
                    "La unidad base no puede cambiar: el elemento ya tiene registros que la usan.",
                    code="base_uom_locked",
                )
        _set_fields(item, data, ITEM_EDITABLE[model])
        item.updated_by = request.user
        _save(item)
        changes = changes_between(before, snapshot(item))
        if changes:
            audit(request, ITEM_ACTIONS[model]["updated"], item, changes=changes)
    return item


def set_item_active(
    request: HttpRequest, access: CatalogAccess, item: CatalogItem, active: bool, reason: str
) -> CatalogItem:
    model = type(item)
    op = "activate" if active else "deactivate"
    _require(access, ITEM_PERMS[model], item.company_id, model.entity_type, op, item)
    actions = (ITEM_ACTIONS[model]["activated"], ITEM_ACTIONS[model]["deactivated"])
    with transaction.atomic():
        item = model.objects.select_for_update().get(pk=item.pk)
        return _status_change(request, item, active, reason, actions)


# --- Códigos alternos ---------------------------------------------------------------------------


def _owner_kind(owner: CatalogItem) -> str:
    return (
        AlternateCode.Kind.MATERIAL if isinstance(owner, Material) else AlternateCode.Kind.PRODUCT
    )


def overlapping_codes(
    company_id: UUID,
    kind: str,
    system: str,
    code: str,
    start: datetime,
    end: datetime | None,
    exclude: UUID | None = None,
) -> Any:
    """Códigos activos con el mismo sistema y código cuya vigencia se cruza con [start, end)."""
    queryset = AlternateCode.objects.filter(
        company_id=company_id,
        catalog_type=kind,
        system__iexact=system,
        code__iexact=code,
        is_active=True,
    ).filter(Q(valid_until__isnull=True) | Q(valid_until__gt=start))
    if end is not None:
        queryset = queryset.filter(
            Q(valid_from__lt=end) | Q(valid_from__isnull=True, created_at__lt=end)
        )
    if exclude is not None:
        queryset = queryset.exclude(pk=exclude)
    return queryset


def _check_validity(start: datetime, end: datetime | None) -> None:
    if end is not None and end <= start:
        raise field_error("valid_until", "La vigencia debe terminar después de su inicio.")


def create_alternate_code(
    request: HttpRequest, access: CatalogAccess, owner: CatalogItem, data: dict[str, Any]
) -> AlternateCode:
    model = type(owner)
    _require(access, ITEM_PERMS[model], owner.company_id, "alternate_code", "create", owner)
    with transaction.atomic():
        owner = model.objects.select_for_update().get(pk=owner.pk)
        if not owner.is_active:
            raise Conflict(
                "El registro está inactivo y no acepta códigos alternos nuevos.",
                code="inactive_owner",
            )
        start = data.get("valid_from") or timezone.now()
        _check_validity(start, data.get("valid_until"))
        kind = _owner_kind(owner)
        if overlapping_codes(
            owner.company_id, kind, data["system"], data["code"], start, data.get("valid_until")
        ).exists():
            raise Conflict(CONSTRAINTS["cat_alt_no_overlap"][1], code="alternate_code_overlap")
        code = AlternateCode(
            company_id=owner.company_id,
            catalog_type=kind,
            material=owner if kind == AlternateCode.Kind.MATERIAL else None,
            product=owner if kind == AlternateCode.Kind.PRODUCT else None,
            created_by=request.user,
            updated_by=request.user,
            **data,
        )
        _save(code)
        audit(
            request,
            Action.ALTERNATE_CODE_CREATED,
            code,
            changes=changes_between({}, snapshot(code)),
            owner_code=owner.code,
        )
    return code


def update_alternate_code(
    request: HttpRequest, access: CatalogAccess, code: AlternateCode, data: dict[str, Any]
) -> AlternateCode:
    owner = code.owner
    _require(access, ITEM_PERMS[type(owner)], code.company_id, "alternate_code", "update", code)
    with transaction.atomic():
        code = AlternateCode.objects.select_for_update().get(pk=code.pk)
        if not code.is_active:
            raise Conflict("El código alterno está inactivo.", code="already_inactive")
        before = snapshot(code)
        _set_fields(code, data, ("system", "code", "valid_from", "valid_until"))
        start = code.valid_from or code.created_at
        _check_validity(start, code.valid_until)
        if overlapping_codes(
            code.company_id,
            code.catalog_type,
            code.system,
            code.code,
            start,
            code.valid_until,
            code.pk,
        ).exists():
            raise Conflict(CONSTRAINTS["cat_alt_no_overlap"][1], code="alternate_code_overlap")
        code.updated_by = request.user
        _save(code)
        changes = changes_between(before, snapshot(code))
        if changes:
            audit(
                request, Action.ALTERNATE_CODE_UPDATED, code, changes=changes, owner_code=owner.code
            )
    return code


def deactivate_alternate_code(
    request: HttpRequest, access: CatalogAccess, code: AlternateCode, reason: str
) -> AlternateCode:
    owner = code.owner
    _require(access, ITEM_PERMS[type(owner)], code.company_id, "alternate_code", "deactivate", code)
    with transaction.atomic():
        code = AlternateCode.objects.select_for_update().get(pk=code.pk)
        if not code.is_active:
            raise Conflict("El código alterno ya está inactivo.", code="already_inactive")
        before = snapshot(code)
        code.is_active = False
        code.updated_by = request.user
        _save(code)
        audit(
            request,
            Action.ALTERNATE_CODE_DEACTIVATED,
            code,
            changes=changes_between(before, snapshot(code)),
            reason=reason,
            owner_code=owner.code,
        )
    return code


# --- Terceros (Sprint 08) ------------------------------------------------------------------------

THIRD_PARTY_ACTIONS = (Action.THIRD_PARTY_ACTIVATED, Action.THIRD_PARTY_DEACTIVATED)
THIRD_PARTY_FIELDS = ("name", "person_type", "tax_id", "country")


def create_third_party(
    request: HttpRequest, access: CatalogAccess, data: dict[str, Any]
) -> ThirdParty:
    company: Company = data["company"]
    _require(access, perms.MANAGE_THIRD_PARTIES, company.pk, ThirdParty.entity_type, "create")
    with transaction.atomic():
        company = Company.objects.select_for_update().get(pk=company.pk)
        _active_company(company)
        party = ThirdParty(created_by=request.user, updated_by=request.user, **data)
        _save(party)
        audit(
            request,
            Action.THIRD_PARTY_CREATED,
            party,
            changes=changes_between({}, snapshot(party)),
        )
    return party


def update_third_party(
    request: HttpRequest, access: CatalogAccess, party: ThirdParty, data: dict[str, Any]
) -> ThirdParty:
    _require(
        access, perms.MANAGE_THIRD_PARTIES, party.company_id, party.entity_type, "update", party
    )
    with transaction.atomic():
        party = ThirdParty.objects.select_for_update().get(pk=party.pk)
        before = snapshot(party)
        _set_fields(party, data, THIRD_PARTY_FIELDS)
        party.updated_by = request.user
        _save(party)
        changes = changes_between(before, snapshot(party))
        if changes:
            audit(request, Action.THIRD_PARTY_UPDATED, party, changes=changes)
    return party


def set_third_party_active(
    request: HttpRequest, access: CatalogAccess, party: ThirdParty, active: bool, reason: str
) -> ThirdParty:
    op = "activate" if active else "deactivate"
    _require(access, perms.MANAGE_THIRD_PARTIES, party.company_id, party.entity_type, op, party)
    with transaction.atomic():
        party = ThirdParty.objects.select_for_update().get(pk=party.pk)
        return _status_change(request, party, active, reason, THIRD_PARTY_ACTIONS)
