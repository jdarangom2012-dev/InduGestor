"""Servicios de escritura de recetas: autorización, reglas, transacción y auditoría.

Cada escritura de una versión bloquea primero su fila y comprueba el estado dentro de la misma
transacción. PostgreSQL repite las reglas críticas (estado, inmutabilidad, vigencias, hijos solo en
borrador); una violación se traduce a 409 con un código estable.
"""

import hashlib
from collections.abc import Iterable
from datetime import date
from typing import Any
from uuid import UUID

from django.db import IntegrityError, transaction
from django.db.models import Max, Model, Sum
from django.http import HttpRequest
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from apps.audit.models import AuditEvent
from apps.common.errors import MESSAGES, Conflict
from apps.organization.models import Company

from . import access as perms
from .access import RecipesAccess
from .audit import audit, snapshot
from .hashing import content_hash, fixed
from .models import (
    ATTACHMENT_MAX_BYTES,
    ATTACHMENTS_TOTAL_MAX_BYTES,
    HASH_SCHEMA,
    MAX_ATTACHMENTS,
    ApprovalDecision,
    DecisionType,
    ProcessParameter,
    Recipe,
    RecipeAttachment,
    RecipeComponent,
    RecipePolicy,
    RecipeType,
    RecipeVersion,
    VersionStatus,
)
from .validation import Issue, issues, line_errors, structure_errors

Action = AuditEvent.Action
NOT_VISIBLE = "No existe o no tienes acceso."

_DUPLICATE = "duplicate_code"
NOT_DRAFT = ("version_not_draft", "Solo una versión en borrador se modifica.")
IMMUTABLE = (
    "version_immutable",
    "La versión ya no es un borrador: su contenido es inmutable. Clónala para cambiarla.",
)
OVERLAP = (
    "effective_overlap",
    (
        "La vigencia se solapa con otra versión aprobada de la misma receta. Obsoleta la anterior o "
        "ajusta la vigencia del borrador."
    ),
)

# Restricciones de PostgreSQL → (código estable, mensaje).
CONSTRAINTS: dict[str, tuple[str, str]] = {
    "rcp_type_code_ci_uniq": (_DUPLICATE, "Ya existe un tipo de receta con este código."),
    "rcp_recipe_code_ci_uniq": (_DUPLICATE, "Ya existe una receta con este código en la empresa."),
    "rcp_param_code_ci_uniq": (_DUPLICATE, "El código de parámetro se repite en la versión."),
    "rcp_ver_no_uniq": ("version_conflict", "Otra versión se creó al mismo tiempo. Reintenta."),
    "rcp_comp_line_uniq": ("duplicate_line", "El número de línea se repite."),
    "rcp_comp_one_balance": ("multiple_balance_lines", "Solo una línea puede ser de balance."),
    "rcp_comp_distinguishable": (
        "indistinguishable_lines",
        "Dos líneas con el mismo material, fase y secuencia no se distinguen.",
    ),
    "rcp_att_sha_uniq": ("duplicate_attachment", "Ese archivo ya está adjunto a la versión."),
    "rcp_ver_no_overlap": OVERLAP,
    "rcp_ver_transition": ("invalid_transition", "La transición de estado no es válida."),
    "rcp_ver_immutable": IMMUTABLE,
    "rcp_child_not_draft": NOT_DRAFT,
    "rcp_identity_immutable": (
        "immutable_field",
        "El código, la empresa, el producto y el tipo no cambian después de crear el registro.",
    ),
    "rcp_ver_effective_range": (
        "invalid_effective_range",
        "La vigencia final no puede ser anterior a la inicial.",
    ),
    "rcp_ver_scale_range": (
        "invalid_scale_range",
        "La cantidad mínima a escalar no puede superar la máxima.",
    ),
    "rcp_param_range": ("invalid_parameter_range", "Se requiere mínimo ≤ objetivo ≤ máximo."),
}

TRANSITIONS: dict[str, frozenset[str]] = {
    VersionStatus.DRAFT: frozenset({VersionStatus.IN_REVIEW}),
    VersionStatus.IN_REVIEW: frozenset(
        {VersionStatus.APPROVED, VersionStatus.DRAFT, VersionStatus.REJECTED}
    ),
    VersionStatus.APPROVED: frozenset({VersionStatus.OBSOLETE}),
    VersionStatus.REJECTED: frozenset(),
    VersionStatus.OBSOLETE: frozenset(),
}

