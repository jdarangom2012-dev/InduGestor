"""Asigna los permisos de recetas a los roles (explícito e idempotente).

Crea o actualiza dos roles del sistema, que se asignan con alcance corporativo:

- «Formulador»: crea recetas y versiones, edita borradores, las envía y compara. No aprueba
  (SPRINT-05: «Formulador no aprueba salvo política explícita»).
- «Aprobador de recetas»: aprueba, devuelve a borrador, rechaza y obsoleta versiones, y compara.

Solo el «Administrador corporativo» administra los tipos y la política de la empresa.

El resto de los roles existentes solo consulta. El Operario no recibe nada todavía: consultará
la versión asociada a su orden cuando existan las órdenes (Sprint 06). Solo agrega permisos:
nunca quita otros ni asigna roles a usuarios.
"""

from typing import Any

from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q

from apps.security.grants import granted_or_withheld
from apps.security.models import Role

FORMULATOR = "Formulador"
APPROVER = "Aprobador de recetas"

VIEW = ["recipes.view", "recipes.compare"]
# Consulta base que ya tienen los demás roles: estructura, unidades y catálogo activo.
BASE = [
    "organization.view_company",
    "organization.view_site",
    "organization.view_plant",
    "catalog.view_catalog",
]
ALL = [
    *VIEW,
    "recipes.create",
    "recipes.edit_draft",
    "recipes.submit",
    "recipes.approve",
    "recipes.obsolete",
    "recipes.manage_types",
    "recipes.manage_policy",
]
RECIPES_ROLES: dict[str, list[str]] = {
    "Administrador corporativo": ALL,
    FORMULATOR: [*BASE, *VIEW, "recipes.create", "recipes.edit_draft", "recipes.submit"],
    APPROVER: [*BASE, *VIEW, "recipes.approve", "recipes.obsolete"],
    "Administrador de planta": ["recipes.view"],
    "Supervisor": ["recipes.view"],
    "Calidad": VIEW,
    "Auditor": VIEW,
}
SYSTEM_ROLES = {
    FORMULATOR: (
        "formulator",
        "Crea recetas y versiones, edita borradores y los envía a revisión. No aprueba.",
    ),
    APPROVER: (
        "recipe-approver",
        "Revisa, aprueba, devuelve a borrador, rechaza y obsoleta versiones de recetas.",
    ),
}


def seed_recipes_roles() -> dict[str, int]:
    """Devuelve cuántos permisos se agregaron por rol (0 si ya los tenía)."""
    added: dict[str, int] = {}
    with transaction.atomic():
        for name, (code, description) in SYSTEM_ROLES.items():
            group, _ = Group.objects.get_or_create(name=name)
            Role.objects.update_or_create(
                group=group,
                defaults={"code": code, "system_role": True, "description": description},
            )
        for name, labels in RECIPES_ROLES.items():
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
    help = "Asigna los permisos de recetas a los roles del sistema (idempotente)."

    def handle(self, *args: Any, **options: Any) -> None:
        for name, count in seed_recipes_roles().items():
            self.stdout.write(f"{name}: {count} permiso(s) agregado(s).")
        self.stdout.write(self.style.SUCCESS("Permisos de recetas listos."))
