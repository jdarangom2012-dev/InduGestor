"""Servicios de importación: perfiles, equivalencias, política, carga, confirmación y cancelación.

- La carga guarda los originales cifrados con su SHA-256 y analiza dentro de los límites del
  perfil; solo escribe staging. Nunca crea ni modifica órdenes.
- La confirmación bloquea el lote, revalida y escribe en una transacción. Es idempotente:
  confirmar un lote ya confirmado devuelve el mismo resultado. Un cambio desde la vista previa
  (la orden existente cambió o apareció) pasa a conflicto, nunca se sobrescribe.
- La importación no libera órdenes, no crea maestros ni recetas y no envía nada al PLC.
"""

import hashlib
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from django.conf import settings
from django.core.files.uploadedfile import UploadedFile
from django.db import IntegrityError, connection, transaction
from django.db.models import Max, Model
from django.http import HttpRequest
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from apps.audit.models import AuditEvent
from apps.catalog.models import Material, Product, UnitOfMeasure
from apps.common.correlation import get_correlation_id
from apps.common.errors import MESSAGES, Conflict
from apps.orders import numbering
from apps.orders import services as orders
from apps.orders.audit import audit as orders_audit
from apps.orders.models import Origin, ProductionOrder, RequirementSource
from apps.organization.models import Area, Plant, ProductionLine

from . import access as perms
from . import definition as schema
from .access import ImportsAccess
from .models import (
    BatchStatus,
    CodeMapping,
    Comparison,
    FileRole,
    ImportBatch,
    ImportFile,
    ImportMessage,
    ImportPolicy,
    ImportProfile,
    ImportProfileVersion,
    MappingKind,
    ProfileVersionStatus,
    Severity,
    StagedOrder,
    StagedResult,
    StagedStatus,
)
from .pipeline import analyze
from .storage import get_storage, sha256

Action = AuditEvent.Action
NOT_VISIBLE = "No existe o no tienes acceso."
_BINARY = (
    b"PK\x03\x04",
    b"PK\x05\x06",
    b"\x1f\x8b",
    b"BZh",
    b"\xfd7zXZ\x00",
    b"7z\xbc\xaf\x27\x1c",
    b"Rar!\x1a\x07",
    b"\x28\xb5\x2f\xfd",
    b"%PDF",
    b"\xd0\xcf\x11\xe0",
    b"\x89PNG",
    b"\xff\xd8\xff",
    b"GIF8",
    b"MZ",
    b"\x7fELF",
)
FILE_NAME = re.compile(r"^[^\x00-\x1f\x7f/\\:*?\"<>|]{1,255}$")
DUPLICATE_STATES = (
    BatchStatus.PREVIEW,
    BatchStatus.COMPLETED,
    BatchStatus.COMPLETED_WITH_REJECTIONS,
)

CONSTRAINTS: dict[str, tuple[str, str]] = {
    "imp_profile_code_ci_uniq": ("duplicate_code", "Ya existe un perfil con ese código."),
    "imp_pver_no_uniq": ("version_conflict", "Otra persona creó una versión al mismo tiempo."),
    "imp_pver_immutable": (
        "version_immutable",
        "Una versión aprobada o retirada no cambia; clónala.",
    ),
    "imp_pver_transition": ("invalid_transition", "La transición de la versión no es válida."),
    "imp_map_uniq": ("duplicate_mapping", "Ya existe esa equivalencia para el sistema."),
    "imp_map_target_company": ("invalid_reference", "El destino de la equivalencia no es válido."),
}


class ImportsDenied(PermissionDenied):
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
        self.company_id = getattr(obj, "company_id", None) or company_id
        self.plant_id = getattr(obj, "plant_id", None) or plant_id
        self.entity_id = str(getattr(obj, "pk", "") or "")


def _integrity(error: IntegrityError) -> Conflict:
    diag = getattr(getattr(error, "__cause__", None), "diag", None)
    name = getattr(diag, "constraint_name", "") or ""
    code, message = CONSTRAINTS.get(
        name, ("integrity_error", "Los datos no cumplen las reglas de integridad.")
    )
    return Conflict(message, code=code)


def _save(obj: Model, **kwargs: Any) -> None:
    try:
        with transaction.atomic():
            obj.save(**kwargs)
    except IntegrityError as error:
        raise _integrity(error) from None


def _locked[T: Model](obj: T) -> T:
    current = type(obj)._default_manager.select_for_update(of=("self",)).filter(pk=obj.pk).first()
    if current is None:
        raise NotFound()
    return current  # type: ignore[return-value]


def _require_company(
    access: ImportsAccess, perm: str, company_id: UUID, op: str, obj: Any = None
) -> None:
    if not access.can_company(perm, company_id):
        raise ImportsDenied(getattr(obj, "entity_type", ""), op, obj, company_id=company_id)


