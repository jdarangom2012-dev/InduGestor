"""Asigna los permisos de paros, calendario y OEE a los roles del sistema (decisión 8, Sprint 10).

- Operario: consulta paros y los registra y clasifica.
- Supervisor: además corrige causa y duración con motivo; consulta OEE.
- Administrador de planta: consulta paros, administra el calendario y las velocidades ideales;
  consulta OEE.
- Analista de producción: consulta paros y OEE y recalcula snapshots.
- Administrador corporativo: todo, incluido el catálogo de causas de la empresa.
- Auditor: consulta paros y OEE.

Solo agrega permisos: nunca quita otros ni asigna roles a usuarios.
"""

from typing import Any

from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q

from apps.security.grants import granted_or_withheld

VIEW = "downtime.view"
OEE_VIEW = "oee.view"
ALL = [
    VIEW,
    "downtime.classify",
    "downtime.correct",
    "downtime.manage_reasons",
    "downtime.manage_calendar",
    OEE_VIEW,
    "oee.recalculate",
    "oee.manage_rates",
]
DOWNTIME_ROLES: dict[str, list[str]] = {
    "Administrador corporativo": ALL,
    "Operario": [VIEW, "downtime.classify"],
    "Supervisor": [VIEW, "downtime.classify", "downtime.correct", OEE_VIEW],
    "Administrador de planta": [VIEW, "downtime.manage_calendar", "oee.manage_rates", OEE_VIEW],
    "Analista de producción": [VIEW, OEE_VIEW, "oee.recalculate"],
    "Auditor": [VIEW, OEE_VIEW],
}


def seed_downtime_roles() -> dict[str, int]:
    added: dict[str, int] = {}
    with transaction.atomic():
        for name, labels in DOWNTIME_ROLES.items():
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
    help = "Asigna los permisos de paros y OEE a los roles del sistema (idempotente)."

    def handle(self, *args: Any, **options: Any) -> None:
        for name, count in seed_downtime_roles().items():
            self.stdout.write(f"{name}: {count} permiso(s) agregado(s).")
        self.stdout.write(self.style.SUCCESS("Permisos de paros y OEE listos."))
