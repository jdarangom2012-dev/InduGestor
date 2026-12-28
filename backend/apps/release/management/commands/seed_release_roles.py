"""Permisos de liberación, diagnóstico y piloto por rol (Sprint 17, decisión 6).

- Administrador corporativo: todo; es quien firma el go/no-go y gestiona problemas conocidos.
- Administrador de planta: versión, diagnóstico de su planta y registro del piloto.
- Supervisor, Calidad, Jefe de calidad, Analista de producción y Planificador: registran
  resultados e incidencias del piloto en su alcance (el sistema no tiene un rol «Jefe de
  producción»; esos son los roles de producción existentes).
- Auditor: consulta la versión, los respaldos y el piloto, sin registrar.

Solo agrega permisos: nunca quita otros, no devuelve los que alguien retiró a mano y no asigna
roles a usuarios.
"""

from typing import Any

from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.security.grants import granted_or_withheld

RECORD = [("pilot", "record")]
ROLES: dict[str, list[tuple[str, str]]] = {
    "Administrador corporativo": [
        ("release", "view"),
        ("release", "manage"),
        ("release", "view_diagnostics"),
        ("pilot", "record"),
        ("pilot", "approve"),
    ],
    "Administrador de planta": [
        ("release", "view"),
        ("release", "view_diagnostics"),
        ("pilot", "record"),
    ],
    "Supervisor": RECORD,
    "Calidad": RECORD,
    "Jefe de calidad": RECORD,
    "Analista de producción": RECORD,
    "Planificador": RECORD,
    "Auditor": [("release", "view")],
}


def seed_release_roles() -> dict[str, int]:
    added: dict[str, int] = {}
    with transaction.atomic():
        for name, pairs in ROLES.items():
            group = Group.objects.filter(name=name).first()
            if group is None:
                continue
            current = granted_or_withheld(group)
            missing = [
                perm
                for app_label, codename in pairs
                if (
                    perm := Permission.objects.filter(
                        content_type__app_label=app_label, codename=codename
                    ).first()
                )
                is not None
                and perm.pk not in current
            ]
            group.permissions.add(*missing)
            added[name] = len(missing)
    return added


class Command(BaseCommand):
    help = "Asigna los permisos de liberación, diagnóstico y piloto a los roles del sistema."

    def handle(self, *args: Any, **options: Any) -> None:
        for name, count in seed_release_roles().items():
            self.stdout.write(f"{name}: {count} permiso(s) agregado(s).")
