"""Recetas de demostración (nunca en producción).

Requiere ``seed_organization_demo`` y ``seed_catalog_demo``. Asigna los permisos de recetas a
los roles (``seed_recipes_roles``) y crea en DEMO-A, con datos ficticios:

- dos materiales y un producto a granel en kilogramos;
- los tipos «MEZCLA» (la suma debe igualar la base, sin materiales repetidos) y «PREMEZCLA»
  (admite el mismo material en fases distintas);
- la receta REC-MASA con la versión 1 en borrador y completa (1 000 kg, línea de balance).

Crea dos usuarios con alcance corporativo en DEMO-A y contraseña tomada de ``DEMO_USER_PASSWORD``
o generada (nunca en Git): ``formulador.a`` (rol «Formulador») y ``aprobador.a`` (rol «Aprobador
de recetas»), para demostrar el control dual.

No aprueba nada: el envío, la aprobación y el resto del flujo se hacen desde la interfaz o la API,
para que queden auditados. Es idempotente.
"""

import os
import secrets
from datetime import date
from decimal import Decimal
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.catalog.models import Material, Product, UnitOfMeasure
from apps.organization.models import Company
from apps.recipes.models import Recipe, RecipeComponent, RecipeType, RecipeVersion
from apps.security.models import Role, RoleAssignment

from .seed_recipes_roles import APPROVER, FORMULATOR, seed_recipes_roles

USERS = [
    ("formulador.a", "Formulación A", FORMULATOR),
    ("aprobador.a", "Aprobación de Recetas A", APPROVER),
]

MATERIALS = [
    ("MAN-001", "Mantequilla", "raw_material"),
    ("SAL-001", "Sal fina", "raw_material"),
]
TYPES = [
    # código, nombre, materiales repetidos
    ("MEZCLA", "Mezcla", False),
    ("PREMEZCLA", "Premezcla por fases", True),
]
LINES = [
    # línea, material, cantidad (kg), tolerancia ± %, balance
    (1, "HAR-001", "600", "1", False),
    (2, "AZU-001", "250", "1", False),
    (3, "MAN-001", "145", "2", False),
    (4, "SAL-001", "5", "5", True),
]


class Command(BaseCommand):
    help = "Crea recetas de demostración (requiere seed_organization_demo y seed_catalog_demo)."

    def handle(self, *args: Any, **options: Any) -> None:
        if settings.APP_ENV == "production":
            raise CommandError("Los datos de demostración no se crean en producción.")
        a = Company.objects.filter(code__iexact="DEMO-A").first()
        if a is None or not Material.objects.filter(company=a, code="HAR-001").exists():
            raise CommandError("Ejecuta primero seed_organization_demo y seed_catalog_demo.")
        with transaction.atomic():
            seed_recipes_roles()
            created = self.seed(a)
            self.users(a)
        self.stdout.write(
            self.style.SUCCESS(f"Recetas de demostración listas ({created} registros nuevos).")
        )

    def seed(self, a: Company) -> int:
        created = 0
        kg = UnitOfMeasure.objects.get(code="kg")
        for code, name, kind in MATERIALS:
            _, new = Material.objects.get_or_create(
                company=a,
                code=code,
                defaults={"name": name, "base_uom": kg, "material_type": kind},
            )
            created += new
        product, new = Product.objects.get_or_create(
            company=a,
            code="MASA-001",
            defaults={"name": "Masa para galletas (granel)", "base_uom": kg},
        )
        created += new
        types = {}
        for code, name, repeated in TYPES:
            types[code], new = RecipeType.objects.get_or_create(
                company=a,
                code=code,
                defaults={"name": name, "allow_repeated_materials": repeated},
            )
            created += new
        recipe, new = Recipe.objects.get_or_create(
            company=a,
            code="REC-MASA",
            defaults={
                "name": "Masa base de galletas",
                "product": product,
                "recipe_type": types["MEZCLA"],
            },
        )
        created += new
        if recipe.versions.exists():
            return created
        version = RecipeVersion.objects.create(
            company=a,
            recipe=recipe,
            version_no=1,
            base_quantity=Decimal(1000),
            base_uom=kg,
            effective_from=date(2027, 1, 1),
            change_summary="Versión inicial de demostración.",
        )
        materials = {m.code: m for m in Material.objects.filter(company=a)}
        RecipeComponent.objects.bulk_create(
            RecipeComponent(
                company=a,
                version=version,
                line_no=line_no,
                sequence=line_no,
                material=materials[code],
                quantity=Decimal(quantity),
                uom=kg,
                lower_tolerance=Decimal(tolerance),
                upper_tolerance=Decimal(tolerance),
                is_balance=balance,
            )
            for line_no, code, quantity, tolerance, balance in LINES
        )
        return created + 1 + len(LINES)

    def users(self, company: Company) -> None:
        shared = os.environ.get("DEMO_USER_PASSWORD")
        for username, full_name, role_name in USERS:
            user = User.objects.filter(username=username).first()
            if user is None:
                password = shared or secrets.token_urlsafe(12)
                user = User(
                    username=username, email=f"{username}@indugestor.test", full_name=full_name
                )
                user.set_password(password)
                user.save()
                self.stdout.write(f"  usuario: {username}")
                if not shared:
                    self.stdout.write(f"  contraseña (solo se muestra ahora): {password}")
            role = Role.objects.get(group__name=role_name)
            if not RoleAssignment.objects.filter(
                user=user, role=role, company=company, plant=None, status="active"
            ).exists():
                RoleAssignment.objects.create(
                    user=user,
                    role=role,
                    company=company,
                    plant=None,
                    scope_type="company",
                    valid_from=timezone.now(),
                )
