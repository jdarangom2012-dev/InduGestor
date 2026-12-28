"""Asigna los permisos de ejecución a los roles del sistema (explícito e idempotente).

- Operario: opera la terminal de su planta (solo ejecuciones asignadas) y consulta.
- Supervisor: además supervisa, corrige declaraciones, aborta y asigna operadores.
- Administrador de planta: consulta y asigna operadores.
- Calidad y Auditor: solo consultan.
- Administrador corporativo: todo, incluidas causas y política (alcance corporativo).

El Operario y el Supervisor reciben también ``orders.view`` (ya lo tenían desde el Sprint 06).
Solo agrega permisos: nunca quita otros ni asigna roles a usuarios.
"""

from typing import Any

from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q

from apps.security.grants import granted_or_withheld

VIEW = "execution.view_timeline"
ALL = [
    "execution.operate_line",
    "execution.supervise",
    "execution.correct_declaration",
    "execution.abort",
    VIEW,
    "execution.assign_operators",
    "execution.manage_reasons",
    "execution.manage_policy",
]
EXECUTION_ROLES: dict[str, list[str]] = {
    "Administrador corporativo": ALL,
    "Supervisor": [
        "execution.operate_line",
        "execution.supervise",
        "execution.correct_declaration",
        "execution.abort",
        VIEW,
        "execution.assign_operators",
        "orders.view",
    ],
    "Operario": ["execution.operate_line", VIEW, "orders.view"],
    "Administrador de planta": [VIEW, "execution.assign_operators"],
    "Calidad": [VIEW],
    "Auditor": [VIEW],
}


def seed_execution_roles() -> dict[str, int]:
    added: dict[str, int] = {}
    with transaction.atomic():
        for name, labels in EXECUTION_ROLES.items():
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
    help = "Asigna los permisos de ejecución a los roles del sistema (idempotente)."

    def handle(self, *args: Any, **options: Any) -> None:
        for name, count in seed_execution_roles().items():
            self.stdout.write(f"{name}: {count} permiso(s) agregado(s).")
        self.stdout.write(self.style.SUCCESS("Permisos de ejecución listos."))
