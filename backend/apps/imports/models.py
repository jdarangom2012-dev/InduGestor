"""Importación manual de órdenes por perfiles declarativos (Sprint 06).

Flujo: cargar → emparejar y leer → normalizar y validar → comparar → vista previa → confirmar.
La carga y el análisis nunca escriben órdenes; solo la confirmación crea o actualiza borradores,
en una transacción. Los originales se guardan cifrados (``StoredFile``) con su SHA-256.

Reglas que garantiza PostgreSQL además de los servicios (migración 0002):

- FK compuestas de la misma empresa (perfil, versión, lote, archivo, staging, mensajes).
- Versión de perfil: transiciones ``draft → approved → retired``; definición inmutable fuera del
  borrador; número único por perfil.
- Mensajes de importación de solo inserción.
"""

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower

from apps.common.models import TimestampedModel, UUIDModel
from apps.organization.models import Company, Plant

CODE_MAX = 50
NAME_MAX = 200
SYSTEM_MAX = 50
EXTERNAL_MAX = 100
TEXT_MAX = 500
FILE_NAME_MAX = 255

PERMISSIONS = [
    ("view", "Consultar importaciones de órdenes"),
    ("upload", "Cargar y analizar archivos de órdenes"),
    ("confirm", "Confirmar importaciones de órdenes"),
    ("view_profiles", "Consultar perfiles de importación"),
    ("manage_profiles", "Crear y editar perfiles de importación"),
    ("approve_profiles", "Aprobar y retirar versiones de perfiles"),
    ("manage_code_mappings", "Administrar equivalencias de códigos"),
    ("manage_policy", "Administrar la política de importación de la empresa"),
]


class ProfileVersionStatus(models.TextChoices):
    DRAFT = "draft", "Borrador"
    APPROVED = "approved", "Aprobada"
    RETIRED = "retired", "Retirada"


class MappingKind(models.TextChoices):
    UNIT = "unit", "Unidad"
    PLANT = "plant", "Planta"
    LINE = "line", "Línea"
    ORDER_TYPE = "order_type", "Tipo de orden"
    RECIPE = "recipe", "Receta"
    STORAGE_LOCATION = "storage_location", "Ubicación de inventario"


class BatchStatus(models.TextChoices):
    WITH_ERRORS = "with_errors", "Con errores"
    PREVIEW = "preview", "Vista previa"
    COMPLETED = "completed", "Completado"
    COMPLETED_WITH_REJECTIONS = "completed_with_rejections", "Completado con rechazos"
    FAILED = "failed", "Fallido"
    CANCELLED = "cancelled", "Cancelado"
    EXPIRED = "expired", "Vencido"


FINAL_BATCH = (
    BatchStatus.COMPLETED,
    BatchStatus.COMPLETED_WITH_REJECTIONS,
    BatchStatus.FAILED,
    BatchStatus.CANCELLED,
    BatchStatus.EXPIRED,
)


class FileRole(models.TextChoices):
    SINGLE = "single", "Archivo único"
    HEADER = "header", "Cabecera"
    DETAIL = "detail", "Detalle"


class Comparison(models.TextChoices):
    NEW = "new", "Nueva"
    UNCHANGED = "unchanged", "Sin cambios"
    CHANGED = "changed", "Cambiada"
    CONFLICT = "conflict", "En conflicto"


class StagedStatus(models.TextChoices):
    VALID = "valid", "Válida"
    INVALID = "invalid", "Con errores"


class StagedResult(models.TextChoices):
    PENDING = "", "Sin confirmar"
    CREATED = "created", "Creada"
    UPDATED = "updated", "Actualizada"
    SKIPPED = "skipped", "Omitida (sin cambios)"
    REJECTED = "rejected", "Rechazada"


class Severity(models.TextChoices):
    ERROR = "error", "Error"
    WARNING = "warning", "Advertencia"
    INFO = "info", "Información"


def _choices(name: str, field: str, choices: type[models.TextChoices]) -> models.CheckConstraint:
    return models.CheckConstraint(
        condition=Q(**{f"{field}__in": [c.value for c in choices]}), name=name
    )


def _actor(label: str) -> models.ForeignKey:  # type: ignore[type-arg]
    return models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=label,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )


def _company() -> models.ForeignKey:  # type: ignore[type-arg]
    return models.ForeignKey(
        Company, verbose_name="empresa", on_delete=models.PROTECT, related_name="+"
    )


class ImportsModel(UUIDModel, TimestampedModel):
    created_by = _actor("creado por")
    updated_by = _actor("modificado por")

    entity_type: str = ""

    class Meta:
        abstract = True