def _definition_errors(error: schema.DefinitionErrors) -> ValidationError:
    return ValidationError(
        {"definition": [f"{k}: {'; '.join(v)}" for k, v in error.errors.items()][:50]}
    )


# --- Perfiles ------------------------------------------------------------------------------------


def create_profile(
    request: HttpRequest,
    access: ImportsAccess,
    company_id: UUID,
    data: dict[str, Any],
    definition: dict[str, Any],
) -> ImportProfile:
    _require_company(access, perms.MANAGE_PROFILES, company_id, "create")
    try:
        schema.validate(definition)
    except schema.DefinitionErrors as error:
        raise _definition_errors(error) from None
    with transaction.atomic():
        profile = ImportProfile(
            company_id=company_id, created_by=request.user, updated_by=request.user, **data
        )
        _save(profile)
        version = ImportProfileVersion(
            company_id=company_id,
            profile=profile,
            version_no=1,
            definition=definition,
            change_summary="Versión inicial",
            created_by=request.user,
            updated_by=request.user,
        )
        _save(version)
        orders_audit(request, Action.IMPORT_PROFILE_CHANGED, profile, before={}, version_no=1)
    return profile


def update_profile(
    request: HttpRequest, access: ImportsAccess, profile: ImportProfile, changes: dict[str, Any]
) -> ImportProfile:
    _require_company(access, perms.MANAGE_PROFILES, profile.company_id, "update", profile)
    with transaction.atomic():
        profile = _locked(profile)
        from apps.orders.audit import snapshot

        before = snapshot(profile)
        for name, value in changes.items():
            setattr(profile, name, value)
        profile.updated_by = request.user  # type: ignore[assignment]
        _save(profile)
        orders_audit(request, Action.IMPORT_PROFILE_CHANGED, profile, before=before)
    return profile


def create_version(
    request: HttpRequest,
    access: ImportsAccess,
    profile: ImportProfile,
    definition: dict[str, Any],
    change_summary: str,
    cloned_from: ImportProfileVersion | None = None,
) -> ImportProfileVersion:
    _require_company(access, perms.MANAGE_PROFILES, profile.company_id, "create_version", profile)
    try:
        schema.validate(definition)
    except schema.DefinitionErrors as error:
        raise _definition_errors(error) from None
    with transaction.atomic():
        profile = _locked(profile)
        number = (profile.versions.aggregate(n=Max("version_no"))["n"] or 0) + 1
        version = ImportProfileVersion(
            company_id=profile.company_id,
            profile=profile,
            version_no=number,
            definition=definition,
            change_summary=change_summary,
            cloned_from=cloned_from,
            created_by=request.user,
            updated_by=request.user,
        )
        _save(version)
        orders_audit(
            request,
            Action.IMPORT_PROFILE_CHANGED,
            version,
            before={},
            profile=profile.code,
            cloned_from=str(cloned_from.pk) if cloned_from else "",
        )
    return version


def update_version(
    request: HttpRequest,
    access: ImportsAccess,
    version: ImportProfileVersion,
    definition: dict[str, Any] | None,
    change_summary: str | None,
) -> ImportProfileVersion:
    _require_company(access, perms.MANAGE_PROFILES, version.company_id, "update", version)
    if definition is not None:
        try:
            schema.validate(definition)
        except schema.DefinitionErrors as error:
            raise _definition_errors(error) from None
    with transaction.atomic():
        version = _locked(version)
        if version.status != ProfileVersionStatus.DRAFT:
            raise Conflict(
                "Solo se edita una versión en borrador; clónala.", code="version_immutable"
            )
        if definition is not None:
            version.definition = definition
        if change_summary is not None:
            version.change_summary = change_summary
        version.updated_by = request.user  # type: ignore[assignment]
        _save(version)
        orders_audit(
            request, Action.IMPORT_PROFILE_CHANGED, version, changes={"definition": "updated"}
        )
    return version


def approve_version(
    request: HttpRequest, access: ImportsAccess, version: ImportProfileVersion, reason: str
) -> ImportProfileVersion:
    """Aprueba la versión (inmutable desde ahora) y retira la aprobada anterior del perfil."""
    _require_company(access, perms.APPROVE_PROFILES, version.company_id, "approve", version)
    with transaction.atomic():
        profile = _locked(version.profile)
        version = _locked(version)
        if version.status != ProfileVersionStatus.DRAFT:
            raise Conflict("Solo se aprueba una versión en borrador.", code="invalid_transition")
        try:
            schema.validate(version.definition)
        except schema.DefinitionErrors as error:
            raise _definition_errors(error) from None
        previous = ImportProfileVersion.objects.filter(
            profile=profile, status=ProfileVersionStatus.APPROVED
        ).first()
        if previous is not None:
            _retire(request, previous, f"Reemplazada por la versión {version.version_no}")
        version.status = ProfileVersionStatus.APPROVED
        version.approved_by = request.user  # type: ignore[assignment]
        version.approved_at = timezone.now()
        version.updated_by = request.user  # type: ignore[assignment]
        _save(version)
        orders_audit(
            request,
            Action.IMPORT_PROFILE_APPROVED,
            version,
            changes={"status": {"from": "draft", "to": "approved"}},
            reason=reason,
            profile=profile.code,
            version_no=version.version_no,
            mode=version.definition.get("mode", "atomic"),
        )
    return version


