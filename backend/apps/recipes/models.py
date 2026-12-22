"""Recetas, formulaciones y versiones (Sprint 05).

Una receta pertenece a una empresa y a un producto. Su contenido productivo vive en versiones:
solo el borrador se edita, la aprobada es inmutable y obsoletarla solo cambia su estado.

Reglas que garantiza PostgreSQL además de los servicios (migración 0002):

- Códigos únicos sin distinguir mayúsculas: tipo y receta por empresa; parámetro por versión.
- FK compuestas: producto, tipo, versión, material, tipo de equipo y adjunto de la misma empresa.
- Número de versión único por receta; número de línea único por versión; como máximo una línea
  de balance; dos líneas indistinguibles (mismo material, fase y secuencia) se rechazan.
- Disparadores: transiciones válidas del estado (incluida la devolución de en revisión a
  borrador), contenido inmutable fuera del borrador (la aprobada solo pasa a obsoleta), política
  copiada, hash y aprobación escritos solo al aprobar, hijos editables solo en borrador (con la
  versión bloqueada mientras se escriben), decisiones de solo inserción y datos de identidad de
  tipo y receta inmutables.
- Restricción de exclusión (``btree_gist``): dos versiones aprobadas de la misma receta no
  tienen vigencias solapadas.
"""

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Lower

from apps.assets.models import EquipmentType
from apps.catalog.models import Material, Product, UnitOfMeasure
from apps.common.models import TimestampedModel, UUIDModel
from apps.organization.models import Company

CODE_MAX = 50
NAME_MAX = 200
DESCRIPTION_MAX = 2000
PHASE_MAX = 50
FILE_NAME_MAX = 200
QTY_DIGITS = 24
QTY_PLACES = 6  # «Decimal con 6 decimales internos» (A4).
PCT_DIGITS = 9
HASH_SCHEMA = 1
MAX_LINES = 500
MAX_PARAMETERS = 200
MAX_ATTACHMENTS = 20
ATTACHMENT_MAX_BYTES = 10 * 1024 * 1024
# Tamaño total de los adjuntos de una versión (además del límite por archivo).
ATTACHMENTS_TOTAL_MAX_BYTES = 50 * 1024 * 1024

PERMISSIONS = [
    ("view", "Consultar recetas y versiones"),
    ("create", "Crear recetas y versiones"),
    ("edit_draft", "Editar versiones en borrador"),
    ("submit", "Enviar versiones a revisión"),
    ("approve", "Aprobar, devolver a borrador o rechazar versiones"),
    ("obsolete", "Obsoletar versiones aprobadas"),
    ("compare", "Comparar versiones"),
    ("manage_types", "Administrar tipos de receta y su política"),
    ("manage_policy", "Administrar la política de recetas de la empresa"),
]


class SumRule(models.TextChoices):
    NONE = "none", "Sin regla de suma"
    EQUAL_BASE = "equal_base", "Suma igual a la cantidad base"


class VersionStatus(models.TextChoices):
    DRAFT = "draft", "Borrador"
    IN_REVIEW = "in_review", "En revisión"
    APPROVED = "approved", "Aprobada"
    REJECTED = "rejected", "Rechazada"
    OBSOLETE = "obsolete", "Obsoleta"


class ToleranceMode(models.TextChoices):
    PERCENTAGE = "percentage", "Porcentaje"
    ABSOLUTE = "absolute", "Absoluta"


class DecisionType(models.TextChoices):
    SUBMIT = "submit", "Enviada a revisión"
    APPROVE = "approve", "Aprobada"
    RETURN = "return", "Devuelta a borrador"
    REJECT = "reject", "Rechazada"
    OBSOLETE = "obsolete", "Obsoleta"


class DocumentType(models.TextChoices):
    SPECIFICATION = "specification", "Especificación"
    PROCEDURE = "procedure", "Procedimiento"
    SAFETY = "safety", "Hoja de seguridad"
    QUALITY = "quality", "Calidad"
    OTHER = "other", "Otro"


def _choices(name: str, field: str, choices: type[models.TextChoices]) -> models.CheckConstraint:
    return models.CheckConstraint(
        condition=Q(**{f"{field}__in": [c.value for c in choices]}), name=name
    )


def _code(prefix: str) -> models.CheckConstraint:
    return models.CheckConstraint(
        condition=Q(code__regex=rf"^[[:alnum:]_./-]{{1,{CODE_MAX}}}$"), name=f"{prefix}_code_valid"
    )


