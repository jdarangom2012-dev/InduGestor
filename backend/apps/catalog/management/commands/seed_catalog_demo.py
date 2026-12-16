"""Catálogo de demostración (nunca en producción).

Requiere la estructura de ``seed_organization_demo`` (empresas DEMO-A y DEMO-B y sus usuarios).
Asigna los permisos del catálogo a los roles (``seed_catalog_roles``), crea árboles de
categorías, materiales, productos y un código alterno en DEMO-A, y un material en DEMO-B para
demostrar el aislamiento. No crea usuarios ni contraseñas. Es idempotente.

Con ``--csv-dir`` escribe dos CSV sintéticos para la demostración de importación: 100
materiales con exactamente cinco errores y el mismo archivo corregido.
"""

from decimal import Decimal
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import transaction

from apps.catalog.models import (
    AlternateCode,
    Material,
    MaterialCategory,
    Product,
    ProductCategory,
    UnitOfMeasure,
)
from apps.organization.models import Company

from .seed_catalog_roles import seed_catalog_roles

MATERIAL_CATEGORIES = [
    # código, nombre, padre
    ("MP", "Materias primas", None),
    ("MP-HAR", "Harinas", "MP"),
    ("MP-END", "Endulzantes", "MP"),
    ("EMP", "Empaques", None),
]
PRODUCT_CATEGORIES = [("GAL", "Galletas", None), ("GAL-DUL", "Galletas dulces", "GAL")]
MATERIALS = [
    # código, nombre, unidad, tipo, categoría, lote, vencimiento (días)
    ("HAR-001", "Harina de trigo", "kg", "raw_material", "MP-HAR", True, 180),
    ("AZU-001", "Azúcar refinada", "kg", "raw_material", "MP-END", True, None),
    ("EMP-CAJA", "Caja de cartón x12", "ea", "packaging", "EMP", False, None),
]
CSV_HEADER = (
    "code,name,base_uom,material_type,lot_control,expiry_control,shelf_life_days,category_code"
)
# Cinco errores distintos y fáciles de corregir (fila de datos → texto con error).
CSV_ERRORS = {
    7: "IMP-0007,Material importado 7,zz,raw_material,true,false,,MP",  # unidad inexistente
    19: "IMP-0019,Material importado 19,kg,polvo,true,false,,MP",  # tipo no válido
    42: "IMP-0042,Material importado 42,kg,raw_material,true,true,,MP",  # falta vida útil
    63: "IMP 0063,Material importado 63,kg,raw_material,true,false,,MP",  # código con espacio
    88: "IMP-0088,Material importado 88,kg,raw_material,quizas,false,,MP",  # booleano no válido
}


def csv_rows(with_errors: bool) -> str:
    lines = [CSV_HEADER]
    for index in range(1, 101):
        if with_errors and index in CSV_ERRORS:
            lines.append(CSV_ERRORS[index])
            continue
        expiry = index % 10 == 0
        lines.append(
            f"IMP-{index:04d},Material importado {index},{'g' if index % 2 else 'kg'},"
            f"raw_material,true,{'true' if expiry else 'false'},{'90' if expiry else ''},MP"
        )
    return "\n".join(lines) + "\n"


class Command(BaseCommand):
    help = "Crea el catálogo de demostración (requiere seed_organization_demo)."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--csv-dir",
            help="Carpeta donde escribir los CSV de demostración de importación.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        if settings.APP_ENV == "production":
            raise CommandError("Los datos de demostración no se crean en producción.")
        a = Company.objects.filter(code__iexact="DEMO-A").first()
        b = Company.objects.filter(code__iexact="DEMO-B").first()
        if a is None or b is None:
            raise CommandError("Ejecuta primero seed_organization_demo.")
        with transaction.atomic():
            seed_catalog_roles()
            created = self.seed(a, b)
        self.stdout.write(
            self.style.SUCCESS(f"Catálogo de demostración listo ({created} registros nuevos).")
        )
        if options.get("csv_dir"):
            folder = Path(options["csv_dir"])
            folder.mkdir(parents=True, exist_ok=True)
            for name, errors in (
                ("materiales-100-con-errores.csv", True),
                ("materiales-100-corregido.csv", False),
            ):
                (folder / name).write_text(csv_rows(errors), encoding="utf-8", newline="")
                self.stdout.write(f"  CSV: {folder / name}")

    def seed(self, a: Company, b: Company) -> int:
        created = 0
        units = {unit.code: unit for unit in UnitOfMeasure.objects.all()}
        categories: dict[str, Any] = {}
        for model, rows in (
            (MaterialCategory, MATERIAL_CATEGORIES),
            (ProductCategory, PRODUCT_CATEGORIES),
        ):
            for code, name, parent in rows:
                category, new = model.objects.get_or_create(
                    company=a,
                    code=code,
                    defaults={"name": name, "parent": categories.get(f"{model.__name__}:{parent}")},
                )
                categories[f"{model.__name__}:{code}"] = category
                created += new
        for code, name, unit, kind, category, lot, shelf in MATERIALS:
            _, new = Material.objects.get_or_create(
                company=a,
                code=code,
                defaults={
                    "name": name,
                    "base_uom": units[unit],
                    "material_type": kind,
                    "category": categories[f"MaterialCategory:{category}"],
                    "lot_control": lot,
                    "expiry_control": shelf is not None,
                    "shelf_life_days": shelf,
                },
            )
            created += new
        product, new = Product.objects.get_or_create(
            company=a,
            code="GAL-500",
            defaults={
                "name": "Galletas de mantequilla 500 g",
                "base_uom": units["ea"],
                "category": categories["ProductCategory:GAL-DUL"],
                "lot_control": True,
                "expiry_control": True,
                "shelf_life_days": 270,
                "presentation_description": "Caja",
                "presentation_quantity": Decimal(12),
                "presentation_uom": units["ea"],
            },
        )
        created += new
        _, new = AlternateCode.objects.get_or_create(
            company=a,
            catalog_type="product",
            product=product,
            system="EAN",
            code="7700000000017",
        )
        created += new
        _, new = Material.objects.get_or_create(
            company=b,
            code="SECRETO-B",
            defaults={
                "name": "Material exclusivo de DEMO-B",
                "base_uom": units["kg"],
                "material_type": "other",
            },
        )
        created += new
        return created
