"""Apoyo común para las pruebas del catálogo (Sprint 03)."""

from typing import Any

from apps.catalog.management.commands.seed_catalog_roles import seed_catalog_roles
from apps.catalog.models import Material, MaterialCategory, Product, ProductCategory, UnitOfMeasure

REASON = "Motivo de prueba suficiente"


def unit(code: str) -> UnitOfMeasure:
    return UnitOfMeasure.objects.get(code=code)


def seed_roles() -> None:
    seed_catalog_roles()


def material(company: Any, code: str = "MAT-1", **extra: Any) -> Material:
    values = {"name": f"Material {code}", "base_uom": unit("kg"), "material_type": "raw_material"}
    values.update(extra)
    return Material.objects.create(company=company, code=code, **values)


def product(company: Any, code: str = "PROD-1", **extra: Any) -> Product:
    values = {"name": f"Producto {code}", "base_uom": unit("ea")}
    values.update(extra)
    return Product.objects.create(company=company, code=code, **values)


def mcat(company: Any, code: str, parent: Any = None, **extra: Any) -> MaterialCategory:
    return MaterialCategory.objects.create(
        company=company, code=code, name=f"Categoría {code}", parent=parent, **extra
    )


def pcat(company: Any, code: str, parent: Any = None, **extra: Any) -> ProductCategory:
    return ProductCategory.objects.create(
        company=company, code=code, name=f"Categoría {code}", parent=parent, **extra
    )
