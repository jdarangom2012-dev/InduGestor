"""Asigna los permisos de recursos industriales a los roles (explícito e idempotente).

Crea o actualiza el rol del sistema «Ingeniero de automatización», que se asigna con alcance de
planta. Solo agrega permisos: nunca quita otros ni asigna roles a usuarios. Publicar exige una
asignación vigente de un rol con ``assets.publish_configuration``.
"""

from typing import Any

from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q

from apps.security.grants import granted_or_withheld
from apps.security.models import Role

ENGINEER = "Ingeniero de automatización"
ENGINEER_CODE = "automation-engineer"

VIEW = ["assets.view_resources"]
HISTORY = "assets.view_configuration_history"
ALL = [
    *VIEW,
    "assets.manage_equipment_types",
    "assets.manage_equipment",
    "assets.manage_devices",
    "assets.manage_signals",
    "assets.validate_configuration",
    "assets.publish_configuration",
    HISTORY,
    "assets.view_diagnostics",
]
# Consulta base que ya tienen los demás roles: estructura, unidades y catálogo activo.
BASE = [
    "organization.view_company",
    "organization.view_site",
    "organization.view_plant",
    "organization.view_area",
    "organization.view_productionline",
    "organization.view_shift",
    "catalog.view_catalog",
]
ASSETS_ROLES: dict[str, list[str]] = {
    "Administrador corporativo": ALL,
    ENGINEER: [*BASE, *(p for p in ALL if p != "assets.manage_equipment_types")],
    "Administrador de planta": [
        *VIEW,
        "assets.manage_equipment",
        "assets.validate_configuration",
        HISTORY,
    ],
    "Supervisor": VIEW,
    "Calidad": VIEW,
    "Operario": VIEW,
    "Auditor": [*VIEW, HISTORY],
}


def seed_assets_roles() -> dict[str, int]:
    """Devuelve cuántos permisos se agregaron por rol (0 si ya los tenía)."""
    added: dict[str, int] = {}
    with transaction.atomic():
        engineer, _ = Group.objects.get_or_create(name=ENGINEER)
        Role.objects.update_or_create(
            group=engineer,
            defaults={
                "code": ENGINEER_CODE,
                "system_role": True,
                "description": (
                    "Administra equipos, nodos, dispositivos y señales de su planta, y valida y "
                    "publica su configuración."
                ),
            },
        )
        for name, labels in ASSETS_ROLES.items():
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
    help = "Asigna los permisos de recursos industriales a los roles del sistema (idempotente)."

    def handle(self, *args: Any, **options: Any) -> None:
        for name, count in seed_assets_roles().items():
            self.stdout.write(f"{name}: {count} permiso(s) agregado(s).")
        self.stdout.write(self.style.SUCCESS("Permisos de recursos industriales listos."))