class ImportPolicy(ImportsModel):
    """Política de importación de la empresa. Sin registro rigen los valores por defecto."""

    entity_type = "import_policy"
    DEFAULT_DUAL_CONTROL = False
    DEFAULT_RETENTION_DAYS = 365

    company = models.OneToOneField(
        Company, verbose_name="empresa", on_delete=models.PROTECT, related_name="+"
    )
    # Quien cargó el lote no lo confirma (desactivado por defecto).
    require_dual_control = models.BooleanField(
        "control dual de importación", default=DEFAULT_DUAL_CONTROL
    )
    retention_days = models.PositiveIntegerField(
        "retención de originales (días)", default=DEFAULT_RETENTION_DAYS
    )

    class Meta:
        verbose_name = "política de importación"
        verbose_name_plural = "políticas de importación"
        default_permissions = ()
        permissions = PERMISSIONS
        constraints = [
            models.CheckConstraint(
                condition=Q(retention_days__gte=1, retention_days__lte=3650),
                name="imp_policy_retention_range",
            )
        ]

    @classmethod
    def for_company(cls, company_id: object) -> ImportPolicy:
        found = cls.objects.filter(company_id=company_id).first()
        return found or cls(company_id=company_id)


class ImportProfile(ImportsModel):
    entity_type = "import_profile"

    company = _company()
    code = models.CharField("código", max_length=CODE_MAX)
    name = models.CharField("nombre", max_length=NAME_MAX)
    description = models.TextField("descripción", max_length=2000, blank=True)
    source_system = models.CharField("sistema externo", max_length=SYSTEM_MAX)
    is_active = models.BooleanField("activo", default=True)

    class Meta:
        verbose_name = "perfil de importación"
        verbose_name_plural = "perfiles de importación"
        ordering = ["code"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint("company", Lower("code"), name="imp_profile_code_ci_uniq"),
            models.UniqueConstraint(fields=["id", "company"], name="imp_profile_id_company_uniq"),
            models.CheckConstraint(
                condition=Q(code__regex=r"^[[:alnum:]_./-]{1,50}$"), name="imp_profile_code_valid"
            ),
            models.CheckConstraint(
                condition=Q(source_system__regex=r"^[[:alnum:]_./-]{1,50}$"),
                name="imp_profile_system_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.code} · {self.name}"


class ImportProfileVersion(ImportsModel):
    """Definición declarativa validada por esquema. Inmutable al aprobarse."""

    entity_type = "import_profile_version"

    company = _company()
    profile = models.ForeignKey(
        ImportProfile, verbose_name="perfil", on_delete=models.PROTECT, related_name="versions"
    )
    version_no = models.PositiveIntegerField("número")
    status = models.CharField(
        "estado",
        max_length=10,
        choices=ProfileVersionStatus.choices,
        default=ProfileVersionStatus.DRAFT,
    )
    definition = models.JSONField("definición")
    change_summary = models.CharField("resumen del cambio", max_length=TEXT_MAX, blank=True)
    cloned_from = models.ForeignKey(
        "self",
        verbose_name="clonada de",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    approved_by = _actor("aprobada por")
    approved_at = models.DateTimeField("aprobada", null=True, blank=True)
    retired_by = _actor("retirada por")
    retired_at = models.DateTimeField("retirada", null=True, blank=True)
    retire_reason = models.CharField("motivo de retiro", max_length=TEXT_MAX, blank=True)

    class Meta:
        verbose_name = "versión de perfil"
        verbose_name_plural = "versiones de perfil"
        ordering = ["profile", "-version_no"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["profile", "version_no"], name="imp_pver_no_uniq"),
            models.UniqueConstraint(fields=["id", "company"], name="imp_pver_id_company_uniq"),
            models.UniqueConstraint(fields=["id", "profile"], name="imp_pver_id_profile_uniq"),
            _choices("imp_pver_status_valid", "status", ProfileVersionStatus),
            models.CheckConstraint(
                condition=Q(status="draft")
                | Q(approved_by__isnull=False, approved_at__isnull=False),
                name="imp_pver_approved_has_actor",
            ),
        ]


class CodeMapping(ImportsModel):
    """Equivalencia de un código externo con uno interno (unidad, planta, línea, tipo de orden,
    receta o ubicación de inventario)."""

    entity_type = "code_mapping"

    company = _company()
    system = models.CharField("sistema", max_length=SYSTEM_MAX)
    kind = models.CharField("tipo", max_length=20, choices=MappingKind.choices)
    external_code = models.CharField("código externo", max_length=EXTERNAL_MAX)
    # Unidad, planta, línea, receta o ubicación: su UUID. Tipo de orden: el texto interno.
    internal_id = models.UUIDField("registro interno", null=True, blank=True)
    internal_value = models.CharField("valor interno", max_length=EXTERNAL_MAX, blank=True)
    is_active = models.BooleanField("activa", default=True)

    class Meta:
        verbose_name = "equivalencia de código"
        verbose_name_plural = "equivalencias de códigos"
        ordering = ["system", "kind", "external_code"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                "company",
                Lower("system"),
                "kind",
                "external_code",
                name="imp_map_uniq",
            ),
            _choices("imp_map_kind_valid", "kind", MappingKind),
            models.CheckConstraint(
                condition=(Q(kind="order_type") & ~Q(internal_value=""))
                | (~Q(kind="order_type") & Q(internal_id__isnull=False)),
                name="imp_map_target",
            ),
            models.CheckConstraint(
                condition=Q(external_code__regex=r"^\S(.{0,98}\S)?$"),
                name="imp_map_external_valid",
            ),
        ]


class StoredFile(UUIDModel):
    """Original cifrado en reposo (AES-GCM). El contenido se borra al vencer la retención."""

    company = _company()
    backend = models.CharField("almacenamiento", max_length=20, default="database")
    key_id = models.CharField("clave", max_length=40)
    nonce = models.BinaryField("nonce")
    ciphertext = models.BinaryField("contenido cifrado", null=True)
    size = models.PositiveIntegerField("tamaño")
    sha256 = models.CharField("SHA-256", max_length=64)
    created_at = models.DateTimeField("guardado", auto_now_add=True)
    retain_until = models.DateTimeField("conservar hasta")
    purged_at = models.DateTimeField("eliminado", null=True, blank=True)

    class Meta:
        verbose_name = "archivo almacenado"
        verbose_name_plural = "archivos almacenados"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["id", "company"], name="imp_store_id_company_uniq"),
            models.CheckConstraint(
                condition=Q(sha256__regex=r"^[0-9a-f]{64}$"), name="imp_store_sha_valid"
            ),
            models.CheckConstraint(
                condition=Q(purged_at__isnull=True, ciphertext__isnull=False)
                | Q(purged_at__isnull=False, ciphertext__isnull=True),
                name="imp_store_purge_consistent",
            ),
        ]
        indexes = [models.Index(fields=["retain_until"], name="imp_store_retain_idx")]


