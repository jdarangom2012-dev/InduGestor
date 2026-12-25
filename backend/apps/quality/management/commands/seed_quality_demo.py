"""Calidad de demostración (nunca en producción).

Requiere ``seed_organization_demo`` y ``seed_execution_demo``. Asigna los permisos de calidad a
los roles (``seed_quality_roles``) y crea en DEMO-A, con datos ficticios:

- ``calidad.a``: rol «Calidad» en la empresa (diseña planes, registra, bloquea y libera; los planes
  son de la empresa y se diseñan con alcance corporativo, como las recetas);
- ``jefe.calidad.a``: rol «Jefe de calidad» en la empresa (aprueba planes y libera con condición).

Las contraseñas se toman de ``DEMO_USER_PASSWORD`` o se generan (nunca en Git). No crea planes,
inspecciones ni decisiones y no conecta nada. Es idempotente.
"""

import os
import secrets
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.organization.models import Company, Plant
from apps.security.models import Role, RoleAssignment

from .seed_quality_roles import seed_quality_roles

USERS = [
    ("calidad.a", "Calidad DEMO-A", "Calidad", "company"),
    ("jefe.calidad.a", "Jefatura de Calidad DEMO-A", "Jefe de calidad", "company"),
]


class Command(BaseCommand):
    help = "Crea datos de demostración de calidad (requiere seed_organization_demo)."

    def handle(self, *args: Any, **options: Any) -> None:
        if settings.APP_ENV == "production":
            raise CommandError("Los datos de demostración no se crean en producción.")
        company = Company.objects.filter(code__iexact="DEMO-A").first()
        if company is None:
            raise CommandError("Ejecuta primero seed_organization_demo.")
        plant = Plant.objects.get(company=company, code__iexact="PN")
        shared = os.environ.get("DEMO_USER_PASSWORD")
        with transaction.atomic():
            seed_quality_roles()
            for username, full_name, role_name, scope in USERS:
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
                target = plant if scope == "plant" else None
                if not RoleAssignment.objects.filter(
                    user=user, role=role, company=company, plant=target, status="active"
                ).exists():
                    RoleAssignment.objects.create(
                        user=user,
                        role=role,
                        company=company,
                        plant=target,
                        scope_type=scope,
                        valid_from=timezone.now(),
                    )
        self.stdout.write(self.style.SUCCESS("Calidad de demostración lista."))
