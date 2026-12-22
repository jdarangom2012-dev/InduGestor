"""Administración (Jazzmin) del catálogo: solo lectura.

Las altas, cambios y cambios de estado se hacen desde la API para aplicar reglas, alcance,
motivo y auditoría. Los modelos no tienen permisos ``view_*`` por modelo, así que aquí solo
entra el superusuario. El contenido de los archivos importados no se muestra.
"""

from django.contrib import admin
from django.http import HttpRequest

from .models import (
    AlternateCode,
    CatalogImport,
    Dimension,
    Material,
    MaterialCategory,
    Product,
    ProductCategory,
    UnitOfMeasure,
)


class ReadOnlyCatalogAdmin(admin.ModelAdmin):  # type: ignore[type-arg]
    list_filter: tuple[str, ...] = ("is_active",)
    search_fields: tuple[str, ...] = ("code", "name")
    list_per_page = 50
    show_full_result_count = False

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: object = None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: object = None) -> bool:
        return False


@admin.register(Dimension)
class DimensionAdmin(ReadOnlyCatalogAdmin):
    list_display = ("code", "name", "minimum_base_value")
    list_filter = ()


@admin.register(UnitOfMeasure)
class UnitAdmin(ReadOnlyCatalogAdmin):
    list_display = (
        "code",
        "name",
        "symbol",
        "dimension",
        "factor",
        "offset",
        "is_base",
        "is_active",
    )
    list_filter = ("dimension", "is_base", "is_active")


@admin.register(MaterialCategory, ProductCategory)
class CategoryAdmin(ReadOnlyCatalogAdmin):
    list_display = ("code", "name", "company", "parent", "is_active", "updated_at")
    list_filter = ("company", "is_active")
    list_select_related = ("company", "parent")


@admin.register(Material)
class MaterialAdmin(ReadOnlyCatalogAdmin):
    list_display = ("code", "name", "company", "material_type", "base_uom", "is_active")
    list_filter = ("company", "material_type", "is_active")
    list_select_related = ("company", "base_uom")


@admin.register(Product)
class ProductAdmin(ReadOnlyCatalogAdmin):
    list_display = ("code", "name", "company", "base_uom", "is_active")
    list_filter = ("company", "is_active")
    list_select_related = ("company", "base_uom")


@admin.register(AlternateCode)
class AlternateCodeAdmin(ReadOnlyCatalogAdmin):
    list_display = (
        "system",
        "code",
        "catalog_type",
        "company",
        "valid_from",
        "valid_until",
        "is_active",
    )
    list_filter = ("catalog_type", "company", "is_active")
    search_fields = ("system", "code")
    list_select_related = ("company",)


@admin.register(CatalogImport)
class CatalogImportAdmin(ReadOnlyCatalogAdmin):
    list_display = (
        "original_name",
        "catalog_type",
        "company",
        "status",
        "total_rows",
        "created_at",
    )
    list_filter = ("catalog_type", "status", "company")
    search_fields = ("original_name", "sha256")
    exclude = ("content",)
    list_select_related = ("company",)
