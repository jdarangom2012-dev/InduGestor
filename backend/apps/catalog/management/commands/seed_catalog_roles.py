"""Asigna los permisos del catálogo a los roles del sistema (explícito e idempotente).

Las migraciones no alteran roles productivos (SPRINT-03 §6): este comando lo ejecuta un
administrador cuando decide habilitar el catálogo. Solo agrega permisos del catálogo; nunca
quita otros ni toca asignaciones de usuarios.
"""

from typing import Any

from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.security.grants import granted_or_withheld

VIEW = ["view_catalog"]
CATALOG_ROLES: dict[str, list[str]] = {
    "Administrador corporativo": [
        "view_catalog",
        "manage_materials",
        "manage_products",
        "manage_categories",
        "manage_units",
        "import_catalog",
        "export_catalog",
        "view_history",
    ],
    "Administrador de planta": ["view_catalog", "view_history"],
    "Auditor": ["view_catalog", "view_history"],
    "Administrador": VIEW,
    "Supervisor": VIEW,
    "Calidad": VIEW,
    "Operario": VIEW,
}


def seed_catalog_roles() -> dict[str, int]:
    """Devuelve cuántos permisos se agregaron por rol (0 si ya los tenía)."""
    added: dict[str, int] = {}
    with transaction.atomic():
        for name, codenames in CATALOG_ROLES.items():
            group = Group.objects.filter(name=name).first()
            if group is None:
                continue
            perms = Permission.objects.filter(
                content_type__app_label="catalog", codename__in=codenames
            )
            current = granted_or_withheld(group)
            missing = [perm for perm in perms if perm.pk not in current]
            group.permissions.add(*missing)
            added[name] = len(missing)
    return added


class Command(BaseCommand):
    help = "Asigna los permisos del catálogo a los roles del sistema (idempotente)."

    def handle(self, *args: Any, **options: Any) -> None:
        for name, count in seed_catalog_roles().items():
            self.stdout.write(f"{name}: {count} permiso(s) agregado(s).")
        self.stdout.write(self.style.SUCCESS("Permisos del catálogo listos."))