class ImportBatch(ImportsModel):
    entity_type = "import_batch"

    company = _company()
    plant = models.ForeignKey(
        Plant, verbose_name="planta", on_delete=models.PROTECT, related_name="+"
    )
    profile_version = models.ForeignKey(
        ImportProfileVersion,
        verbose_name="versión de perfil",
        on_delete=models.PROTECT,
        related_name="+",
    )
    source_system = models.CharField("sistema externo", max_length=SYSTEM_MAX)
    mode = models.CharField("modo", max_length=10)
    status = models.CharField("estado", max_length=30, choices=BatchStatus.choices)
    reprocess_of = models.ForeignKey(
        "self",
        verbose_name="reproceso de",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    duplicate_reason = models.CharField(
        "motivo del archivo repetido", max_length=TEXT_MAX, blank=True
    )
    counts = models.JSONField("conteos", default=dict, blank=True)
    expires_at = models.DateTimeField("vence")
    analyzed_at = models.DateTimeField("analizado", null=True, blank=True)
    confirmed_by = _actor("confirmado por")
    confirmed_at = models.DateTimeField("confirmado", null=True, blank=True)
    cancelled_by = _actor("cancelado por")
    cancelled_at = models.DateTimeField("cancelado", null=True, blank=True)
    cancel_reason = models.CharField("motivo de cancelación", max_length=TEXT_MAX, blank=True)
    failure_code = models.CharField("código de fallo", max_length=50, blank=True)
    failure_message = models.CharField("mensaje de fallo", max_length=TEXT_MAX, blank=True)
    correlation_id = models.CharField("correlación", max_length=64, blank=True)

    class Meta:
        verbose_name = "lote de importación"
        verbose_name_plural = "lotes de importación"
        ordering = ["-created_at"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["id", "company"], name="imp_batch_id_company_uniq"),
            _choices("imp_batch_status_valid", "status", BatchStatus),
            models.CheckConstraint(
                condition=Q(mode__in=["atomic", "partial"]), name="imp_batch_mode_valid"
            ),
        ]
        indexes = [models.Index(fields=["company", "plant", "status"], name="imp_batch_idx")]