HEADER_FIELDS = (
    "base_quantity",
    "base_uom",
    "expected_yield_percent",
    "min_scale_quantity",
    "max_scale_quantity",
    "effective_from",
    "effective_to",
    "change_summary",
)


class RecipesDenied(PermissionDenied):
    """403 con los datos que se auditan como ``recipes.denied``."""

    def __init__(
        self,
        entity_type: str,
        operation: str,
        obj: Model | None = None,
        *,
        company_id: UUID | None = None,
        code: str = "permission_denied",
        message: str | None = None,
    ) -> None:
        super().__init__(message or MESSAGES["permission_denied"], code=code)
        self.entity_type = entity_type
        self.operation = operation
        self.company_id = getattr(obj, "company_id", None) or company_id
        self.entity_id = str(getattr(obj, "pk", "") or "")


def conflict(pair: tuple[str, str], **kwargs: Any) -> Conflict:
    return Conflict(pair[1], code=pair[0], **kwargs)


def _constraint(error: IntegrityError) -> str:
    diag = getattr(getattr(error, "__cause__", None), "diag", None)
    return getattr(diag, "constraint_name", "") or ""


def _save(obj: Model, **kwargs: Any) -> None:
    try:
        with transaction.atomic():
            obj.save(**kwargs)
    except IntegrityError as error:
        raise _integrity(error) from None


def _integrity(error: IntegrityError) -> Conflict:
    return conflict(
        CONSTRAINTS.get(
            _constraint(error),
            ("integrity_error", "Los datos no cumplen las reglas de integridad."),
        )
    )


def _require(
    access: RecipesAccess, perm: str, obj: Any, op: str, company_id: UUID | None = None
) -> None:
    company = company_id if company_id is not None else obj.company_id
    if not access.can(perm, company):
        entity = getattr(obj, "entity_type", "") if obj is not None else ""
        raise RecipesDenied(entity, op, obj, company_id=company)


def _locked[T: Model](obj: T) -> T:
    current = type(obj)._default_manager.select_for_update(of=("self",)).filter(pk=obj.pk).first()
    if current is None:
        raise NotFound()
    return current  # type: ignore[return-value]


def _active_company(company: Company) -> None:
    if not company.is_active:
        raise Conflict(
            f"La empresa «{company.code}» está inactiva y no acepta registros nuevos.",
            code="inactive_company",
        )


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
    obj.updated_by = request.user
    _save(obj)
    audit(request, actions[0 if active else 1], obj, before=before, reason=reason)
    return obj


def issues_error(found: list[Issue], message: str) -> Conflict:
    fields: dict[str, list[str]] = {}
    for issue in found:
        key = f"components.{issue.line_no}" if issue.line_no is not None else issue.code
        fields.setdefault(key, []).append(issue.message)
    codes = {issue.code for issue in found}
    return Conflict(
        message, code=codes.pop() if len(codes) == 1 else "invalid_content", fields=fields
    )


# --- Tipos de receta ----------------------------------------------------------------------------

TYPE_FIELDS = (
    "name",
    "description",
    "sum_rule",
    "sum_tolerance_percent",
    "allow_repeated_materials",
)


def create_type(request: HttpRequest, access: RecipesAccess, data: dict[str, Any]) -> RecipeType:
    company: Company = data["company"]
    _require(access, perms.MANAGE_TYPES, None, "create", company.pk)
    with transaction.atomic():
        _active_company(company)
        obj = RecipeType(
            company=company, code=data["code"], created_by=request.user, updated_by=request.user
        )
        for name in TYPE_FIELDS:
            if name in data:
                setattr(obj, name, data[name])
        _save(obj)
        audit(request, Action.RECIPE_TYPE_CREATED, obj, before={})
    return obj