def _name(prefix: str, field: str = "name", max_length: int = NAME_MAX) -> models.CheckConstraint:
    return models.CheckConstraint(
        condition=Q(**{f"{field}__regex": rf"^[^\s](.{{0,{max_length - 2}}}[^\s])?$"}),
        name=f"{prefix}_{field}_valid",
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


def _qty(label: str, **kwargs: object) -> models.DecimalField:  # type: ignore[type-arg]
    return models.DecimalField(label, max_digits=QTY_DIGITS, decimal_places=QTY_PLACES, **kwargs)  # type: ignore[arg-type]


def _pct(label: str, **kwargs: object) -> models.DecimalField:  # type: ignore[type-arg]
    return models.DecimalField(label, max_digits=PCT_DIGITS, decimal_places=QTY_PLACES, **kwargs)  # type: ignore[arg-type]


class RecipeModel(UUIDModel, TimestampedModel):
    created_by = _actor("creado por")
    updated_by = _actor("modificado por")

    entity_type: str = ""

    class Meta:
        abstract = True


# --- Tipo de receta (política) ------------------------------------------------------------------


class RecipeType(RecipeModel):
    """Tipo de receta de una empresa y su política. La versión copia la política al aprobarse."""

    entity_type = "recipe_type"

    company = models.ForeignKey(
        Company, verbose_name="empresa", on_delete=models.PROTECT, related_name="+"
    )
    code = models.CharField("código", max_length=CODE_MAX)
    name = models.CharField("nombre", max_length=NAME_MAX)
    description = models.TextField("descripción", max_length=DESCRIPTION_MAX, blank=True)
    is_active = models.BooleanField("activo", default=True)
    sum_rule = models.CharField(
        "regla de suma", max_length=20, choices=SumRule.choices, default=SumRule.EQUAL_BASE
    )
    # Porcentaje de la cantidad base: tolerancia de la suma y del residuo de redondeo.
    sum_tolerance_percent = _pct("tolerancia de suma (%)", default=0)
    allow_repeated_materials = models.BooleanField("materiales repetidos", default=False)

    class Meta:
        verbose_name = "tipo de receta"
        verbose_name_plural = "tipos de receta"
        ordering = ["code"]
        default_permissions = ()
        permissions = PERMISSIONS
        constraints = [
            models.UniqueConstraint("company", Lower("code"), name="rcp_type_code_ci_uniq"),
            models.UniqueConstraint(fields=["id", "company"], name="rcp_type_id_company_uniq"),
            _code("rcp_type"),
            _name("rcp_type"),
            _choices("rcp_type_sum_rule_valid", "sum_rule", SumRule),
            models.CheckConstraint(
                condition=Q(sum_tolerance_percent__gte=0, sum_tolerance_percent__lte=100),
                name="rcp_type_sum_tolerance_range",
            ),
        ]
        indexes = [models.Index(fields=["company", "is_active"], name="rcp_type_company_idx")]

    def __str__(self) -> str:
        return f"{self.code} · {self.name}"

    def policy(self) -> dict[str, object]:
        """Política productiva vigente del tipo: entra en el hash y se copia al aprobar.

        Los decimales van como texto de escala fija. El control dual es gobernanza de la empresa
        (``RecipePolicy``): no es contenido productivo y no entra en el hash.
        """
        from .hashing import fixed

        return {
            "sum_rule": self.sum_rule,
            "sum_tolerance_percent": fixed(self.sum_tolerance_percent),
            "allow_repeated_materials": self.allow_repeated_materials,
        }


# --- Política de recetas de la empresa ----------------------------------------------------------


class RecipePolicy(RecipeModel):
    """Política única de recetas por empresa. Sin registro, rige el valor por defecto."""

    entity_type = "recipe_policy"
    DEFAULT_DUAL_CONTROL = True

    company = models.OneToOneField(
        Company, verbose_name="empresa", on_delete=models.PROTECT, related_name="+"
    )
    # Quien creó, editó o envió una versión no la aprueba, devuelve ni rechaza.
    require_dual_control = models.BooleanField("doble control", default=DEFAULT_DUAL_CONTROL)

    class Meta:
        verbose_name = "política de recetas"
        verbose_name_plural = "políticas de recetas"
        default_permissions = ()

    def __str__(self) -> str:
        return f"Política de recetas de {self.company_id}"

    @classmethod
    def dual_control_for(cls, company_id: object) -> bool:
        value = (
            cls.objects.filter(company_id=company_id)
            .values_list("require_dual_control", flat=True)
            .first()
        )
        return cls.DEFAULT_DUAL_CONTROL if value is None else bool(value)


# --- Receta -------------------------------------------------------------------------------------


class Recipe(RecipeModel):
    entity_type = "recipe"

    company = models.ForeignKey(
        Company, verbose_name="empresa", on_delete=models.PROTECT, related_name="+"
    )
    code = models.CharField("código", max_length=CODE_MAX)
    name = models.CharField("nombre", max_length=NAME_MAX)
    description = models.TextField("descripción", max_length=DESCRIPTION_MAX, blank=True)
    product = models.ForeignKey(
        Product, verbose_name="producto", on_delete=models.PROTECT, related_name="recipes"
    )
    recipe_type = models.ForeignKey(
        RecipeType, verbose_name="tipo de receta", on_delete=models.PROTECT, related_name="recipes"
    )
    is_active = models.BooleanField("activa", default=True)

    class Meta:
        verbose_name = "receta"
        verbose_name_plural = "recetas"
        ordering = ["code"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint("company", Lower("code"), name="rcp_recipe_code_ci_uniq"),
            models.UniqueConstraint(fields=["id", "company"], name="rcp_recipe_id_company_uniq"),
            _code("rcp_recipe"),
            _name("rcp_recipe"),
        ]
        indexes = [
            models.Index(fields=["company", "is_active"], name="rcp_recipe_company_idx"),
            models.Index(fields=["product", "is_active"], name="rcp_recipe_product_idx"),
            models.Index(fields=["recipe_type"], name="rcp_recipe_type_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.code} · {self.name}"


# --- Versión ------------------------------------------------------------------------------------


class RecipeVersion(RecipeModel):
    entity_type = "recipe_version"

    company = models.ForeignKey(
        Company, verbose_name="empresa", on_delete=models.PROTECT, related_name="+"
    )
    recipe = models.ForeignKey(
        Recipe, verbose_name="receta", on_delete=models.PROTECT, related_name="versions"
    )
    version_no = models.PositiveIntegerField("número de versión")
    status = models.CharField(
        "estado", max_length=20, choices=VersionStatus.choices, default=VersionStatus.DRAFT
    )
    base_quantity = _qty("cantidad base")
    base_uom = models.ForeignKey(
        UnitOfMeasure, verbose_name="unidad base", on_delete=models.PROTECT, related_name="+"
    )
    # Informativo: no altera la cantidad base, las líneas ni la regla de suma (A0.7).
    expected_yield_percent = _pct("rendimiento esperado (%)", null=True, blank=True)
    min_scale_quantity = _qty("cantidad mínima a escalar", null=True, blank=True)
    max_scale_quantity = _qty("cantidad máxima a escalar", null=True, blank=True)
    effective_from = models.DateField("vigente desde")
    effective_to = models.DateField("vigente hasta", null=True, blank=True)
    change_summary = models.TextField("resumen del cambio", max_length=DESCRIPTION_MAX, blank=True)
    cloned_from = models.ForeignKey(
        "self",
        verbose_name="clonada de",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    # Usuarios que modificaron el contenido del borrador (separación de funciones).
    editor_ids = models.JSONField("editores", default=list, blank=True)
    # Política productiva copiada al aprobar (la del hash).
    policy_snapshot = models.JSONField("política aprobada", default=dict, blank=True)
    # Control dual aplicado al aprobar: se conserva para auditoría, fuera del hash.
    dual_control_applied = models.BooleanField("doble control aplicado", null=True, blank=True)
    hash_schema = models.PositiveSmallIntegerField("esquema del hash", null=True, blank=True)
    content_hash = models.CharField("hash de contenido", max_length=64, blank=True)
    submitted_by = _actor("enviada por")
    submitted_at = models.DateTimeField("enviada", null=True, blank=True)
    approved_by = _actor("aprobada por")
    approved_at = models.DateTimeField("aprobada", null=True, blank=True)
    obsoleted_by = _actor("obsoletada por")
    obsoleted_at = models.DateTimeField("obsoletada", null=True, blank=True)

    class Meta:
        verbose_name = "versión de receta"
        verbose_name_plural = "versiones de receta"
        ordering = ["recipe", "-version_no"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["recipe", "version_no"], name="rcp_ver_no_uniq"),
            models.UniqueConstraint(fields=["id", "company"], name="rcp_ver_id_company_uniq"),
            _choices("rcp_ver_status_valid", "status", VersionStatus),
            models.CheckConstraint(condition=Q(version_no__gte=1), name="rcp_ver_no_positive"),
            models.CheckConstraint(
                condition=Q(base_quantity__gt=0), name="rcp_ver_base_quantity_positive"
            ),
            models.CheckConstraint(
                condition=Q(expected_yield_percent__isnull=True)
                | Q(expected_yield_percent__gt=0, expected_yield_percent__lte=100),
                name="rcp_ver_yield_range",
            ),
            models.CheckConstraint(
                condition=Q(min_scale_quantity__isnull=True) | Q(min_scale_quantity__gt=0),
                name="rcp_ver_min_scale_positive",
            ),
            models.CheckConstraint(
                condition=Q(min_scale_quantity__isnull=True)
                | Q(max_scale_quantity__isnull=True)
                | Q(min_scale_quantity__lte=F("max_scale_quantity")),
                name="rcp_ver_scale_range",
            ),
            models.CheckConstraint(
                condition=Q(effective_to__isnull=True) | Q(effective_to__gte=F("effective_from")),
                name="rcp_ver_effective_range",
            ),
            models.CheckConstraint(
                condition=~Q(status__in=["approved", "obsolete"])
                | Q(
                    content_hash__regex=r"^[0-9a-f]{64}$",
                    hash_schema__isnull=False,
                    approved_by__isnull=False,
                    approved_at__isnull=False,
                    dual_control_applied__isnull=False,
                ),
                name="rcp_ver_approved_has_hash",
            ),
            models.CheckConstraint(
                condition=~Q(status="obsolete")
                | Q(obsoleted_by__isnull=False, obsoleted_at__isnull=False),
                name="rcp_ver_obsolete_has_actor",
            ),
        ]
        indexes = [
            models.Index(fields=["company", "status"], name="rcp_ver_company_status_idx"),
            models.Index(fields=["recipe", "status"], name="rcp_ver_recipe_status_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.recipe.code} v{self.version_no}"

    @property
    def is_draft(self) -> bool:
        return self.status == VersionStatus.DRAFT


class RecipeComponent(UUIDModel):
    """Línea de la versión: se identifica por su número de línea, nunca por el material."""

    entity_type = "recipe_component"

    company = models.ForeignKey(
        Company, verbose_name="empresa", on_delete=models.PROTECT, related_name="+"
    )
    version = models.ForeignKey(
        RecipeVersion, verbose_name="versión", on_delete=models.CASCADE, related_name="components"
    )
    line_no = models.PositiveIntegerField("número de línea")
    sequence = models.PositiveIntegerField("secuencia")
    phase = models.CharField("fase", max_length=PHASE_MAX, blank=True)
    material = models.ForeignKey(
        Material, verbose_name="material", on_delete=models.PROTECT, related_name="+"
    )
    # Proporcional: cantidad para la cantidad base de la versión (A0.2).
    quantity = _qty("cantidad")
    uom = models.ForeignKey(
        UnitOfMeasure, verbose_name="unidad", on_delete=models.PROTECT, related_name="+"
    )
    tolerance_mode = models.CharField(
        "modo de tolerancia",
        max_length=20,
        choices=ToleranceMode.choices,
        default=ToleranceMode.PERCENTAGE,
    )
    lower_tolerance = _qty("tolerancia inferior", default=0)
    upper_tolerance = _qty("tolerancia superior", default=0)
    optional = models.BooleanField("opcional", default=False)
    is_balance = models.BooleanField("línea de balance", default=False)

    class Meta:
        verbose_name = "componente de receta"
        verbose_name_plural = "componentes de receta"
        ordering = ["version", "line_no"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["version", "line_no"], name="rcp_comp_line_uniq"),
            models.UniqueConstraint(
                fields=["version"], condition=Q(is_balance=True), name="rcp_comp_one_balance"
            ),
            models.UniqueConstraint(
                fields=["version", "material", "phase", "sequence"],
                name="rcp_comp_distinguishable",
            ),
            models.CheckConstraint(condition=Q(line_no__gte=1), name="rcp_comp_line_positive"),
            models.CheckConstraint(condition=Q(sequence__gte=1), name="rcp_comp_seq_positive"),
            models.CheckConstraint(condition=Q(quantity__gt=0), name="rcp_comp_qty_positive"),
            _choices("rcp_comp_tol_mode_valid", "tolerance_mode", ToleranceMode),
            models.CheckConstraint(
                condition=Q(lower_tolerance__gte=0, upper_tolerance__gte=0),
                name="rcp_comp_tol_non_negative",
            ),
            models.CheckConstraint(
                condition=~Q(tolerance_mode="percentage")
                | Q(lower_tolerance__lte=100, upper_tolerance__lte=100),
                name="rcp_comp_tol_pct_range",
            ),
            models.CheckConstraint(
                condition=~Q(tolerance_mode="absolute") | Q(lower_tolerance__lte=F("quantity")),
                name="rcp_comp_tol_abs_lower",
            ),
            models.CheckConstraint(
                condition=Q(phase="") | Q(phase__regex=rf"^[^\s](.{{0,{PHASE_MAX - 2}}}[^\s])?$"),
                name="rcp_comp_phase_valid",
            ),
        ]
        indexes = [models.Index(fields=["material"], name="rcp_comp_material_idx")]


class ProcessParameter(UUIDModel):
    entity_type = "process_parameter"

    company = models.ForeignKey(
        Company, verbose_name="empresa", on_delete=models.PROTECT, related_name="+"
    )
    version = models.ForeignKey(
        RecipeVersion, verbose_name="versión", on_delete=models.CASCADE, related_name="parameters"
    )
    code = models.CharField("código", max_length=CODE_MAX)
    name = models.CharField("nombre", max_length=NAME_MAX)
    equipment_type = models.ForeignKey(
        EquipmentType,
        verbose_name="tipo de equipo",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    target = _qty("objetivo")
    min_value = _qty("mínimo")
    max_value = _qty("máximo")
    uom = models.ForeignKey(
        UnitOfMeasure,
        verbose_name="unidad",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )

    class Meta:
        verbose_name = "parámetro de proceso"
        verbose_name_plural = "parámetros de proceso"
        ordering = ["version", "code"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint("version", Lower("code"), name="rcp_param_code_ci_uniq"),
            _code("rcp_param"),
            _name("rcp_param"),
            models.CheckConstraint(
                condition=Q(min_value__lte=F("target"), target__lte=F("max_value")),
                name="rcp_param_range",
            ),
        ]


class ApprovalDecision(UUIDModel):
    """Envío, aprobación, devolución, rechazo y obsolescencia de una versión. Solo inserción."""

    entity_type = "recipe_decision"

    company = models.ForeignKey(
        Company, verbose_name="empresa", on_delete=models.PROTECT, related_name="+"
    )
    version = models.ForeignKey(
        RecipeVersion, verbose_name="versión", on_delete=models.PROTECT, related_name="decisions"
    )
    decision = models.CharField("decisión", max_length=20, choices=DecisionType.choices)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="usuario", on_delete=models.PROTECT, related_name="+"
    )
    comment = models.TextField("comentario", max_length=DESCRIPTION_MAX, blank=True)
    content_hash = models.CharField("hash de contenido", max_length=64, blank=True)
    created_at = models.DateTimeField("fecha", auto_now_add=True)

    class Meta:
        verbose_name = "decisión de aprobación"
        verbose_name_plural = "decisiones de aprobación"
        ordering = ["version", "created_at"]
        default_permissions = ()
        constraints = [
            _choices("rcp_dec_decision_valid", "decision", DecisionType),
            models.CheckConstraint(
                condition=~Q(decision__in=["return", "reject", "obsolete"]) | ~Q(comment=""),
                name="rcp_dec_reason_required",
            ),
        ]
        indexes = [models.Index(fields=["version", "created_at"], name="rcp_dec_version_idx")]


class RecipeAttachment(UUIDModel):
    """Documento adjunto a una versión. El contenido se guarda en la base y nunca se ejecuta."""

    entity_type = "recipe_attachment"

    company = models.ForeignKey(
        Company, verbose_name="empresa", on_delete=models.PROTECT, related_name="+"
    )
    version = models.ForeignKey(
        RecipeVersion, verbose_name="versión", on_delete=models.CASCADE, related_name="attachments"
    )
    file_name = models.CharField("nombre", max_length=FILE_NAME_MAX)
    document_type = models.CharField(
        "tipo de documento", max_length=20, choices=DocumentType.choices
    )
    content_type = models.CharField("tipo de contenido", max_length=100)
    size = models.PositiveIntegerField("tamaño")
    sha256 = models.CharField("SHA-256", max_length=64)
    is_binding = models.BooleanField("vinculante", default=False)
    content = models.BinaryField("contenido")
    created_by = _actor("cargado por")
    created_at = models.DateTimeField("cargado", auto_now_add=True)

    class Meta:
        verbose_name = "adjunto de receta"
        verbose_name_plural = "adjuntos de receta"
        ordering = ["version", "file_name"]
        default_permissions = ()
        constraints = [
            _choices("rcp_att_doc_type_valid", "document_type", DocumentType),
            models.CheckConstraint(
                condition=Q(sha256__regex=r"^[0-9a-f]{64}$"), name="rcp_att_sha"
            ),
            models.CheckConstraint(
                condition=Q(size__gt=0, size__lte=ATTACHMENT_MAX_BYTES), name="rcp_att_size_range"
            ),
            models.UniqueConstraint(fields=["version", "sha256"], name="rcp_att_sha_uniq"),
        ]
