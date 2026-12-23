"""Catálogo corporativo neutral: unidades globales, categorías, materiales, productos y códigos.

Reglas que garantiza PostgreSQL (además de los servicios):

- Códigos únicos sin distinguir mayúsculas en su ámbito (índices únicos sobre ``Lower``).
- Unidades: factor positivo, decimales 0..12, la base tiene factor 1 y offset 0, una sola base
  por dimensión (índice único parcial) y la base no se desactiva.
- Categorías: padre de la misma empresa (FK compuesta), sin autociclo; ciclos indirectos y
  profundidad máxima por disparador (migración 0002).
- Material, producto y código alterno: la categoría y el propietario son de la misma empresa
  (FK compuestas); vida útil coherente con el control de vencimiento; presentación completa.
- Código alterno: exactamente un propietario y sin vigencias activas solapadas para empresa,
  tipo, sistema y código (restricción de exclusión con ``btree_gist``, migración 0002).
- Nada se elimina físicamente (``PROTECT``); el estado se maneja con ``is_active``.
"""

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower

from apps.common.models import TimestampedModel, UUIDModel
from apps.organization.models import Company

CODE_MAX = 50
NAME_MAX = 200
DESCRIPTION_MAX = 2000
SHELF_LIFE_MAX = 36500
DECIMAL_DIGITS = 24
DECIMAL_PLACES = 12
DISPLAY_DECIMALS_MAX = 12

# Permisos del catálogo (sin los permisos por defecto de Django).
PERMISSIONS = [
    ("view_catalog", "Consultar unidades y catálogos activos"),
    ("manage_materials", "Administrar materiales y sus códigos alternos"),
    ("manage_products", "Administrar productos y sus códigos alternos"),
    ("manage_categories", "Administrar categorías de materiales y productos"),
    ("manage_units", "Administrar unidades de medida globales"),
    ("import_catalog", "Validar y ejecutar importaciones de catálogo"),
    ("export_catalog", "Exportar catálogos"),
    ("view_history", "Consultar el historial del catálogo"),
    ("manage_third_parties", "Administrar terceros: clientes, proveedores y propietarios"),
]


def _code_check(
    name: str, field: str = "code", max_length: int = CODE_MAX
) -> models.CheckConstraint:
    """Código con longitud válida y solo letras Unicode, dígitos, punto, guion, guion bajo o
    barra (igual que ``validators.clean_code``). ``[[:alnum:]]`` sigue la clasificación Unicode
    del ``LC_CTYPE`` de la base (``en_US.utf8`` en Compose y CI)."""
    return models.CheckConstraint(
        condition=Q(**{f"{field}__regex": rf"^[[:alnum:]_./-]{{1,{max_length}}}$"}),
        name=name,
    )


def _trimmed_check(name: str, field: str, max_length: int) -> models.CheckConstraint:
    """Texto obligatorio, recortado (sin espacios al inicio ni al final) y con longitud válida."""
    return models.CheckConstraint(
        condition=Q(**{f"{field}__regex": rf"^[^\s](.{{0,{max_length - 2}}}[^\s])?$"}),
        name=name,
    )


class MaterialType(models.TextChoices):
    RAW_MATERIAL = "raw_material", "Materia prima"
    PACKAGING = "packaging", "Empaque"
    CONSUMABLE = "consumable", "Consumible"
    SEMI_FINISHED = "semi_finished", "Semielaborado"
    OTHER = "other", "Otro"


class ImportStatus(models.TextChoices):
    UPLOADED = "uploaded", "Cargada"
    VALIDATING = "validating", "Validando"
    INVALID = "invalid", "Con errores"
    VALIDATED = "validated", "Validada"
    EXECUTING = "executing", "Ejecutando"
    COMPLETED = "completed", "Completada"
    FAILED = "failed", "Fallida"
    EXPIRED = "expired", "Vencida"


class RowStatus(models.TextChoices):
    VALID = "valid", "Válida"
    INVALID = "invalid", "Inválida"
    CREATED = "created", "Creada"
    UPDATED = "updated", "Actualizada"
    SKIPPED = "skipped", "Omitida"


class CatalogModel(UUIDModel, TimestampedModel):
    is_active = models.BooleanField("activo", default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="creado por",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="modificado por",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )

    entity_type: str = ""

    class Meta:
        abstract = True

    def __str__(self) -> str:
        return f"{self.code} · {self.name}"  # type: ignore[attr-defined]


# --- Unidades -----------------------------------------------------------------------------------