def update_type(
    request: HttpRequest, access: RecipesAccess, obj: RecipeType, data: dict[str, Any]
) -> RecipeType:
    _require(access, perms.MANAGE_TYPES, obj, "update")
    with transaction.atomic():
        obj = _locked(obj)
        before = snapshot(obj)
        for name in TYPE_FIELDS:
            if name in data:
                setattr(obj, name, data[name])
        obj.updated_by = request.user  # type: ignore[assignment]
        _save(obj)
        audit(request, Action.RECIPE_TYPE_UPDATED, obj, before=before)
    return obj


def set_type_active(
    request: HttpRequest, access: RecipesAccess, obj: RecipeType, active: bool, reason: str
) -> RecipeType:
    _require(access, perms.MANAGE_TYPES, obj, "activate" if active else "deactivate")
    with transaction.atomic():
        obj = _locked(obj)
        if active:
            _active_company(obj.company)
        return _set_active(  # type: ignore[no-any-return]
            request,
            obj,
            active,
            reason,
            (Action.RECIPE_TYPE_ACTIVATED, Action.RECIPE_TYPE_DEACTIVATED),
        )


# --- Recetas ------------------------------------------------------------------------------------


def create_recipe(request: HttpRequest, access: RecipesAccess, data: dict[str, Any]) -> Recipe:
    company: Company = data["company"]
    _require(access, perms.CREATE, None, "create", company.pk)
    product, kind = data["product"], data["recipe_type"]
    if product.company_id != company.pk:
        raise ValidationError({"product": [NOT_VISIBLE]})
    if kind.company_id != company.pk:
        raise ValidationError({"recipe_type": [NOT_VISIBLE]})
    with transaction.atomic():
        _active_company(company)
        if not product.is_active:
            raise Conflict("El producto está inactivo.", code="inactive_product")
        if not kind.is_active:
            raise Conflict("El tipo de receta está inactivo.", code="inactive_recipe_type")
        obj = Recipe(
            company=company,
            code=data["code"],
            name=data["name"],
            description=data.get("description", ""),
            product=product,
            recipe_type=kind,
            created_by=request.user,
            updated_by=request.user,
        )
        _save(obj)
        audit(request, Action.RECIPE_CREATED, obj, before={})
    return obj


def update_recipe(
    request: HttpRequest, access: RecipesAccess, obj: Recipe, data: dict[str, Any]
) -> Recipe:
    _require(access, perms.CREATE, obj, "update")
    with transaction.atomic():
        obj = _locked(obj)
        before = snapshot(obj)
        for name in ("name", "description"):
            if name in data:
                setattr(obj, name, data[name])
        obj.updated_by = request.user  # type: ignore[assignment]
        _save(obj)
        audit(request, Action.RECIPE_UPDATED, obj, before=before)
    return obj


def set_recipe_active(
    request: HttpRequest, access: RecipesAccess, obj: Recipe, active: bool, reason: str
) -> Recipe:
    _require(access, perms.CREATE, obj, "activate" if active else "deactivate")
    with transaction.atomic():
        obj = _locked(obj)
        return _set_active(  # type: ignore[no-any-return]
            request, obj, active, reason, (Action.RECIPE_ACTIVATED, Action.RECIPE_DEACTIVATED)
        )


# --- Versiones: borrador ------------------------------------------------------------------------


def _touch(version: RecipeVersion, user: Any) -> None:
    """Registra al usuario como editor del contenido (separación de funciones)."""
    key = str(user.pk)
    if key not in version.editor_ids:
        version.editor_ids = [*version.editor_ids, key]
    version.updated_by = user


def _check_header(version: RecipeVersion) -> None:
    if version.base_uom_id and not version.base_uom.is_active:
        raise ValidationError({"base_uom": ["La unidad está inactiva."]})


def _next_number(recipe: Recipe) -> int:
    current = recipe.versions.aggregate(last=Max("version_no"))["last"] or 0
    return int(current) + 1


def create_version(
    request: HttpRequest, access: RecipesAccess, recipe: Recipe, data: dict[str, Any]
) -> RecipeVersion:
    _require(access, perms.CREATE, recipe, "create_version")
    with transaction.atomic():
        recipe = _locked(recipe)
        if not recipe.is_active:
            raise Conflict("La receta está inactiva.", code="inactive_recipe")
        version = RecipeVersion(
            company_id=recipe.company_id,
            recipe=recipe,
            version_no=_next_number(recipe),
            created_by=request.user,
        )
        for name in HEADER_FIELDS:
            if name in data:
                setattr(version, name, data[name])
        _check_header(version)
        _touch(version, request.user)
        _save(version)
        audit(request, Action.RECIPE_VERSION_CREATED, version, before={})
    return version