def _retire(request: HttpRequest, version: ImportProfileVersion, reason: str) -> None:
    version.status = ProfileVersionStatus.RETIRED
    version.retired_by = request.user  # type: ignore[assignment]
    version.retired_at = timezone.now()
    version.retire_reason = reason
    version.updated_by = request.user  # type: ignore[assignment]
    _save(version)
    orders_audit(
        request,
        Action.IMPORT_PROFILE_RETIRED,
        version,
        changes={"status": {"from": "approved", "to": "retired"}},
        reason=reason,
        version_no=version.version_no,
    )


def retire_version(
    request: HttpRequest, access: ImportsAccess, version: ImportProfileVersion, reason: str
) -> ImportProfileVersion:
    _require_company(access, perms.APPROVE_PROFILES, version.company_id, "retire", version)
    with transaction.atomic():
        version = _locked(version)
        if version.status != ProfileVersionStatus.APPROVED:
            raise Conflict("Solo se retira una versión aprobada.", code="invalid_transition")
        _retire(request, version, reason)
    return version


# --- Equivalencias y política -----------------------------------------------------------------------


def check_mapping_target(company_id: UUID, kind: str, internal_id: UUID | None, value: str) -> None:
    """La referencia interna debe existir en la empresa (400 neutral si no)."""
    exists = True
    if kind == MappingKind.UNIT:
        exists = UnitOfMeasure.objects.filter(pk=internal_id, is_active=True).exists()
    elif kind == MappingKind.PLANT:
        exists = Plant.objects.filter(pk=internal_id, company_id=company_id).exists()
    elif kind == MappingKind.LINE:
        exists = ProductionLine.objects.filter(
            pk=internal_id, plant__company_id=company_id
        ).exists()
    elif kind == MappingKind.RECIPE:
        from apps.recipes.models import Recipe

        exists = Recipe.objects.filter(pk=internal_id, company_id=company_id).exists()
    elif kind == MappingKind.STORAGE_LOCATION:
        from apps.inventory.models import StorageLocation

        exists = StorageLocation.objects.filter(pk=internal_id, company_id=company_id).exists()
    elif not value:
        raise ValidationError({"internal_value": ["Obligatorio para el tipo de orden."]})
    if not exists:
        raise ValidationError({"internal_id": [NOT_VISIBLE]})


def save_mapping(
    request: HttpRequest, access: ImportsAccess, mapping: CodeMapping, changes: dict[str, Any]
) -> CodeMapping:
    _require_company(access, perms.MANAGE_MAPPINGS, mapping.company_id, "save", mapping)
    from apps.orders.audit import snapshot

    with transaction.atomic():
        before = snapshot(mapping) if not mapping._state.adding else {}
        for name, value in changes.items():
            setattr(mapping, name, value)
        if mapping.kind == MappingKind.ORDER_TYPE:
            mapping.internal_id = None
        else:
            mapping.internal_value = ""
        check_mapping_target(
            mapping.company_id, mapping.kind, mapping.internal_id, mapping.internal_value
        )
        mapping.updated_by = request.user  # type: ignore[assignment]
        if mapping._state.adding:
            mapping.created_by = request.user  # type: ignore[assignment]
        _save(mapping)
        orders_audit(request, Action.CODE_MAPPING_CHANGED, mapping, before=before)
    return mapping


def update_policy(
    request: HttpRequest, access: ImportsAccess, company_id: UUID, changes: dict[str, Any]
) -> ImportPolicy:
    _require_company(access, perms.MANAGE_POLICY, company_id, "update")
    from apps.orders.audit import snapshot

    with transaction.atomic():
        policy = (
            ImportPolicy.objects.select_for_update(of=("self",))
            .filter(company_id=company_id)
            .first()
        )
        policy = policy or ImportPolicy(company_id=company_id, created_by=request.user)
        before = snapshot(policy)
        for name, value in changes.items():
            setattr(policy, name, value)
        policy.updated_by = request.user  # type: ignore[assignment]
        _save(policy)
        orders_audit(request, Action.IMPORT_POLICY_UPDATED, policy, before=before)
    return policy


# --- Carga y análisis --------------------------------------------------------------------------------