class Dimension(UUIDModel):
    """Magnitud física (masa, volumen...). Se agregan como datos, no como código."""

    code = models.CharField("código", max_length=30, unique=True)
    name = models.CharField("nombre", max_length=100)
    sort_order = models.PositiveSmallIntegerField("orden", default=0)
    # Límite inferior físico en la unidad base (p. ej. cero absoluto en °C); nulo si no aplica.
    minimum_base_value = models.DecimalField(
        "mínimo en unidad base",
        max_digits=DECIMAL_DIGITS,
        decimal_places=DECIMAL_PLACES,
        null=True,
        blank=True,
    )

    class Meta:
        verbose_name = "dimensión"
        verbose_name_plural = "dimensiones"
        ordering = ["sort_order", "code"]
        default_permissions = ()

    def __str__(self) -> str:
        return self.name


class UnitOfMeasure(CatalogModel):
    entity_type = "unit"

    code = models.CharField("código", max_length=20)
    name = models.CharField("nombre", max_length=100)
    symbol = models.CharField("símbolo", max_length=20)
    dimension = models.ForeignKey(
        Dimension, verbose_name="dimensión", on_delete=models.PROTECT, related_name="units"
    )
    factor = models.DecimalField("factor", max_digits=DECIMAL_DIGITS, decimal_places=DECIMAL_PLACES)
    offset = models.DecimalField(
        "offset", max_digits=DECIMAL_DIGITS, decimal_places=DECIMAL_PLACES, default=0
    )
    display_decimals = models.PositiveSmallIntegerField("decimales de presentación", default=2)
    is_base = models.BooleanField("unidad base", default=False)

    class Meta:
        verbose_name = "unidad de medida"
        verbose_name_plural = "unidades de medida"
        ordering = ["dimension__sort_order", "-is_base", "code"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(Lower("code"), name="cat_unit_code_ci_uniq"),
            _code_check("cat_unit_code_valid", max_length=20),
            _trimmed_check("cat_unit_name_valid", "name", 100),
            _trimmed_check("cat_unit_symbol_valid", "symbol", 20),
            models.CheckConstraint(condition=Q(factor__gt=0), name="cat_unit_factor_positive"),
            models.CheckConstraint(
                condition=Q(display_decimals__gte=0, display_decimals__lte=DISPLAY_DECIMALS_MAX),
                name="cat_unit_display_decimals_range",
            ),
            models.CheckConstraint(
                condition=Q(is_base=False) | Q(factor=1, offset=0),
                name="cat_unit_base_is_identity",
            ),
            models.CheckConstraint(
                condition=Q(is_base=False) | Q(is_active=True), name="cat_unit_base_active"
            ),
            models.UniqueConstraint(
                fields=["dimension"], condition=Q(is_base=True), name="cat_unit_one_base_per_dim"
            ),
        ]
        indexes = [
            models.Index(fields=["dimension", "is_active"], name="cat_unit_dim_active_idx"),
        ]


# --- Categorías ---------------------------------------------------------------------------------


class Category(CatalogModel):
    company = models.ForeignKey(
        Company, verbose_name="empresa", on_delete=models.PROTECT, related_name="+"
    )
    code = models.CharField("código", max_length=CODE_MAX)
    name = models.CharField("nombre", max_length=150)
    description = models.TextField("descripción", max_length=1000, blank=True)
    parent = models.ForeignKey(
        "self",
        verbose_name="categoría padre",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="children",
    )
    sort_order = models.PositiveIntegerField("orden", default=0)

    catalog_type: str = ""

    class Meta:
        abstract = True


def _category_meta(prefix: str) -> list[models.BaseConstraint]:
    return [
        models.UniqueConstraint("company", Lower("code"), name=f"{prefix}_code_ci_uniq"),
        # Destino de las FK compuestas (categoría, empresa) de hijas y elementos.
        models.UniqueConstraint(fields=["id", "company"], name=f"{prefix}_id_company_uniq"),
        _code_check(f"{prefix}_code_valid"),
        _trimmed_check(f"{prefix}_name_valid", "name", 150),
        models.CheckConstraint(
            condition=Q(parent__isnull=True) | ~Q(parent=models.F("id")),
            name=f"{prefix}_not_own_parent",
        ),
    ]


class MaterialCategory(Category):
    entity_type = "material_category"
    catalog_type = "material"

    class Meta:
        verbose_name = "categoría de materiales"
        verbose_name_plural = "categorías de materiales"
        ordering = ["sort_order", "name"]
        default_permissions = ()
        constraints = _category_meta("cat_mcat")
        indexes = [
            models.Index(fields=["company", "is_active"], name="cat_mcat_company_active_idx"),
            models.Index(
                fields=["company", "parent", "sort_order"], name="cat_mcat_parent_order_idx"
            ),
        ]