def clone_version(
    request: HttpRequest, access: RecipesAccess, source: RecipeVersion, data: dict[str, Any]
) -> RecipeVersion:
    """Nuevo borrador con el contenido de ``source`` (cualquier estado)."""
    _require(access, perms.CREATE, source, "clone")
    with transaction.atomic():
        recipe = _locked(source.recipe)
        if not recipe.is_active:
            raise Conflict("La receta está inactiva.", code="inactive_recipe")
        # Bloquea y recarga la fuente: una edición en curso (que bloquea la versión, también por
        # el disparador de los hijos) termina antes de copiar, y se copia lo confirmado.
        source = _locked(source)
        version = RecipeVersion(
            company_id=recipe.company_id,
            recipe=recipe,
            version_no=_next_number(recipe),
            created_by=request.user,
            cloned_from=source,
        )
        for name in HEADER_FIELDS:
            setattr(version, name, getattr(source, name))
        version.change_summary = ""
        for name in ("effective_from", "effective_to", "change_summary"):
            if name in data:
                setattr(version, name, data[name])
        _check_header(version)
        _touch(version, request.user)
        _save(version)
        try:
            RecipeComponent.objects.bulk_create(
                RecipeComponent(
                    company_id=version.company_id,
                    version=version,
                    **{
                        name: getattr(item, name)
                        for name in (
                            "line_no",
                            "sequence",
                            "phase",
                            "material_id",
                            "quantity",
                            "uom_id",
                            "tolerance_mode",
                            "lower_tolerance",
                            "upper_tolerance",
                            "optional",
                            "is_balance",
                        )
                    },
                )
                for item in source.components.all()
            )
            ProcessParameter.objects.bulk_create(
                ProcessParameter(
                    company_id=version.company_id,
                    version=version,
                    **{
                        name: getattr(item, name)
                        for name in (
                            "code",
                            "name",
                            "equipment_type_id",
                            "target",
                            "min_value",
                            "max_value",
                            "uom_id",
                        )
                    },
                )
                for item in source.parameters.all()
            )
            RecipeAttachment.objects.bulk_create(
                RecipeAttachment(
                    company_id=version.company_id,
                    version=version,
                    created_by=request.user,
                    **{
                        name: getattr(item, name)
                        for name in (
                            "file_name",
                            "document_type",
                            "content_type",
                            "size",
                            "sha256",
                            "is_binding",
                            "content",
                        )
                    },
                )
                for item in source.attachments.all()
            )
        except IntegrityError as error:
            raise _integrity(error) from None
        audit(
            request,
            Action.RECIPE_VERSION_CLONED,
            version,
            before={},
            source_version=str(source.pk),
            source_version_no=source.version_no,
        )
    return version


def _draft(version: RecipeVersion) -> RecipeVersion:
    version = _locked(version)
    if version.status != VersionStatus.DRAFT:
        raise conflict(NOT_DRAFT)
    return version


def update_version(
    request: HttpRequest, access: RecipesAccess, version: RecipeVersion, data: dict[str, Any]
) -> RecipeVersion:
    _require(access, perms.EDIT_DRAFT, version, "update")
    with transaction.atomic():
        version = _draft(version)
        before = snapshot(version)
        for name in HEADER_FIELDS:
            if name in data:
                setattr(version, name, data[name])
        _check_header(version)
        uom_changed = "base_uom" in data and before.get("base_uom") != str(version.base_uom_id)
        _touch(version, request.user)
        _save(version)
        if uom_changed:
            _check_lines(version, list(_components(version)))
        audit(request, Action.RECIPE_VERSION_UPDATED, version, before=before)
    return version


def _components(version: RecipeVersion) -> Iterable[RecipeComponent]:
    return version.components.select_related("material__base_uom", "uom").order_by("line_no")