def _read_upload(upload: UploadedFile, limit: int, field: str) -> bytes:
    name = upload.name or ""
    if not FILE_NAME.fullmatch(name):
        raise ValidationError({field: ["Nombre de archivo no válido."]})
    if upload.size is None or upload.size > limit:
        raise ValidationError({field: [f"El archivo supera {limit} bytes."]})
    content = upload.read(limit + 1)
    if len(content) > limit:
        raise ValidationError({field: [f"El archivo supera {limit} bytes."]})
    if not content:
        raise ValidationError({field: ["El archivo está vacío."]})
    if content.startswith(_BINARY):
        raise ValidationError(
            {field: ["El archivo es binario o comprimido; usa TXT, CSV, JSON o XML."]}
        )
    return content


def _pairing(definition: dict[str, Any], header: str, detail: str) -> None:
    pairing = definition.get("pairing")
    if not pairing:
        return
    from . import safe_regex

    first = safe_regex.fullmatch(pairing["header"], header)
    second = safe_regex.fullmatch(pairing["detail"], detail)
    if first is None:
        raise ValidationError({"header_file": ["El nombre no corresponde al patrón de cabecera."]})
    if second is None:
        raise ValidationError({"detail_file": ["El nombre no corresponde al patrón de detalle."]})
    if first.groups() and first.groups() != second.groups():
        raise ValidationError(
            {"detail_file": ["El detalle no corresponde a la misma cabecera (sufijo distinto)."]}
        )


# Espacio de los bloqueos consultivos de PostgreSQL para análisis de importación («IMPT»).
_ANALYSIS_LOCK_SPACE = 0x494D5054


def _analysis_slot_key(company_id: UUID, slot: int) -> int:
    digest = hashlib.sha256(f"{company_id}:{slot}".encode()).digest()
    return int.from_bytes(digest[:4], "big", signed=True)


def acquire_analysis_slot(company_id: UUID) -> int:
    """Toma un cupo de análisis de la empresa sin esperar, o responde 409 ``import_in_progress``.

    Bloqueo consultivo de transacción (``pg_try_advisory_xact_lock``): no espera a nadie y se
    libera solo al terminar la transacción, también si el análisis falla. Hay
    ``ORDER_IMPORT_MAX_CONCURRENT`` cupos por empresa; cada empresa tiene los suyos.
    """
    with connection.cursor() as cursor:
        for slot in range(settings.ORDER_IMPORT_MAX_CONCURRENT):
            cursor.execute(
                "SELECT pg_try_advisory_xact_lock(%s, %s)",
                [_ANALYSIS_LOCK_SPACE, _analysis_slot_key(company_id, slot)],
            )
            if cursor.fetchone()[0]:
                return slot
    raise Conflict(
        "Ya hay otros análisis de importación en curso en la empresa. Inténtalo en un momento.",
        code="import_in_progress",
    )