class ProductCategory(Category):
    entity_type = "product_category"
    catalog_type = "product"

    class Meta:
        verbose_name = "categoría de productos"
        verbose_name_plural = "categorías de productos"
        ordering = ["sort_order", "name"]
        default_permissions = ()
        constraints = _category_meta("cat_pcat")
        indexes = [
            models.Index(fields=["company", "is_active"], name="cat_pcat_company_active_idx"),
            models.Index(
                fields=["company", "parent", "sort_order"], name="cat_pcat_parent_order_idx"
            ),
        ]


# --- Materiales y productos ---------------------------------------------------------------------


class CatalogItem(CatalogModel):
    company = models.ForeignKey(
        Company, verbose_name="empresa", on_delete=models.PROTECT, related_name="+"
    )
    code = models.CharField("código", max_length=CODE_MAX)
    name = models.CharField("nombre", max_length=NAME_MAX)
    description = models.TextField("descripción", max_length=DESCRIPTION_MAX, blank=True)
    base_uom = models.ForeignKey(
        UnitOfMeasure, verbose_name="unidad base", on_delete=models.PROTECT, related_name="+"
    )
    lot_control = models.BooleanField("control de lote", default=False)
    expiry_control = models.BooleanField("control de vencimiento", default=False)
    shelf_life_days = models.PositiveIntegerField("vida útil (días)", null=True, blank=True)

    catalog_type: str = ""

    class Meta:
        abstract = True


def _item_constraints(prefix: str) -> list[models.BaseConstraint]:
    return [
        models.UniqueConstraint("company", Lower("code"), name=f"{prefix}_code_ci_uniq"),
        models.UniqueConstraint(fields=["id", "company"], name=f"{prefix}_id_company_uniq"),
        _code_check(f"{prefix}_code_valid"),
        _trimmed_check(f"{prefix}_name_valid", "name", NAME_MAX),
        models.CheckConstraint(
            condition=Q(shelf_life_days__isnull=True)
            | Q(shelf_life_days__gte=1, shelf_life_days__lte=SHELF_LIFE_MAX),
            name=f"{prefix}_shelf_life_range",
        ),
        models.CheckConstraint(
            condition=Q(expiry_control=True, shelf_life_days__isnull=False)
            | Q(expiry_control=False, shelf_life_days__isnull=True),
            name=f"{prefix}_shelf_life_matches_expiry",
        ),
    ]


class Material(CatalogItem):
    entity_type = "material"
    catalog_type = "material"

    Type = MaterialType

    category = models.ForeignKey(
        MaterialCategory,
        verbose_name="categoría",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="materials",
    )
    material_type = models.CharField("tipo", max_length=20, choices=Type.choices)

    class Meta:
        verbose_name = "material"
        verbose_name_plural = "materiales"
        ordering = ["code"]
        default_permissions = ()
        permissions = PERMISSIONS
        constraints = [
            *_item_constraints("cat_mat"),
            models.CheckConstraint(
                condition=Q(material_type__in=[choice.value for choice in MaterialType]),
                name="cat_mat_type_valid",
            ),
        ]
        indexes = [
            models.Index(fields=["company", "is_active"], name="cat_mat_company_active_idx"),
            models.Index(fields=["company", "category"], name="cat_mat_company_cat_idx"),
            models.Index(fields=["company", "name"], name="cat_mat_company_name_idx"),
            models.Index(fields=["base_uom"], name="cat_mat_base_uom_idx"),
        ]


class Product(CatalogItem):
    entity_type = "product"
    catalog_type = "product"

    category = models.ForeignKey(
        ProductCategory,
        verbose_name="categoría",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="products",
    )
    presentation_description = models.CharField(
        "descripción de presentación", max_length=200, blank=True
    )
    presentation_quantity = models.DecimalField(
        "cantidad de presentación",
        max_digits=DECIMAL_DIGITS,
        decimal_places=DECIMAL_PLACES,
        null=True,
        blank=True,
    )
    presentation_uom = models.ForeignKey(
        UnitOfMeasure,
        verbose_name="unidad de presentación",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )

    class Meta:
        verbose_name = "producto"
        verbose_name_plural = "productos"
        ordering = ["code"]
        default_permissions = ()
        constraints = [
            *_item_constraints("cat_prod"),
            models.CheckConstraint(
                condition=Q(presentation_quantity__isnull=True, presentation_uom__isnull=True)
                | Q(presentation_quantity__gt=0, presentation_uom__isnull=False),
                name="cat_prod_presentation_complete",
            ),
        ]
        indexes = [
            models.Index(fields=["company", "is_active"], name="cat_prod_company_active_idx"),
            models.Index(fields=["company", "category"], name="cat_prod_company_cat_idx"),
            models.Index(fields=["company", "name"], name="cat_prod_company_name_idx"),
            models.Index(fields=["base_uom"], name="cat_prod_base_uom_idx"),
            models.Index(fields=["presentation_uom"], name="cat_prod_pres_uom_idx"),
        ]


