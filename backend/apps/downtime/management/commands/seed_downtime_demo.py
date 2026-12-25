"""Paros y OEE de demostración (nunca en producción).

Requiere ``seed_organization_demo`` y ``seed_execution_demo``. Asigna los permisos de paros y OEE a
los roles (``seed_downtime_roles``) y crea en DEMO-A, con datos ficticios:

- un catálogo de causas de 3 niveles (mecánicas, eléctricas, cambios planificados y falta de
  material) y el enlace de las causas de pausa de la terminal (MANT y MAT);
- un descanso de 30 minutos en cada turno de la planta PN (calendario versión 1);
- ``analista.a``: rol «Analista de producción» en la empresa (consulta y recalcula OEE).

Las contraseñas se toman de ``DEMO_USER_PASSWORD`` o se generan (nunca en Git). No crea paros ni
velocidades ideales y no conecta nada. Es idempotente.
"""

import os
import secrets
from datetime import time
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.downtime.models import (
    DowntimeReason,
    PauseReasonLink,
    ProductionCalendar,
    ShiftBreak,
)
from apps.execution.models import ExecutionReason
from apps.organization.models import Company, Plant, Shift
from apps.security.models import Role, RoleAssignment

from .seed_downtime_roles import seed_downtime_roles

# (código, nombre, planificado, categoría, código del padre)
REASONS = [
    ("MEC", "Mecánicas", False, "breakdown", None),
    ("MEC-MOT", "Motor", False, "breakdown", "MEC"),
    ("MEC-MOT-ROD", "Rodamiento", False, "breakdown", "MEC-MOT"),
    ("MEC-BAN", "Banda transportadora", False, "breakdown", "MEC"),
    ("ELE", "Eléctricas", False, "breakdown", None),
    ("ELE-SEN", "Sensor", False, "breakdown", "ELE"),
    ("SET", "Cambios planificados", True, "setup", None),
    ("SET-REF", "Cambio de referencia", True, "setup", "SET"),
    ("SET-LIM", "Limpieza programada", True, "setup", "SET"),
    ("MAT", "Falta de material", False, "material", None),
    ("MAT-MP", "Materia prima", False, "material", "MAT"),
]
LINKS = {"MANT": "MEC-MOT-ROD", "MAT": "MAT-MP"}
BREAK_START = {time(6): time(10), time(14): time(18), time(22): time(2)}


class Command(BaseCommand):
    help = "Crea datos de demostración de paros y OEE (requiere seed_organization_demo)."

    def handle(self, *args: Any, **options: Any) -> None:
        if settings.APP_ENV == "production":
            raise CommandError("Los datos de demostración no se crean en producción.")
        company = Company.objects.filter(code__iexact="DEMO-A").first()
        if company is None:
            raise CommandError("Ejecuta primero seed_organization_demo.")
        plant = Plant.objects.get(company=company, code__iexact="PN")
        corp = User.objects.filter(is_superuser=True).order_by("date_joined").first()
        with transaction.atomic():
            seed_downtime_roles()
            created: dict[str, DowntimeReason] = {}
            for code, name, planned, category, parent in REASONS:
                reason = DowntimeReason.objects.filter(company=company, code__iexact=code).first()
                if reason is None:
                    reason = DowntimeReason.objects.create(
                        company=company,
                        parent=created.get(parent or ""),
                        code=code,
                        name=name,
                        planned=planned,
                        category=category,
                        created_by=corp,
                    )
                created[code] = reason
            for pause_code, reason_code in LINKS.items():
                pause = ExecutionReason.objects.filter(
                    company=company, category="pause", code__iexact=pause_code
                ).first()
                if pause and not PauseReasonLink.objects.filter(execution_reason=pause).exists():
                    PauseReasonLink.objects.create(
                        company=company,
                        execution_reason=pause,
                        reason=created[reason_code],
                        updated_by=corp,
                    )
            calendar, _ = ProductionCalendar.objects.get_or_create(
                plant=plant, defaults={"company": company, "updated_by": corp}
            )
            for shift in Shift.objects.filter(plant=plant, is_active=True):
                start = BREAK_START.get(shift.start_time)
                if (
                    start is None
                    or ShiftBreak.objects.filter(calendar=calendar, shift=shift).exists()
                ):
                    continue
                ShiftBreak.objects.create(
                    company=company,
                    calendar=calendar,
                    shift=shift,
                    name="Almuerzo",
                    start_time=start,
                    minutes=30,
                    added_in=calendar.version,
                    created_by=corp,
                )
            self._analyst(company)
        self.stdout.write(self.style.SUCCESS("Paros y OEE de demostración listos."))

    def _analyst(self, company: Company) -> None:
        username = "analista.a"
        user = User.objects.filter(username=username).first()
        shared = os.environ.get("DEMO_USER_PASSWORD")
        if user is None:
            password = shared or secrets.token_urlsafe(12)
            user = User(
                username=username,
                email=f"{username}@indugestor.test",
                full_name="Análisis de producción DEMO-A",
            )
            user.set_password(password)
            user.save()
            self.stdout.write(f"  usuario: {username}")
            if not shared:
                self.stdout.write(f"  contraseña (solo se muestra ahora): {password}")
        role = Role.objects.get(group__name="Analista de producción")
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