class ImportFile(UUIDModel):
    company = _company()
    batch = models.ForeignKey(
        ImportBatch, verbose_name="lote", on_delete=models.PROTECT, related_name="files"
    )
    role = models.CharField("papel", max_length=10, choices=FileRole.choices)
    original_name = models.CharField("nombre original", max_length=FILE_NAME_MAX)
    content_type = models.CharField("tipo de contenido", max_length=100, blank=True)
    size = models.PositiveIntegerField("tamaño")
    sha256 = models.CharField("SHA-256", max_length=64)
    encoding = models.CharField("codificación", max_length=20)
    stored = models.ForeignKey(
        StoredFile, verbose_name="original", on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField("cargado", auto_now_add=True)

    class Meta:
        verbose_name = "archivo de importación"
        verbose_name_plural = "archivos de importación"
        ordering = ["batch", "role"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["batch", "role"], name="imp_file_role_uniq"),
            models.UniqueConstraint(fields=["id", "batch"], name="imp_file_id_batch_uniq"),
            _choices("imp_file_role_valid", "role", FileRole),
            models.CheckConstraint(
                condition=Q(sha256__regex=r"^[0-9a-f]{64}$"), name="imp_file_sha_valid"
            ),
        ]
        indexes = [models.Index(fields=["company", "sha256"], name="imp_file_sha_idx")]


class StagedOrder(UUIDModel):
    """Orden normalizada de la vista previa. Nunca es una orden hasta confirmar."""

    company = _company()
    batch = models.ForeignKey(
        ImportBatch, verbose_name="lote", on_delete=models.CASCADE, related_name="orders"
    )
    external_no = models.CharField("número externo", max_length=EXTERNAL_MAX)
    data = models.JSONField("datos normalizados", default=dict)
    raw = models.JSONField("datos crudos", default=dict)
    content_hash = models.CharField("hash de contenido", max_length=64, blank=True)
    status = models.CharField("estado", max_length=10, choices=StagedStatus.choices)
    comparison = models.CharField(
        "comparación", max_length=10, choices=Comparison.choices, blank=True
    )
    target_order_id = models.UUIDField("orden existente", null=True, blank=True)
    target_updated_at = models.DateTimeField("versión comparada", null=True, blank=True)
    result = models.CharField(
        "resultado", max_length=10, choices=StagedResult.choices, blank=True, default=""
    )
    result_order_id = models.UUIDField("orden resultante", null=True, blank=True)
    source_file = models.ForeignKey(
        ImportFile,
        verbose_name="archivo",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    source_row = models.PositiveIntegerField("fila", null=True, blank=True)

    class Meta:
        verbose_name = "orden en staging"
        verbose_name_plural = "órdenes en staging"
        ordering = ["batch", "source_row", "external_no"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["id", "batch"], name="imp_staged_id_batch_uniq"),
            _choices("imp_staged_status_valid", "status", StagedStatus),
            models.UniqueConstraint(
                fields=["batch", "external_no"],
                condition=~Q(external_no=""),
                name="imp_staged_external_uniq",
            ),
        ]


class StagedOrderLine(UUIDModel):
    """Componente con su origen exacto. Los campos sin significado confirmado quedan en ``raw``."""

    company = _company()
    batch = models.ForeignKey(
        ImportBatch, verbose_name="lote", on_delete=models.CASCADE, related_name="lines"
    )
    staged_order = models.ForeignKey(
        StagedOrder,
        verbose_name="orden en staging",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="lines",
    )
    source_file = models.ForeignKey(
        ImportFile, verbose_name="archivo", on_delete=models.PROTECT, related_name="+"
    )
    source_row = models.PositiveIntegerField("fila")
    raw = models.JSONField("datos crudos", default=dict)
    data = models.JSONField("datos normalizados", default=dict)
    content_hash = models.CharField("hash de la línea", max_length=64)
    status = models.CharField("estado", max_length=10, choices=StagedStatus.choices)

    class Meta:
        verbose_name = "línea en staging"
        verbose_name_plural = "líneas en staging"
        ordering = ["batch", "source_row"]
        default_permissions = ()


class ImportMessage(UUIDModel):
    company = _company()
    batch = models.ForeignKey(
        ImportBatch, verbose_name="lote", on_delete=models.CASCADE, related_name="messages"
    )
    file = models.ForeignKey(
        ImportFile,
        verbose_name="archivo",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    row = models.PositiveIntegerField("fila", null=True, blank=True)
    staged_order = models.ForeignKey(
        StagedOrder,
        verbose_name="orden en staging",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="messages",
    )
    severity = models.CharField("severidad", max_length=10, choices=Severity.choices)
    code = models.CharField("código", max_length=50)
    field = models.CharField("campo", max_length=50, blank=True)
    message = models.CharField("mensaje", max_length=TEXT_MAX)
    created_at = models.DateTimeField("fecha", auto_now_add=True)

    class Meta:
        verbose_name = "mensaje de importación"
        verbose_name_plural = "mensajes de importación"
        ordering = ["batch", "row", "created_at"]
        default_permissions = ()
        constraints = [_choices("imp_msg_severity_valid", "severity", Severity)]