def _check_lines(version: RecipeVersion, items: list[RecipeComponent]) -> None:
    found: list[Issue] = []
    for item in items:
        found.extend(line_errors(version, item))
    found.extend(structure_errors(items, version.recipe.recipe_type.policy()))
    if found:
        raise issues_error(found, "Revisa los componentes.")


def _component_summary(items: Iterable[RecipeComponent]) -> list[dict[str, Any]]:
    return [
        {
            "line_no": item.line_no,
            "material": item.material.code,
            "quantity": fixed(item.quantity),
            "uom": item.uom.code,
            "phase": item.phase,
            "sequence": item.sequence,
            "tolerance_mode": item.tolerance_mode,
            "lower_tolerance": fixed(item.lower_tolerance),
            "upper_tolerance": fixed(item.upper_tolerance),
            "optional": item.optional,
            "is_balance": item.is_balance,
        }
        for item in items
    ]


def replace_components(
    request: HttpRequest, access: RecipesAccess, version: RecipeVersion, rows: list[dict[str, Any]]
) -> RecipeVersion:
    """Reemplaza todas las líneas en una transacción: o se guardan todas o ninguna."""
    _require(access, perms.EDIT_DRAFT, version, "replace_components")
    with transaction.atomic():
        version = _draft(version)
        before = _component_summary(_components(version))
        items = [
            RecipeComponent(company_id=version.company_id, version=version, **row) for row in rows
        ]
        for item in items:
            if item.material.company_id != version.company_id:
                raise ValidationError({"components": [NOT_VISIBLE]})
        _check_lines(version, items)
        try:
            with transaction.atomic():
                version.components.all().delete()
                RecipeComponent.objects.bulk_create(items)
        except IntegrityError as error:
            raise _integrity(error) from None
        _touch(version, request.user)
        _save(version)
        after = _component_summary(items)
        if before != after:
            audit(
                request,
                Action.RECIPE_COMPONENTS_REPLACED,
                version,
                changes={"components": {"before": before, "after": after}},
                lines=len(items),
            )
    return version


def _parameter_summary(items: Iterable[ProcessParameter]) -> list[dict[str, Any]]:
    return [
        {
            "code": item.code,
            "name": item.name,
            "equipment_type": item.equipment_type.code if item.equipment_type else None,
            "target": fixed(item.target),
            "min": fixed(item.min_value),
            "max": fixed(item.max_value),
            "uom": item.uom.code if item.uom else None,
        }
        for item in items
    ]


def replace_parameters(
    request: HttpRequest, access: RecipesAccess, version: RecipeVersion, rows: list[dict[str, Any]]
) -> RecipeVersion:
    _require(access, perms.EDIT_DRAFT, version, "replace_parameters")
    with transaction.atomic():
        version = _draft(version)
        before = _parameter_summary(
            version.parameters.select_related("equipment_type", "uom").order_by("code")
        )
        items = [
            ProcessParameter(company_id=version.company_id, version=version, **row) for row in rows
        ]
        seen: set[str] = set()
        for item in items:
            kind = item.equipment_type
            if kind is not None and kind.company_id != version.company_id:
                raise ValidationError({"parameters": [NOT_VISIBLE]})
            if kind is not None and not kind.is_active:
                raise Conflict(
                    f"El tipo de equipo {kind.code} está inactivo.", code="inactive_equipment_type"
                )
            if item.uom is not None and not item.uom.is_active:
                raise Conflict(f"La unidad {item.uom.code} está inactiva.", code="inactive_unit")
            if item.code.lower() in seen:
                raise conflict(CONSTRAINTS["rcp_param_code_ci_uniq"])
            seen.add(item.code.lower())
            if not item.min_value <= item.target <= item.max_value:
                raise Conflict(
                    f"Parámetro {item.code}: se requiere mínimo ≤ objetivo ≤ máximo.",
                    code="invalid_parameter_range",
                )
        try:
            with transaction.atomic():
                version.parameters.all().delete()
                ProcessParameter.objects.bulk_create(items)
        except IntegrityError as error:
            raise _integrity(error) from None
        _touch(version, request.user)
        _save(version)
        after = _parameter_summary(sorted(items, key=lambda item: item.code.lower()))
        if before != after:
            audit(
                request,
                Action.RECIPE_PARAMETERS_REPLACED,
                version,
                changes={"parameters": {"before": before, "after": after}},
                parameters=len(items),
            )
    return version


