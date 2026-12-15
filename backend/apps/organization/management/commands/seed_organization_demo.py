"""Datos de demostración de la estructura organizacional (nunca en producción).

Crea dos empresas ficticias aisladas entre sí, su estructura y tres usuarios con alcances
distintos. Las contraseñas no se guardan en Git: se toman de ``DEMO_USER_PASSWORD`` o se
generan y se muestran una sola vez. Es idempotente: si los datos existen, no los duplica.
"""

import os
import secrets
from datetime import date, time
from decimal import Decimal
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.organization.models import (
    Area,
    Company,
    Plant,
    ProductionLine,
    Shift,
    ShiftBreak,
    Site,
)
from apps.security.models import Role, RoleAssignment

USERS = [
    # usuario, nombre, grupo, empresa, planta (None = toda la empresa)
    ("corporativo.a", "Administración Corporativa A", "Administrador corporativo", "DEMO-A", None),
    ("planta.a", "Administración Planta Norte", "Administrador de planta", "DEMO-A", "PN"),
    ("consulta", "Consulta Multiempresa", "Supervisor", "DEMO-A", None),
    ("consulta", "Consulta Multiempresa", "Supervisor", "DEMO-B", None),
    ("corporativo.b", "Administración Corporativa B", "Administrador corporativo", "DEMO-B", None),
]


class Command(BaseCommand):
    help = (
        "Crea datos y usuarios de demostración de empresas, sedes, plantas, áreas, líneas y turnos."
    )

    def handle(self, *args: Any, **options: Any) -> None:
        if settings.APP_ENV == "production":
            raise CommandError("Los datos de demostración no se crean en producción.")
        with transaction.atomic():
            created = self.seed()
        if created:
            self.stdout.write(self.style.SUCCESS("Estructura de demostración creada."))
        else:
            self.stdout.write("La estructura de demostración ya existía; no se modificó.")
        self.users()

    def seed(self) -> bool:
        if Company.objects.filter(code__iexact="DEMO-A").exists():
            return False
        a = Company.objects.create(
            code="DEMO-A",
            legal_name="Industrias Demo Andina S.A.S.",
            trade_name="Demo Andina",
            tax_id="900000001-1",
            country="CO",
            timezone="America/Bogota",
        )
        b = Company.objects.create(
            code="DEMO-B",
            legal_name="Manufacturas Demo del Pacífico S.A.C.",
            trade_name="Demo Pacífico",
            tax_id="20000000001",
            country="PE",
            timezone="America/Lima",
        )
        site_a = Site.objects.create(
            company=a,
            code="SP",
            name="Sede Principal",
            address="Zona industrial, bodega 1",
            city="Ciudad Demo",
            country="CO",
            timezone="America/Bogota",
        )
        plant_n = Plant.objects.create(
            site=site_a,
            code="PN",
            name="Planta Norte",
            description="Planta de demostración.",
            timezone="America/Bogota",
        )
        Plant.objects.create(site=site_a, code="PS", name="Planta Sur", timezone="America/Bogota")
        production = Area.objects.create(
            plant=plant_n, code="PROD", name="Producción", sort_order=1
        )
        mixing = Area.objects.create(
            plant=plant_n, parent=production, code="MEZ", name="Mezclado", sort_order=1
        )
        packing = Area.objects.create(
            plant=plant_n, parent=production, code="ENV", name="Envasado", sort_order=2
        )
        Area.objects.create(plant=plant_n, code="MANT", name="Mantenimiento", sort_order=2)
        for code, name, area, order in [
            ("L-01", "Línea de mezcla 1", mixing, 1),
            ("L-02", "Línea de mezcla 2", mixing, 2),
            ("L-03", "Línea de envasado", packing, 1),
        ]:
            ProductionLine.objects.create(
                plant=plant_n,
                area=area,
                code=code,
                name=name,
                sort_order=order,
                nominal_capacity=Decimal(1200),
                capacity_unit="unid/h",
            )
        start = date(2027, 1, 1)
        for code, name, begin, end, rest in [
            ("T1", "Turno mañana", time(6), time(14), (time(10), time(10, 30))),
            ("T2", "Turno tarde", time(14), time(22), (time(18), time(18, 30))),
            ("T3", "Turno noche", time(22), time(6), (time(2), time(2, 30))),
        ]:
            shift = Shift.objects.create(
                plant=plant_n,
                code=code,
                name=name,
                start_time=begin,
                end_time=end,
                effective_from=start,
            )
            ShiftBreak.objects.create(
                shift=shift, name="Descanso", start_time=rest[0], end_time=rest[1]
            )

        site_b = Site.objects.create(
            company=b,
            code="SP",
            name="Sede Costa",
            city="Ciudad Costa",
            country="PE",
            timezone="America/Lima",
        )
        plant_b = Plant.objects.create(
            site=site_b, code="P1", name="Planta Costa", timezone="America/Lima"
        )
        area_b = Area.objects.create(plant=plant_b, code="PROD", name="Producción")
        ProductionLine.objects.create(plant=plant_b, area=area_b, code="L-01", name="Línea única")
        return True

    def users(self) -> None:
        shared = os.environ.get("DEMO_USER_PASSWORD")
        for username, full_name, group_name, company_code, plant_code in USERS:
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
            role = Role.objects.get(group__name=group_name)
            company = Company.objects.get(code__iexact=company_code)
            plant = (
                Plant.objects.get(site__company=company, code__iexact=plant_code)
                if plant_code
                else None
            )
            # Sprint 02: el acceso se otorga con una asignación de rol con alcance (sin grupos directos).
            if not RoleAssignment.objects.filter(
                user=user, role=role, company=company, plant=plant, status="active"
            ).exists():
                RoleAssignment.objects.create(
                    user=user,
                    role=role,
                    company=company,
                    plant=plant,
                    scope_type="plant" if plant else "company",
                    valid_from=timezone.now(),
                )
