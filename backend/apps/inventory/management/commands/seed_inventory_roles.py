"""Asigna los permisos de inventario a los roles del sistema (explícito e idempotente).

- Operario: consulta inventario y registra consumos de su planta.
- Supervisor: además mueve, ajusta, revierte y autoriza excepciones; consulta trazabilidad.
- Bodega (Administrador de planta): mueve, ajusta y administra ubicaciones y rutas.
- Calidad: consulta y exporta trazabilidad; bloquea lotes (``adjust``).
- Auditor: consulta inventario y trazabilidad.
- Administrador corporativo: todo, incluidos tipos de estación y política.

Solo agrega permisos: nunca quita otros ni asigna roles a usuarios.
"""

from typing import Any

from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q

from apps.security.grants import granted_or_withheld

VIEW = "inventory.view"
TRACE = "inventory.view_traceability"
ALL = [
    VIEW,
    "inventory.move",
    "inventory.adjust",
    "inventory.manage_locations",
    "inventory.manage_station_types",
    "inventory.manage_policy",
    "inventory.record_consumption",
    "inventory.approve_exception",
    TRACE,
    "inventory.export_traceability",
    "catalog.manage_third_parties",
]
INVENTORY_ROLES: dict[str, list[str]] = {
    "Administrador corporativo": ALL,
    "Supervisor": [
        VIEW,
        "inventory.move",
        "inventory.adjust",
        "inventory.record_consumption",
        "inventory.approve_exception",
        TRACE,
    ],
    "Operario": [VIEW, "inventory.record_consumption"],
    "Administrador de planta": [
        VIEW,
        "inventory.move",
        "inventory.adjust",
        "inventory.manage_locations",
        "inventory.manage_policy",
        TRACE,
    ],
    "Calidad": [VIEW, "inventory.adjust", TRACE, "inventory.export_traceability"],
    "Auditor": [VIEW, TRACE],
}


def seed_inventory_roles() -> dict[str, int]:
    added: dict[str, int] = {}
    with transaction.atomic():
        for name, labels in INVENTORY_ROLES.items():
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
    help = "Asigna los permisos de inventario a los roles del sistema (idempotente)."

    def handle(self, *args: Any, **options: Any) -> None:
        for name, count in seed_inventory_roles().items():
            self.stdout.write(f"{name}: {count} permiso(s) agregado(s).")
        self.stdout.write(self.style.SUCCESS("Permisos de inventario listos."))