# --- Adjuntos -----------------------------------------------------------------------------------

ALLOWED_FILES: dict[str, tuple[str, bytes | None]] = {
    ".pdf": ("application/pdf", b"%PDF-"),
    ".png": ("image/png", b"\x89PNG\r\n\x1a\n"),
    ".jpg": ("image/jpeg", b"\xff\xd8\xff"),
    ".jpeg": ("image/jpeg", b"\xff\xd8\xff"),
    ".txt": ("text/plain; charset=utf-8", None),
    ".csv": ("text/csv; charset=utf-8", None),
}


def check_file(name: str, content: bytes) -> str:
    """Valida extensión, tamaño y contenido. Devuelve el tipo de contenido que se servirá."""
    lowered = name.lower()
    extension = lowered[lowered.rfind(".") :] if "." in lowered else ""
    if extension not in ALLOWED_FILES:
        allowed = ", ".join(sorted(ALLOWED_FILES))
        raise ValidationError({"file": [f"Tipo de archivo no permitido. Usa: {allowed}."]})
    if not content:
        raise ValidationError({"file": ["El archivo está vacío."]})
    if len(content) > ATTACHMENT_MAX_BYTES:
        raise ValidationError({"file": ["El archivo supera 10 MB."]})
    content_type, magic = ALLOWED_FILES[extension]
    if magic is not None and not content.startswith(magic):
        raise ValidationError({"file": ["El contenido no corresponde a la extensión."]})
    if magic is None:
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError:
            raise ValidationError({"file": ["El texto debe estar en UTF-8."]}) from None
        if "\x00" in text:
            raise ValidationError({"file": ["El contenido no corresponde a la extensión."]})
    return content_type


def add_attachment(
    request: HttpRequest,
    access: RecipesAccess,
    version: RecipeVersion,
    *,
    file_name: str,
    content: bytes,
    document_type: str,
    is_binding: bool,
) -> RecipeAttachment:
    _require(access, perms.EDIT_DRAFT, version, "add_attachment")
    content_type = check_file(file_name, content)
    with transaction.atomic():
        version = _draft(version)
        if version.attachments.count() >= MAX_ATTACHMENTS:
            raise Conflict(
                f"La versión ya tiene {MAX_ATTACHMENTS} adjuntos.", code="too_many_attachments"
            )
        used = version.attachments.aggregate(total=Sum("size"))["total"] or 0
        if used + len(content) > ATTACHMENTS_TOTAL_MAX_BYTES:
            raise Conflict(
                "Los adjuntos de la versión superarían "
                f"{ATTACHMENTS_TOTAL_MAX_BYTES // (1024 * 1024)} MB en total.",
                code="attachments_too_large",
            )
        item = RecipeAttachment(
            company_id=version.company_id,
            version=version,
            file_name=file_name,
            document_type=document_type,
            content_type=content_type,
            size=len(content),
            sha256=hashlib.sha256(content).hexdigest(),
            is_binding=is_binding,
            content=content,
            created_by=request.user,
        )
        _save(item)
        _touch(version, request.user)
        _save(version)
        audit(
            request,
            Action.RECIPE_ATTACHMENT_ADDED,
            version,
            changes={},
            attachment=str(item.pk),
            file_name=file_name,
            sha256=item.sha256,
            is_binding=is_binding,
            document_type=document_type,
        )
    return item


def remove_attachment(request: HttpRequest, access: RecipesAccess, item: RecipeAttachment) -> None:
    version = item.version
    _require(access, perms.EDIT_DRAFT, version, "remove_attachment")
    with transaction.atomic():
        version = _draft(version)
        try:
            with transaction.atomic():
                deleted, _ = RecipeAttachment.objects.filter(pk=item.pk, version=version).delete()
        except IntegrityError as error:
            raise _integrity(error) from None
        if not deleted:
            raise NotFound()
        _touch(version, request.user)
        _save(version)
        audit(
            request,
            Action.RECIPE_ATTACHMENT_REMOVED,
            version,
            changes={},
            attachment=str(item.pk),
            file_name=item.file_name,
            sha256=item.sha256,
        )