def upload(
    request: HttpRequest,
    access: ImportsAccess,
    *,
    plant: Plant,
    version: ImportProfileVersion,
    files: dict[str, UploadedFile],
    duplicate_reason: str = "",
    reprocess_of: ImportBatch | None = None,
) -> ImportBatch:
    if not access.can(perms.UPLOAD, plant):
        raise ImportsDenied(
            "import_batch", "upload", company_id=plant.company_id, plant_id=plant.pk
        )
    if not plant.is_active:
        raise Conflict("La planta está inactiva.", code="inactive_plant")
    profile = version.profile
    if version.status != ProfileVersionStatus.APPROVED or not profile.is_active:
        raise Conflict(
            "Solo se importa con la versión aprobada de un perfil activo.",
            code="profile_not_approved",
        )
    definition = schema.effective(version.definition)
    layout = definition["layout"]
    expected = ("file",) if layout == "single" else ("header_file", "detail_file")
    missing = [name for name in expected if name not in files]
    extra = [name for name in files if name not in expected]
    if missing or extra:
        raise ValidationError(
            {
                **{name: ["Este archivo es obligatorio para el perfil."] for name in missing},
                **{name: ["Este perfil no usa este archivo."] for name in extra},
            }
        )
    limit = definition["limits"]["max_file_bytes"]
    contents = {name: _read_upload(files[name], limit, name) for name in expected}
    if layout == "header_detail":
        _pairing(definition, files["header_file"].name or "", files["detail_file"].name or "")
    hashes = {name: sha256(content) for name, content in contents.items()}
    company_id = plant.company_id
    duplicates = list(
        ImportFile.objects.filter(
            company_id=company_id,
            sha256__in=hashes.values(),
            batch__status__in=DUPLICATE_STATES,
        )
        .values_list("batch_id", flat=True)
        .distinct()[:5]
    )
    if reprocess_of is not None and reprocess_of.company_id != company_id:
        raise ValidationError({"reprocess_of": [NOT_VISIBLE]})
    if duplicates:
        allowed_reprocess = reprocess_of is not None and reprocess_of.pk in duplicates
        allowed_policy = definition["duplicate_file"] == "allow_with_reason"
        if not (allowed_reprocess or allowed_policy):
            raise Conflict(
                "Este archivo ya se cargó (mismo SHA-256). El perfil bloquea archivos repetidos; "
                "usa «reprocesar» sobre el lote anterior.",
                code="duplicate_file",
                fields={"batches": [str(b) for b in duplicates]},
            )
        if not duplicate_reason:
            raise ValidationError(
                {
                    "duplicate_reason": [
                        "El archivo ya se cargó: indica el motivo para volver a cargarlo."
                    ]
                }
            )
    policy = ImportPolicy.for_company(company_id)
    storage = get_storage()
    roles = {
        "file": FileRole.SINGLE,
        "header_file": FileRole.HEADER,
        "detail_file": FileRole.DETAIL,
    }
    # Los archivos ya se leyeron y validaron fuera de la transacción: aquí solo se analiza.
    with transaction.atomic():
        acquire_analysis_slot(company_id)
        batch = ImportBatch.objects.create(
            company_id=company_id,
            plant=plant,
            profile_version=version,
            source_system=profile.source_system,
            mode=definition["mode"],
            status=BatchStatus.PREVIEW,
            reprocess_of=reprocess_of,
            duplicate_reason=duplicate_reason if duplicates else "",
            expires_at=timezone.now() + timedelta(hours=definition["preview_hours"]),
            correlation_id=get_correlation_id(request),
            created_by=request.user,
            updated_by=request.user,
        )
        stored_files: list[tuple[ImportFile, bytes]] = []
        for name in expected:
            stored = storage.save(company_id, contents[name], policy.retention_days)
            upload_file = files[name]
            item = ImportFile.objects.create(
                company_id=company_id,
                batch=batch,
                role=roles[name],
                original_name=(upload_file.name or "")[:255],
                content_type=(upload_file.content_type or "")[:100],
                size=len(contents[name]),
                sha256=hashes[name],
                encoding=definition["read"]["encoding"],
                stored=stored,
            )
            stored_files.append((item, contents[name]))
        analyze(batch, definition, stored_files)
        orders_audit(
            request,
            Action.ORDER_IMPORT_UPLOADED,
            batch,
            changes={"status": {"from": None, "to": batch.status}},
            profile=profile.code,
            version_no=version.version_no,
            files=[{"role": f.role, "sha256": f.sha256, "size": f.size} for f, _ in stored_files],
            counts=batch.counts,
            duplicate=bool(duplicates),
            reprocess_of=str(reprocess_of.pk) if reprocess_of else "",
        )
    return batch


# --- Vencimiento, cancelación y confirmación ------------------------------------------------------


def expire_if_due(request: HttpRequest | None, batch: ImportBatch) -> ImportBatch:
    if (
        batch.status in (BatchStatus.PREVIEW, BatchStatus.WITH_ERRORS)
        and batch.expires_at <= timezone.now()
    ):
        with transaction.atomic():
            batch = _locked(batch)
            if batch.status in (BatchStatus.PREVIEW, BatchStatus.WITH_ERRORS):
                batch.status = BatchStatus.EXPIRED
                batch.save(update_fields=["status", "updated_at"])
                orders_audit(
                    request,
                    Action.ORDER_IMPORT_EXPIRED,
                    batch,
                    changes={"status": {"from": "preview", "to": "expired"}},
                )
    return batch


def cancel(
    request: HttpRequest, access: ImportsAccess, batch: ImportBatch, reason: str
) -> ImportBatch:
    if not (access.can(perms.UPLOAD, batch.plant) or access.can(perms.CONFIRM, batch.plant)):
        raise ImportsDenied("import_batch", "cancel", batch)
    batch = expire_if_due(request, batch)
    with transaction.atomic():
        batch = _locked(batch)
        if batch.status not in (BatchStatus.PREVIEW, BatchStatus.WITH_ERRORS):
            raise Conflict(
                "Solo se cancela un lote en vista previa o con errores.", code="invalid_transition"
            )
        previous = batch.status
        batch.status = BatchStatus.CANCELLED
        batch.cancelled_by = request.user  # type: ignore[assignment]
        batch.cancelled_at = timezone.now()
        batch.cancel_reason = reason
        batch.updated_by = request.user  # type: ignore[assignment]
        batch.save()
        orders_audit(
            request,
            Action.ORDER_IMPORT_CANCELLED,
            batch,
            changes={"status": {"from": previous, "to": "cancelled"}},
            reason=reason,
        )
    return batch


class _Rollback(Exception):
    pass


