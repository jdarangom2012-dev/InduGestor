"""Ejecución de demostración (nunca en producción).

Requiere ``seed_organization_demo`` (y, para ``operario.a``, ``seed_assets_demo``). Asigna los
permisos de ejecución a los roles (``seed_execution_roles``) y crea en DEMO-A, con datos ficticios:

- causas de pausa, rechazo, reproceso, aborto y corrección;
- el usuario ``supervisor.a`` (rol «Supervisor», planta Norte) con la contraseña de
  ``DEMO_USER_PASSWORD`` o una generada (nunca en Git).

No crea ejecuciones, lotes ni destinos de ejecución y no conecta nada. Es idempotente.
"""

import os
import secrets
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.execution.models import ExecutionReason
from apps.organization.models import Company, Plant
from apps.security.models import Role, RoleAssignment

from .seed_execution_roles import seed_execution_roles

REASONS = [
    ("pause", "MANT", "Mantenimiento correctivo", False),
    ("pause", "MAT", "Falta de material", False),
    ("pause", "OTRA", "Otra causa", True),
    ("reject", "CAL", "Fuera de especificación", False),
    ("rework", "REP", "Reproceso por textura", False),
    ("abort", "FALLA", "Falla mayor de equipo", True),
    ("correction", "DIG", "Error de digitación", False),
]


class Command(BaseCommand):
    help = "Crea datos de demostración de ejecución (requiere seed_organization_demo)."

    def handle(self, *args: Any, **options: Any) -> None:
        if settings.APP_ENV == "production":
            raise CommandError("Los datos de demostración no se crean en producción.")
        company = Company.objects.filter(code__iexact="DEMO-A").first()
        if company is None:
            raise CommandError("Ejecuta primero seed_organization_demo.")
        with transaction.atomic():
            seed_execution_roles()
            created = 0
            for category, code, name, comment in REASONS:
                _, new = ExecutionReason.objects.get_or_create(
                    company=company,
                    category=category,
                    code=code,
                    defaults={"name": name, "requires_comment": comment},
                )
                created += int(new)
            self.user(company, Plant.objects.get(company=company, code__iexact="PN"))
        self.stdout.write(
            self.style.SUCCESS(f"Ejecución de demostración lista ({created} causas nuevas).")
        )

    def user(self, company: Company, plant: Plant) -> None:
        shared = os.environ.get("DEMO_USER_PASSWORD")
        username = "supervisor.a"
        user = User.objects.filter(username=username).first()
        if user is None:
            password = shared or secrets.token_urlsafe(12)
            user = User(
                username=username,
                email=f"{username}@indugestor.test",
                full_name="Supervisión Planta Norte",
            )
            user.set_password(password)
            user.save()
            self.stdout.write(f"  usuario: {username}")
            if not shared:
                self.stdout.write(f"  contraseña (solo se muestra ahora): {password}")
        role = Role.objects.get(group__name="Supervisor")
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