# --- Códigos alternos ---------------------------------------------------------------------------


class AlternateCode(CatalogModel):
    """Código externo (ERP, cliente...) de un material o de un producto, con FK reales.

    ``catalog_type`` indica cuál de las dos FK está definida; PostgreSQL exige la coherencia
    y la misma empresa del propietario (FK compuestas).
    """

    entity_type = "alternate_code"

    class Kind(models.TextChoices):
        MATERIAL = "material", "Material"
        PRODUCT = "product", "Producto"

    company = models.ForeignKey(
        Company, verbose_name="empresa", on_delete=models.PROTECT, related_name="+"
    )
    catalog_type = models.CharField("tipo", max_length=10, choices=Kind.choices)
    material = models.ForeignKey(
        Material,
        verbose_name="material",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="alternate_codes",
    )
    product = models.ForeignKey(
        Product,
        verbose_name="producto",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="alternate_codes",
    )
    system = models.CharField("sistema", max_length=50)
    code = models.CharField("código", max_length=100)
    valid_from = models.DateTimeField("vigente desde", null=True, blank=True)
    valid_until = models.DateTimeField("vigente hasta", null=True, blank=True)

    class Meta:
        verbose_name = "código alterno"
        verbose_name_plural = "códigos alternos"
        ordering = ["system", "code"]
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=Q(catalog_type="material", material__isnull=False, product__isnull=True)
                | Q(catalog_type="product", product__isnull=False, material__isnull=True),
                name="cat_alt_single_owner",
            ),
            _trimmed_check("cat_alt_system_valid", "system", 50),
            _trimmed_check("cat_alt_code_valid", "code", 100),
            models.CheckConstraint(
                condition=Q(valid_until__isnull=True)
                | Q(valid_from__isnull=True)
                | Q(valid_until__gt=models.F("valid_from")),
                name="cat_alt_validity_order",
            ),
        ]
        indexes = [
            models.Index(
                "company", "catalog_type", Lower("system"), Lower("code"), name="cat_alt_lookup_idx"
            ),
            models.Index(Lower("code"), name="cat_alt_code_idx"),
            models.Index(fields=["material", "is_active"], name="cat_alt_material_idx"),
            models.Index(fields=["product", "is_active"], name="cat_alt_product_idx"),
        ]

    @property
    def owner(self) -> Material | Product:
        return self.material if self.material_id else self.product  # type: ignore[return-value]


# --- Importaciones ------------------------------------------------------------------------------


class CatalogImport(UUIDModel, TimestampedModel):
    entity_type = "catalog_import"

    class Kind(models.TextChoices):
        MATERIALS = "materials", "Materiales"
        PRODUCTS = "products", "Productos"

    Status = ImportStatus

    company = models.ForeignKey(
        Company, verbose_name="empresa", on_delete=models.PROTECT, related_name="+"
    )
    catalog_type = models.CharField("catálogo", max_length=10, choices=Kind.choices)
    original_name = models.CharField("nombre original", max_length=255)
    content_type = models.CharField("tipo de contenido", max_length=100, blank=True)
    size = models.PositiveIntegerField("tamaño (bytes)")
    sha256 = models.CharField("SHA-256", max_length=64)
    # Archivo validado, tal cual: la ejecución lo vuelve a leer y verifica su SHA-256.
    content = models.BinaryField("contenido")
    status = models.CharField(
        "estado", max_length=12, choices=Status.choices, default=Status.UPLOADED
    )
    total_rows = models.PositiveIntegerField("filas", default=0)
    valid_rows = models.PositiveIntegerField("filas válidas", default=0)
    invalid_rows = models.PositiveIntegerField("filas inválidas", default=0)
    created_rows = models.PositiveIntegerField("creados", default=0)
    updated_rows = models.PositiveIntegerField("actualizados", default=0)
    validated_at = models.DateTimeField("validada el", null=True, blank=True)
    executed_at = models.DateTimeField("ejecutada el", null=True, blank=True)
    expires_at = models.DateTimeField("vence el", null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="cargada por",
        on_delete=models.PROTECT,
        related_name="+",
    )
    executed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="ejecutada por",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    correlation_id = models.CharField("id de correlación", max_length=64, blank=True)
    failure_code = models.CharField("código de fallo", max_length=50, blank=True)
    failure_message = models.CharField("mensaje de fallo", max_length=500, blank=True)

    class Meta:
        verbose_name = "importación de catálogo"
        verbose_name_plural = "importaciones de catálogo"
        ordering = ["-created_at"]
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=Q(catalog_type__in=["materials", "products"]),
                name="cat_imp_type_valid",
            ),
            models.CheckConstraint(
                condition=Q(status__in=[choice.value for choice in ImportStatus]),
                name="cat_imp_status_valid",
            ),
            models.CheckConstraint(
                condition=Q(sha256__regex=r"^[0-9a-f]{64}$"), name="cat_imp_sha256_valid"
            ),
        ]
        indexes = [
            models.Index(fields=["company", "created_at"], name="cat_imp_company_idx"),
        ]