# --- Flujo de aprobación ------------------------------------------------------------------------


def content_issues(version: RecipeVersion, policy: dict[str, Any] | None = None) -> list[Issue]:
    return issues(
        version, list(_components(version)), policy or version.recipe.recipe_type.policy()
    )


def _transition(version: RecipeVersion, target: str) -> None:
    if target not in TRANSITIONS[version.status]:
        labels = dict(VersionStatus.choices)
        raise Conflict(
            f"No se puede pasar de «{labels[version.status]}» a «{labels[target]}».",
            code="invalid_transition",
        )


def _decision(request: HttpRequest, version: RecipeVersion, kind: str, comment: str = "") -> None:
    ApprovalDecision.objects.create(
        company_id=version.company_id,
        version=version,
        decision=kind,
        actor=request.user,
        comment=comment,
        content_hash=version.content_hash,
    )


def submit(
    request: HttpRequest, access: RecipesAccess, version: RecipeVersion, comment: str = ""
) -> RecipeVersion:
    _require(access, perms.SUBMIT, version, "submit")
    with transaction.atomic():
        version = _locked(version)
        _transition(version, VersionStatus.IN_REVIEW)
        found = content_issues(version)
        if found:
            raise issues_error(found, "La versión no cumple las reglas para enviarse a revisión.")
        before = snapshot(version)
        version.status = VersionStatus.IN_REVIEW
        version.submitted_by = request.user  # type: ignore[assignment]
        version.submitted_at = timezone.now()
        version.updated_by = request.user  # type: ignore[assignment]
        _save(version)
        _decision(request, version, DecisionType.SUBMIT, comment)
        audit(request, Action.RECIPE_VERSION_SUBMITTED, version, before=before, comment=comment)
    return version


def _dual_control(access: RecipesAccess, version: RecipeVersion, op: str) -> bool:
    """Aplica el control dual de la empresa y devuelve el valor aplicado (para auditoría)."""
    if not RecipePolicy.dual_control_for(version.company_id):
        return False
    user = access.user
    authors = {str(version.created_by_id), str(version.submitted_by_id), *version.editor_ids}
    if str(user.pk) in authors:
        raise RecipesDenied(
            version.entity_type,
            op,
            version,
            code="dual_control",
            message=(
                "Doble control activo: quien creó, editó o envió la versión no puede aprobarla, "
                "devolverla ni rechazarla."
            ),
        )
    return True


def approve(
    request: HttpRequest, access: RecipesAccess, version: RecipeVersion, comment: str = ""
) -> RecipeVersion:
    _require(access, perms.APPROVE, version, "approve")
    with transaction.atomic():
        version = _locked(version)
        _transition(version, VersionStatus.APPROVED)
        dual = _dual_control(access, version, "approve")
        policy = version.recipe.recipe_type.policy()
        found = content_issues(version, policy)
        if found:
            raise issues_error(found, "La versión no cumple las reglas para aprobarse.")
        before = snapshot(version)
        version.policy_snapshot = policy
        version.dual_control_applied = dual
        version.hash_schema = HASH_SCHEMA
        version.content_hash = content_hash(version, policy)
        version.status = VersionStatus.APPROVED
        version.approved_by = request.user  # type: ignore[assignment]
        version.approved_at = timezone.now()
        version.updated_by = request.user  # type: ignore[assignment]
        _save(version)
        _decision(request, version, DecisionType.APPROVE, comment)
        audit(
            request,
            Action.RECIPE_VERSION_APPROVED,
            version,
            before=before,
            comment=comment,
            dual_control=dual,
        )
    return version


