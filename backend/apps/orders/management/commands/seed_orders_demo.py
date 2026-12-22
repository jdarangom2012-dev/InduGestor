"""Órdenes e importación de demostración (nunca en producción).

Requiere ``seed_organization_demo``, ``seed_catalog_demo`` y ``seed_recipes_demo``. Asigna los
permisos de órdenes e importación a los roles (``seed_orders_roles``) y crea en DEMO-A, con datos
ficticios:

- la secuencia de planta ``OPM-`` activa en la planta de la línea L-01 (si la planta no tiene una);
- códigos alternos del sistema ficticio ``ERP-DEMO`` para MASA-001 y sus materiales, y la
  equivalencia de la unidad ``KG``;
- el perfil ``AORD-DEMO`` (cabecera y detalle en TXT con «;», la forma de AORD/AMAT) con la
  versión 1 en borrador: se aprueba desde la interfaz o la API para que quede auditado.

Crea el usuario ``planificador.a`` (rol «Planificador», alcance de esa planta) con la contraseña de
``DEMO_USER_PASSWORD`` o una generada (nunca en Git). No crea órdenes ni destinos de ejecución y
no conecta nada. Es idempotente.
"""

import os
import secrets
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.catalog.models import AlternateCode, Material, Product, UnitOfMeasure
from apps.imports.definition import validate
from apps.imports.models import CodeMapping, ImportProfile, ImportProfileVersion
from apps.orders.models import OrderNumberSequence
from apps.organization.models import Company, ProductionLine
from apps.security.models import Role, RoleAssignment

from .seed_orders_roles import PLANNER, seed_orders_roles

SYSTEM = "ERP-DEMO"
PRODUCT_CODES = [("MASA-001", "40001")]
MATERIAL_CODES = [
    ("HAR-001", "M1001"),
    ("AZU-001", "M1002"),
    ("MAN-001", "M1003"),
    ("SAL-001", "M1004"),
]
TRIM = [{"op": "trim"}]


def demo_definition() -> dict[str, Any]:
    """Cabecera y detalle separados, «;», sin encabezados; el archivo se empareja por su número."""
    return {
        "schema": 1,
        "format": "txt_delimited",
        "layout": "header_detail",
        "read": {"encoding": "utf-8", "delimiter": ";"},
        "pairing": {"header": r"^HDR_(\d+)\.txt$", "detail": r"^DTL_(\d+)\.txt$"},
        "records": {"type_field": {"column": 1}, "header": "HDR", "detail": "DTL"},
        "fields": {
            "header": {
                "external_no": {"source": {"column": 2}, "transforms": TRIM},
                "product": {"source": {"column": 3}, "transforms": TRIM},
                "quantity": {"source": {"column": 4}, "transforms": TRIM},
                "uom": {"source": {"column": 5}, "transforms": TRIM},
            },
            "detail": {
                "external_no": {"source": {"column": 2}, "transforms": TRIM},
                "position": {"source": {"column": 3}, "transforms": TRIM},
                "material": {"source": {"column": 4}, "transforms": TRIM},
                "quantity": {"source": {"column": 5}, "transforms": TRIM},
                "uom": {"source": {"column": 6}, "transforms": TRIM},
            },
        },
    }


class Command(BaseCommand):
    help = "Crea datos de demostración de órdenes e importación (requiere seed_recipes_demo)."

    def handle(self, *args: Any, **options: Any) -> None:
        if settings.APP_ENV == "production":
            raise CommandError("Los datos de demostración no se crean en producción.")
        a = Company.objects.filter(code__iexact="DEMO-A").first()
        if a is None or not Product.objects.filter(company=a, code="MASA-001").exists():
            raise CommandError(
                "Ejecuta primero seed_organization_demo, seed_catalog_demo y seed_recipes_demo."
            )
        line = (
            ProductionLine.objects.filter(plant__site__company=a, code="L-01")
            .select_related("plant")
            .order_by("plant__code")
            .first()
        )
        if line is None:
            raise CommandError("No se encontró la línea L-01 de DEMO-A.")
        with transaction.atomic():
            seed_orders_roles()
            created = self.seed(a, line.plant)
            self.user(a, line.plant)
        self.stdout.write(
            self.style.SUCCESS(f"Órdenes de demostración listas ({created} registros nuevos).")
        )

    def seed(self, a: Company, plant: Any) -> int:
        created = 0
        if (
            not OrderNumberSequence.objects.filter(company=a, status="active")
            .filter(plant__in=[plant, None])
            .exists()
        ):
            seq = OrderNumberSequence.objects.create(
                company=a, plant=plant, scope="plant", prefix="OPM-"
            )
            seq.status = "active"
            seq.activated_at = timezone.now()
            seq.save()
            created += 1
        for code, external in PRODUCT_CODES:
            item = Product.objects.get(company=a, code=code)
            _, new = AlternateCode.objects.get_or_create(
                company=a,
                catalog_type="product",
                product=item,
                system=SYSTEM,
                defaults={"code": external},
            )
            created += new
        for code, external in MATERIAL_CODES:
            mat = Material.objects.get(company=a, code=code)
            _, new = AlternateCode.objects.get_or_create(
                company=a,
                catalog_type="material",
                material=mat,
                system=SYSTEM,
                defaults={"code": external},
            )
            created += new
        _, new = CodeMapping.objects.get_or_create(
            company=a,
            system=SYSTEM,
            kind="unit",
            external_code="KG",
            defaults={"internal_id": UnitOfMeasure.objects.get(code="kg").pk},
        )
        created += new
        profile, new = ImportProfile.objects.get_or_create(
            company=a,
            code="AORD-DEMO",
            defaults={
                "name": "Órdenes ERP de demostración (cabecera y detalle)",
                "source_system": SYSTEM,
                "description": "Datos ficticios con la forma de AORD/AMAT.",
            },
        )
        created += new
        if not profile.versions.exists():
            definition = demo_definition()
            validate(definition)
            ImportProfileVersion.objects.create(
                company=a,
                profile=profile,
                version_no=1,
                definition=definition,
                change_summary="Versión inicial de demostración.",
            )
            created += 1
        return created

    def user(self, company: Company, plant: Any) -> None:
        shared = os.environ.get("DEMO_USER_PASSWORD")
        username = "planificador.a"
        user = User.objects.filter(username=username).first()
        if user is None:
            password = shared or secrets.token_urlsafe(12)
            user = User(
                username=username, email=f"{username}@indugestor.test", full_name="Planificación A"
            )
            user.set_password(password)
            user.save()
            self.stdout.write(f"  usuario: {username}")
            if not shared:
                self.stdout.write(f"  contraseña (solo se muestra ahora): {password}")
        role = Role.objects.get(group__name=PLANNER)
        if not RoleAssignment.objects.filter(
            user=user, role=role, plant=plant, status="active"
        ).exists():
            RoleAssignment.objects.create(
                user=user,
                role=role,
                company=company,
                plant=plant,
                scope_type="plant",
                valid_from=timezone.now(),
            )
