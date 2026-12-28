"""Rol «Gerente» y permisos de tableros, reportes y operación (decisión 6, Sprint 16).

- Gerente (nuevo, del sistema): ve tableros y genera y descarga reportes; se asigna con alcance
  de empresa o de planta.
- Administrador corporativo: todo lo anterior, la salud del sistema y el mantenimiento seguro.
- Administrador de planta: tableros, reportes y salud de su planta (sin mantenimiento).
- Supervisor, Calidad, Jefe de calidad, Analista de producción y Auditor: tableros y reportes de
  su alcance.

Solo agrega permisos: nunca quita otros ni asigna roles a usuarios.
"""

from typing import Any

from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.security.grants import granted_or_withheld
from apps.security.models import Role

MANAGER = "Gerente"
VIEWER = [("dashboards", "view"), ("reports", "run"), ("reports", "export")]
ROLES: dict[str, list[tuple[str, str]]] = {
    MANAGER: VIEWER,
    "Administrador corporativo": [
        *VIEWER,
        ("operations", "view"),
        ("operations", "manage"),
    ],
    "Administrador de planta": [*VIEWER, ("operations", "view")],
    "Supervisor": VIEWER,
    "Calidad": VIEWER,
    "Jefe de calidad": VIEWER,
    "Analista de producción": VIEWER,
    "Auditor": VIEWER,
}


def seed_reporting_roles() -> dict[str, int]:
    added: dict[str, int] = {}
    with transaction.atomic():
        group, _ = Group.objects.get_or_create(name=MANAGER)
        Role.objects.update_or_create(
            group=group,
            defaults={
                "code": "manager",
                "system_role": True,
                "description": (
                    "Consulta los tableros y genera y descarga los reportes predefinidos de su "
                    "alcance (empresa o planta). No modifica datos productivos."
                ),
            },
        )
        for name, pairs in ROLES.items():
            target = Group.objects.filter(name=name).first()
            if target is None:
                continue
            current = granted_or_withheld(target)
            missing = []
            for app_label, codename in pairs:
                perm = Permission.objects.filter(
                    content_type__app_label=app_label, codename=codename
                ).first()
                if perm is not None and perm.pk not in current:
                    missing.append(perm)
            target.permissions.add(*missing)
            added[name] = len(missing)
    return added


class Command(BaseCommand):
    help = "Crea el rol Gerente y asigna los permisos de tableros, reportes y operación."

    def handle(self, *args: Any, **options: Any) -> None:
        for name, count in seed_reporting_roles().items():
            self.stdout.write(f"{name}: {count} permiso(s) agregado(s).")