def return_to_draft(
    request: HttpRequest, access: RecipesAccess, version: RecipeVersion, reason: str
) -> RecipeVersion:
    """Devuelve una versión en revisión a borrador para corregirla (no es final, a diferencia
    del rechazo). Conserva número y contenido; la decisión ``return`` registra el motivo."""
    _require(access, perms.APPROVE, version, "return")
    with transaction.atomic():
        version = _locked(version)
        _transition(version, VersionStatus.DRAFT)
        dual = _dual_control(access, version, "return")
        before = snapshot(version)
        version.status = VersionStatus.DRAFT
        version.updated_by = request.user  # type: ignore[assignment]
        _save(version)
        _decision(request, version, DecisionType.RETURN, reason)
        audit(
            request,
            Action.RECIPE_VERSION_RETURNED,
            version,
            before=before,
            reason=reason,
            dual_control=dual,
        )
    return version


def reject(
    request: HttpRequest, access: RecipesAccess, version: RecipeVersion, reason: str
) -> RecipeVersion:
    _require(access, perms.APPROVE, version, "reject")
    with transaction.atomic():
        version = _locked(version)
        _transition(version, VersionStatus.REJECTED)
        dual = _dual_control(access, version, "reject")
        before = snapshot(version)
        version.status = VersionStatus.REJECTED
        version.updated_by = request.user  # type: ignore[assignment]
        _save(version)
        _decision(request, version, DecisionType.REJECT, reason)
        audit(
            request,
            Action.RECIPE_VERSION_REJECTED,
            version,
            before=before,
            reason=reason,
            dual_control=dual,
        )
    return version


def obsolete(
    request: HttpRequest, access: RecipesAccess, version: RecipeVersion, reason: str
) -> RecipeVersion:
    _require(access, perms.OBSOLETE, version, "obsolete")
    with transaction.atomic():
        version = _locked(version)
        _transition(version, VersionStatus.OBSOLETE)
        before = snapshot(version)
        version.status = VersionStatus.OBSOLETE
        version.obsoleted_by = request.user  # type: ignore[assignment]
        version.obsoleted_at = timezone.now()
        version.updated_by = request.user  # type: ignore[assignment]
        _save(version)
        _decision(request, version, DecisionType.OBSOLETE, reason)
        audit(request, Action.RECIPE_VERSION_OBSOLETED, version, before=before, reason=reason)
    return version


# --- Política de la empresa ---------------------------------------------------------------------


def policy_of(company: Company) -> RecipePolicy:
    """La política guardada o, si no existe, una sin guardar con los valores por defecto."""
    found = RecipePolicy.objects.filter(company=company).first()
    return found or RecipePolicy(company=company)


def update_policy(
    request: HttpRequest,
    access: RecipesAccess,
    company: Company,
    data: dict[str, Any],
    reason: str,
) -> RecipePolicy:
    _require(access, perms.MANAGE_POLICY, None, "update_policy", company.pk)
    with transaction.atomic():
        obj = RecipePolicy.objects.select_for_update().filter(company=company).first()
        if obj is None:
            obj = RecipePolicy(company=company, created_by=request.user)
        before = {} if obj._state.adding else snapshot(obj)
        if "require_dual_control" in data:
            obj.require_dual_control = data["require_dual_control"]
        obj.updated_by = request.user
        _save(obj)
        audit(request, Action.RECIPE_POLICY_UPDATED, obj, before=before, reason=reason)
    return obj


# --- Consultas ----------------------------------------------------------------------------------


def eligible_versions(product_id: UUID, on: date) -> Any:
    """Versiones aprobadas, de recetas activas del producto, vigentes en ``on`` (inclusive)."""
    from django.db.models import Q

    return (
        RecipeVersion.objects.filter(
            recipe__product_id=product_id,
            recipe__is_active=True,
            status=VersionStatus.APPROVED,
            effective_from__lte=on,
        )
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=on))
        .select_related("recipe__product", "recipe__recipe_type", "base_uom", "approved_by")
        .order_by("recipe__code", "-version_no")
    )


__all__ = [
    "CONSTRAINTS",
    "TRANSITIONS",
    "RecipesDenied",
    "add_attachment",
    "approve",
    "clone_version",
    "content_issues",
    "create_recipe",
    "create_type",
    "create_version",
    "eligible_versions",
    "obsolete",
    "policy_of",
    "reject",
    "remove_attachment",
    "replace_components",
    "replace_parameters",
    "return_to_draft",
    "set_recipe_active",
    "set_type_active",
    "submit",
    "update_policy",
    "update_recipe",
    "update_type",
    "update_version",
]
