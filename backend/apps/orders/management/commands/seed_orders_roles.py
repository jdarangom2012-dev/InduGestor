"""Asigna los permisos de órdenes e importación a los roles (explícito e idempotente).

Crea o actualiza el rol del sistema «Planificador» (SPRINT-06: «Planificador trabaja en plantas
asignadas»), que se asigna por planta o por empresa: crea, programa, libera, retiene, reprograma,
cancela y divide órdenes, administra destinos y restricciones de planeación, carga y confirma
importaciones y consulta perfiles. No administra secuencias, perfiles ni equivalencias.

El «Administrador corporativo» recibe todo. Operario, Supervisor, Administrador de planta,
Calidad y Auditor solo consultan órdenes («operador no modifica planificación»). Solo agrega
permisos: nunca quita otros ni asigna roles a usuarios.
"""

from typing import Any

from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q

from apps.security.grants import granted_or_withheld
from apps.security.models import Role

PLANNER = "Planificador"
BASE = [
    "organization.view_company",
    "organization.view_site",
    "organization.view_plant",
    "organization.view_area",
    "organization.view_productionline",
    "catalog.view_catalog",
    "recipes.view",
]
ORDERS = [
    "orders.view",
    "orders.create",
    "orders.edit",
    "orders.release",
    "orders.hold",
    "orders.cancel",
    "orders.reschedule",
    "orders.split",
    "orders.manage_planning",
]
IMPORTS = ["imports.view", "imports.upload", "imports.confirm", "imports.view_profiles"]
ADMIN = [
    *ORDERS,
    *IMPORTS,
    "orders.manage_sequences",
    "imports.manage_profiles",
    "imports.approve_profiles",
    "imports.manage_code_mappings",
    "imports.manage_policy",
]
ORDERS_ROLES: dict[str, list[str]] = {
    "Administrador corporativo": ADMIN,
    PLANNER: [*BASE, *ORDERS, *IMPORTS],
    "Administrador de planta": ["orders.view", "imports.view"],
    "Supervisor": ["orders.view"],
    "Operario": ["orders.view"],
    "Calidad": ["orders.view", "imports.view"],
    "Auditor": ["orders.view", "imports.view", "imports.view_profiles"],
}
SYSTEM_ROLES = {
    PLANNER: (
        "planner",
        "Crea, programa, libera y ajusta órdenes e importa órdenes del ERP en sus plantas.",
    ),
}


def seed_orders_roles() -> dict[str, int]:
    added: dict[str, int] = {}
    with transaction.atomic():
        for name, (code, description) in SYSTEM_ROLES.items():
            group, _ = Group.objects.get_or_create(name=name)
            Role.objects.update_or_create(
                group=group,
                defaults={"code": code, "system_role": True, "description": description},
            )
        for name, labels in ORDERS_ROLES.items():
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
    help = "Asigna los permisos de órdenes e importación a los roles del sistema (idempotente)."

    def handle(self, *args: Any, **options: Any) -> None:
        for name, count in seed_orders_roles().items():
            self.stdout.write(f"{name}: {count} permiso(s) agregado(s).")
        self.stdout.write(self.style.SUCCESS("Permisos de órdenes e importación listos."))