def _parse_moment(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


@dataclass
class _Masters:
    """Maestros del lote, bloqueados hasta el final de la confirmación."""

    plant: Plant | None
    lines: dict[str, ProductionLine]
    units: dict[str, UnitOfMeasure]
    products: dict[str, Product]
    materials: dict[str, Material]


def _confirmable(staged: StagedOrder) -> bool:
    return staged.status != StagedStatus.INVALID and staged.comparison in (
        Comparison.NEW,
        Comparison.CHANGED,
    )


def _lock_masters(batch: ImportBatch, staged_orders: list[StagedOrder]) -> _Masters:
    """Bloquea (``FOR UPDATE``) los maestros que el lote usa, en un orden fijo.

    Orden: planta → áreas → líneas → unidades → productos → materiales, y dentro de cada grupo
    por clave. Es el mismo sentido que usa la organización (la planta antes que sus líneas); el
    catálogo bloquea una sola fila por operación, así que no hay ciclos posibles. Mientras dure la
    confirmación nadie puede desactivar ni cambiar esos maestros; una desactivación ya confirmada
    se ve al leerlos aquí. Se usan los identificadores resueltos en la vista previa: las
    equivalencias o códigos alternos que cambien después no se vuelven a aplicar.
    """
    data = [s.data for s in staged_orders if _confirmable(s) and s.data]
    line_ids = sorted({d["line"]["id"] for d in data if d.get("line")})
    unit_ids = sorted(
        {d["uom"]["id"] for d in data} | {ln["uom"]["id"] for d in data for ln in d["lines"]}
    )
    product_ids = sorted({d["product"]["id"] for d in data})
    material_ids = sorted({ln["material"]["id"] for d in data for ln in d["lines"]})

    def lock[T: Model](model: type[T], ids: Iterable[Any], *related: str) -> dict[str, T]:
        rows = model._default_manager.select_for_update(of=("self",)).filter(pk__in=list(ids))
        if related:
            rows = rows.select_related(*related)
        return {str(row.pk): row for row in rows.order_by("pk")}

    plant = (
        Plant.objects.select_for_update(of=("self",))
        .filter(pk=batch.plant_id, company_id=batch.company_id)
        .first()
    )
    areas = ProductionLine.objects.filter(pk__in=line_ids).values_list("area_id", flat=True)
    lock(Area, sorted(set(areas)))
    lines = lock(ProductionLine, line_ids, "area")
    units = lock(UnitOfMeasure, unit_ids)
    products = lock(Product, product_ids, "base_uom")
    materials = lock(Material, material_ids, "base_uom")
    return _Masters(plant, lines, units, products, materials)


def _revalidate(staged: StagedOrder, batch: ImportBatch, masters: _Masters) -> str:
    """Comprueba sobre los maestros bloqueados. Devuelve el motivo del rechazo o ''."""
    data = staged.data
    company_id = batch.company_id
    plant = masters.plant
    if plant is None or not plant.is_active:
        return "La planta del lote ya no está activa."
    product = masters.products.get(data["product"]["id"])
    if product is None or product.company_id != company_id or not product.is_active:
        return "El producto ya no está activo."
    uom = masters.units.get(data["uom"]["id"])
    if uom is None or not uom.is_active or uom.dimension_id != product.base_uom.dimension_id:
        return "La unidad de la orden ya no está activa o no es compatible con el producto."
    for row in data["lines"]:
        material = masters.materials.get(row["material"]["id"])
        if material is None or material.company_id != company_id or not material.is_active:
            return "Un material de la orden ya no está activo."
        unit = masters.units.get(row["uom"]["id"])
        if (
            unit is None
            or not unit.is_active
            or unit.dimension_id != material.base_uom.dimension_id
        ):
            return "La unidad de un material ya no está activa o no es compatible."
    stale = _optional_stale(data, plant)
    if stale:
        return stale
    if data.get("line"):
        line = masters.lines.get(data["line"]["id"])
        if (
            line is None
            or line.plant_id != plant.pk
            or not line.is_active
            or not line.area.is_active
        ):
            return "La línea ya no está activa en la planta."
    return ""


def _optional_stale(data: dict[str, Any], plant: Plant) -> str:
    """Destinos opcionales del Sprint 08 que cambiaron después del análisis."""
    from apps.inventory.models import StorageLocation
    from apps.recipes.models import RecipeVersion, VersionStatus

    version = data.get("recipe_version")
    if (
        version
        and not RecipeVersion.objects.filter(
            pk=version["id"], status=VersionStatus.APPROVED, recipe__is_active=True
        ).exists()
    ):
        return "La versión de receta del ERP ya no está aprobada."
    locations = [data.get("destination_location")] + [
        line.get("location") for line in data["lines"]
    ]
    ids = {item["id"] for item in locations if item}
    if ids and StorageLocation.objects.filter(
        pk__in=ids, plant=plant, is_active=True
    ).count() != len(ids):
        return "Una ubicación de inventario ya no está activa en la planta."
    return ""


def _requirements(data: dict[str, Any], masters: _Masters) -> list[orders.RequirementRow]:
    return [
        orders.RequirementRow(
            masters.materials[line["material"]["id"]],
            Decimal(line["quantity"]),
            masters.units[line["uom"]["id"]],
            line.get("position", ""),
            line.get("external_code", ""),
            line.get("description", ""),
            line.get("source_row"),
            line.get("planned_lot", ""),
            line.get("phase", ""),
            UUID(line["location"]["id"]) if line.get("location") else None,
        )
        for line in data["lines"]
    ]


def _apply(order: ProductionOrder, data: dict[str, Any]) -> None:
    order.product_id = data["product"]["id"]
    order.planned_quantity = Decimal(data["quantity"])
    order.uom_id = data["uom"]["id"]
    order.external_type = data.get("external_type") or ""
    order.line_id = data["line"]["id"] if data.get("line") else None
    order.planned_start = _parse_moment(data.get("planned_start"))
    order.planned_end = _parse_moment(data.get("planned_end"))
    if data.get("priority") is not None:
        order.priority = data["priority"]
    # Sprint 08: destinos opcionales; sin asignar en el perfil no aparecen en ``data``.
    order.erp_batch_code = data.get("erp_batch_code") or ""
    order.erp_planned_cycles = data.get("erp_planned_cycles")
    order.erp_recipe_code = data.get("erp_recipe_code") or ""
    location = data.get("destination_location")
    order.destination_location_id = location["id"] if location else None
    version = data.get("recipe_version")
    if version:
        order.recipe_version_id = version["id"]


def _confirm_one(
    request: HttpRequest, batch: ImportBatch, staged: StagedOrder, masters: _Masters
) -> tuple[str, str, ProductionOrder | None]:
    """Crea o actualiza una orden. Devuelve (resultado, mensaje, orden)."""
    data = staged.data
    now = timezone.now()
    current = (
        ProductionOrder.objects.select_for_update(of=("self",))
        .filter(
            company_id=batch.company_id,
            source_system=batch.source_system,
            external_no=staged.external_no,
        )
        .first()
    )
    if staged.comparison == Comparison.NEW and current is not None:
        if current.content_hash == staged.content_hash:
            return StagedResult.SKIPPED, "", current
        return (
            StagedResult.REJECTED,
            f"La orden apareció como {current.order_no} después del análisis.",
            None,
        )
    if staged.comparison == Comparison.CHANGED:
        if current is None or current.pk != staged.target_order_id:
            return StagedResult.REJECTED, "La orden existente cambió después del análisis.", None
        if current.status != "draft" or current.updated_at != staged.target_updated_at:
            return StagedResult.REJECTED, "La orden existente cambió después del análisis.", None
    reason = _revalidate(staged, batch, masters)
    if reason:
        return StagedResult.REJECTED, reason, None
    if staged.comparison == Comparison.NEW:
        order_no, sequence = numbering.issue_number(batch.plant)
        order = ProductionOrder(
            company_id=batch.company_id,
            plant_id=batch.plant_id,
            order_no=order_no,
            origin=Origin.FILE_IMPORT,
            sequence=sequence,
            source_system=batch.source_system,
            external_no=staged.external_no,
            import_batch_id=batch.pk,
            content_hash=staged.content_hash,
            received_at=batch.created_at,
            imported_at=now,
            created_by=request.user,
            updated_by=request.user,
        )
        _apply(order, data)
        order.save()
        orders.replace_requirements(order, _requirements(data, masters), RequirementSource.IMPORT)
        if order.recipe_version_id is not None:
            orders.refresh_content(order)
            order.save()
        orders.record_history(request, order, "imported", "", batch=str(batch.pk))
        orders_audit(request, Action.ORDER_CREATED, order, before={}, import_batch=str(batch.pk))
        return StagedResult.CREATED, "", order
    assert current is not None
    from apps.orders.audit import snapshot

    before = snapshot(current)
    _apply(current, data)
    current.content_hash = staged.content_hash
    current.import_batch_id = batch.pk
    current.imported_at = now
    current.updated_by = request.user  # type: ignore[assignment]
    orders.replace_requirements(current, _requirements(data, masters), RequirementSource.IMPORT)
    orders.refresh_content(current)
    current.save()
    orders.record_history(request, current, "reimported", current.status, batch=str(batch.pk))
    orders_audit(request, Action.ORDER_UPDATED, current, before=before, import_batch=str(batch.pk))
    return StagedResult.UPDATED, "", current


def confirm(request: HttpRequest, access: ImportsAccess, batch: ImportBatch) -> ImportBatch:
    if not access.can(perms.CONFIRM, batch.plant):
        raise ImportsDenied("import_batch", "confirm", batch)
    batch = expire_if_due(request, batch)
    policy = ImportPolicy.for_company(batch.company_id)
    with transaction.atomic():
        batch = _locked(batch)
        if batch.status in (BatchStatus.COMPLETED, BatchStatus.COMPLETED_WITH_REJECTIONS):
            return batch  # idempotente: el resultado ya está registrado
        if batch.status != BatchStatus.PREVIEW:
            raise Conflict(
                f"El lote está «{batch.get_status_display()}» y no se puede confirmar.",
                code="invalid_transition",
            )
        if policy.require_dual_control and batch.created_by_id == request.user.pk:  # type: ignore[union-attr]
            raise Conflict(
                "La política de la empresa exige que confirme una persona distinta de quien cargó.",
                code="dual_control_required",
            )
        staged_orders = list(batch.orders.order_by("source_row", "external_no"))
        masters = _lock_masters(batch, staged_orders)
        atomic = batch.mode == "atomic"
        results: dict[str, int] = {r: 0 for r in ("created", "updated", "skipped", "rejected")}
        messages: list[ImportMessage] = []
        failure = ""
        try:
            with transaction.atomic():
                for staged in staged_orders:
                    if (
                        staged.status == StagedStatus.INVALID
                        or staged.comparison == Comparison.CONFLICT
                    ):
                        staged.result = StagedResult.REJECTED
                        results["rejected"] += 1
                        continue
                    if staged.comparison == Comparison.UNCHANGED:
                        staged.result = StagedResult.SKIPPED
                        staged.result_order_id = staged.target_order_id
                        results["skipped"] += 1
                        continue
                    try:
                        with transaction.atomic():
                            result, message, order = _confirm_one(request, batch, staged, masters)
                            if result == StagedResult.REJECTED:
                                raise _Rollback(message)
                    except _Rollback as error:
                        result, message, order = StagedResult.REJECTED, str(error), None
                    except IntegrityError:
                        result, order = StagedResult.REJECTED, None
                        message = "Otra importación creó la misma orden al mismo tiempo."
                    except Conflict as error:
                        result, order = StagedResult.REJECTED, None
                        message = str(error.detail)
                    staged.result = result
                    staged.result_order_id = order.pk if order is not None else None
                    results[result] += 1
                    if result == StagedResult.REJECTED:
                        messages.append(
                            ImportMessage(
                                company_id=batch.company_id,
                                batch=batch,
                                staged_order=staged,
                                row=staged.source_row,
                                file_id=staged.source_file_id,
                                severity=Severity.ERROR,
                                code="confirm_conflict",
                                field="header.external_no",
                                message=message[:500],
                            )
                        )
                        if atomic:
                            failure = message
                            raise _Rollback(message)
                StagedOrder.objects.bulk_update(staged_orders, ["result", "result_order_id"])
        except _Rollback:
            for staged in staged_orders:
                staged.result = ""
                staged.result_order_id = None
        if failure:
            ImportMessage.objects.bulk_create(messages)
            batch.status = BatchStatus.FAILED
            batch.failure_code = "confirm_conflict"
            batch.failure_message = failure[:500]
            batch.counts = {**batch.counts, "confirm": {"rejected": 1, "rolled_back": True}}
            batch.updated_by = request.user  # type: ignore[assignment]
            batch.save()
            orders_audit(
                request,
                Action.ORDER_IMPORT_FAILED,
                batch,
                changes={"status": {"from": "preview", "to": "failed"}},
                failure=failure[:200],
            )
            return batch
        ImportMessage.objects.bulk_create(messages)
        batch.status = (
            BatchStatus.COMPLETED_WITH_REJECTIONS if results["rejected"] else BatchStatus.COMPLETED
        )
        batch.confirmed_by = request.user  # type: ignore[assignment]
        batch.confirmed_at = timezone.now()
        batch.counts = {**batch.counts, "confirm": results}
        batch.updated_by = request.user  # type: ignore[assignment]
        batch.save()
        orders_audit(
            request,
            Action.ORDER_IMPORT_CONFIRMED,
            batch,
            changes={"status": {"from": "preview", "to": batch.status}},
            counts=results,
            version_no=batch.profile_version.version_no,
            files=[f.sha256 for f in batch.files.all()],
        )
    return batch


def purge_expired_files(now: datetime | None = None) -> int:
    """Elimina el contenido cifrado de los originales vencidos (conserva metadatos y SHA-256)."""
    from .models import StoredFile

    moment = now or timezone.now()
    storage = get_storage()
    count = 0
    for stored in StoredFile.objects.filter(retain_until__lte=moment, purged_at__isnull=True)[
        :1000
    ]:
        with transaction.atomic():
            item = StoredFile.objects.select_for_update(of=("self",)).get(pk=stored.pk)
            if item.purged_at is not None:
                continue
            storage.purge(item)
            files = ImportFile.objects.filter(stored=item).select_related("batch")
            for file in files:
                orders_audit(
                    None,
                    Action.IMPORT_FILE_PURGED,
                    file.batch,
                    changes={"file": {"from": file.sha256, "to": None}},
                    file=file.original_name,
                    sha256=file.sha256,
                )
            count += 1
    return count