class ImportRowResult(UUIDModel):
    Status = RowStatus

    class Operation(models.TextChoices):
        CREATE = "create", "Crear"
        UPDATE = "update", "Actualizar"

    catalog_import = models.ForeignKey(
        CatalogImport, verbose_name="importación", on_delete=models.PROTECT, related_name="rows"
    )
    row_number = models.PositiveIntegerField("fila")
    identifier = models.CharField("identificador", max_length=CODE_MAX, blank=True)
    data = models.JSONField("datos normalizados", default=dict)
    status = models.CharField("estado", max_length=10, choices=Status.choices)
    operation = models.CharField("operación", max_length=10, choices=Operation.choices, blank=True)
    # Registro existente que la fila actualizará y su versión al validar (detecta cambios).
    target_id = models.UUIDField("registro existente", null=True, blank=True)
    target_updated_at = models.DateTimeField("versión validada", null=True, blank=True)
    errors = models.JSONField("errores", default=list)

    class Meta:
        verbose_name = "fila de importación"
        verbose_name_plural = "filas de importación"
        ordering = ["row_number"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["catalog_import", "row_number"], name="cat_imp_row_uniq"
            ),
            models.CheckConstraint(
                condition=Q(status__in=[choice.value for choice in RowStatus]),
                name="cat_imp_row_status_valid",
            ),
        ]
        indexes = [
            models.Index(fields=["catalog_import", "status"], name="cat_imp_row_status_idx"),
        ]


# --- Terceros (ADR-0005, implementado en el Sprint 08) --------------------------------------------


class PersonType(models.TextChoices):
    NATURAL = "natural", "Persona natural"
    LEGAL = "legal", "Persona jurídica"


TAX_ID_MAX = 30


class ThirdParty(CatalogModel):
    """Cliente, proveedor o propietario de material (maquila). Catálogo opcional por empresa.

    Inactivo no se ofrece en registros nuevos, pero el histórico lo conserva (``PROTECT``).
    """

    entity_type = "third_party"
    catalog_type = "third_party"

    company = models.ForeignKey(
        Company, verbose_name="empresa", on_delete=models.PROTECT, related_name="+"
    )
    code = models.CharField("código", max_length=CODE_MAX)
    name = models.CharField("nombre", max_length=NAME_MAX)
    person_type = models.CharField("tipo de persona", max_length=10, choices=PersonType.choices)
    tax_id = models.CharField("identificación tributaria", max_length=TAX_ID_MAX, blank=True)
    country = models.CharField("país (ISO 3166-1 alfa-2)", max_length=2, blank=True)

    class Meta:
        verbose_name = "tercero"
        verbose_name_plural = "terceros"
        ordering = ["code"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint("company", Lower("code"), name="cat_tp_code_ci_uniq"),
            models.UniqueConstraint(fields=["id", "company"], name="cat_tp_id_company_uniq"),
            _code_check("cat_tp_code_valid"),
            _trimmed_check("cat_tp_name_valid", "name", NAME_MAX),
            models.CheckConstraint(
                condition=Q(person_type__in=[choice.value for choice in PersonType]),
                name="cat_tp_person_type_valid",
            ),
            models.CheckConstraint(
                condition=Q(country="") | Q(country__regex=r"^[A-Z]{2}$"),
                name="cat_tp_country_valid",
            ),
            models.CheckConstraint(
                condition=Q(tax_id="") | Q(tax_id__regex=r"^[A-Za-z0-9][A-Za-z0-9.-]{0,29}$"),
                name="cat_tp_tax_id_valid",
            ),
        ]
        indexes = [models.Index(fields=["company", "is_active"], name="cat_tp_company_active_idx")]
