"""Asigna los permisos de calidad a los roles del sistema (explícito e idempotente).

- Calidad: consulta, diseña planes, inspecciona y decide (bloquear y liberar).
- Jefe de calidad: todo lo de calidad, incluidas la aprobación de planes, la liberación
  condicional con motivo y las reglas de secuencia. También consulta la estructura y el
  catálogo, como el rol Calidad: sin ellos no puede elegir el producto de un plan.
- Administrador corporativo: todo.
- Supervisor y Operario: consultan y registran limpiezas de línea.
- Administrador de planta: consulta y administra la política de calidad de su planta.
- Auditor: consulta.

Solo agrega permisos: nunca quita otros ni asigna roles a usuarios.
"""

from typing import Any

from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q

from apps.security.grants import granted_or_withheld

VIEW = "quality.view"
CLEANING = "quality.record_cleaning"
ALL = [
    VIEW,
    "quality.design_plan",
    "quality.approve_plan",
    "quality.inspect",
    "quality.decide",
    "quality.override_block",
    "quality.manage_policy",
    "quality.manage_sequence_rules",
    CLEANING,
]
# Consulta base que el rol Calidad recibe de otros comandos.
BASE = [
    "organization.view_company",
    "organization.view_site",
    "organization.view_plant",
    "organization.view_area",
    "organization.view_productionline",
    "catalog.view_catalog",
]
QUALITY_ROLES: dict[str, list[str]] = {
    "Administrador corporativo": ALL,
    "Jefe de calidad": [*BASE, *ALL],
    "Calidad": [VIEW, "quality.design_plan", "quality.inspect", "quality.decide"],
    "Supervisor": [VIEW, CLEANING],
    "Operario": [VIEW, CLEANING],
    "Administrador de planta": [VIEW, "quality.manage_policy"],
    "Auditor": [VIEW],
}


def seed_quality_roles() -> dict[str, int]:
    added: dict[str, int] = {}
    with transaction.atomic():
        for name, labels in QUALITY_ROLES.items():
            group = Group.objects.filter(name=name).first()
            if group is None:
                continue
            condition = Q()
            for label in labels:
                app_label, codename = label.split(".")
                condition |= Q(content_type__app_label=app_label, codename=codename)
            current = granted_or_withheld(group)
            missing = [p for p in Permission.objects.filter(condition) if p.pk not in current]
            group.permissions.add(*missing)
            added[name] = len(missing)
    return added


class Command(BaseCommand):
    help = "Asigna los permisos de calidad a los roles del sistema (idempotente)."

    def handle(self, *args: Any, **options: Any) -> None:
        for name, count in seed_quality_roles().items():
            self.stdout.write(f"{name}: {count} permiso(s) agregado(s).")
        self.stdout.write(self.style.SUCCESS("Permisos de calidad listos."))
