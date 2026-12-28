"""Asigna los permisos de sincronización edge a los roles del sistema (decisión 10, Sprint 14).

- Administrador corporativo: todo.
- Administrador de planta: consulta, gestiona los tokens de sus nodos y resuelve conflictos.
- Supervisor y Auditor: consultan.

Solo agrega permisos: nunca quita otros ni asigna roles a usuarios.
"""

from typing import Any

from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.security.grants import granted_or_withheld

VIEW = "view_sync"
ALL = [VIEW, "manage_tokens", "resolve_conflicts"]
EDGE_ROLES: dict[str, list[str]] = {
    "Administrador corporativo": ALL,
    "Administrador de planta": ALL,
    "Supervisor": [VIEW],
    "Auditor": [VIEW],
}


def seed_edge_roles() -> dict[str, int]:
    added: dict[str, int] = {}
    with transaction.atomic():
        for name, codenames in EDGE_ROLES.items():
            group = Group.objects.filter(name=name).first()
            if group is None:
                continue
            wanted = Permission.objects.filter(
                content_type__app_label="edge", codename__in=codenames
            )
            current = granted_or_withheld(group)
            missing = [p for p in wanted if p.pk not in current]
            group.permissions.add(*missing)
            added[name] = len(missing)
    return added


class Command(BaseCommand):
    help = "Asigna los permisos de sincronización edge a los roles del sistema."

    def handle(self, *args: Any, **options: Any) -> None:
        for name, count in seed_edge_roles().items():
            self.stdout.write(f"{name}: {count} permisos agregados")
