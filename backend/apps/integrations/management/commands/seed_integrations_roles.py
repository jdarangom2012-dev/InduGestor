"""Rol «Administrador de integraciones» y permisos de consulta (decisión 9, Sprint 15).

- Administrador de integraciones (nuevo, del sistema): configura, prueba, reintenta y ve el
  contenido completo; se asigna con alcance de empresa.
- Administrador corporativo, Supervisor y Auditor: consultan el monitor.

Solo agrega permisos: nunca quita otros ni asigna roles a usuarios.
"""

from typing import Any

from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.security.grants import granted_or_withheld
from apps.security.models import Role

ADMIN = "Administrador de integraciones"
ALL = ["view", "manage", "test", "retry", "view_payload_sensitive"]
ROLES: dict[str, list[str]] = {
    ADMIN: ALL,
    "Administrador corporativo": ["view"],
    "Supervisor": ["view"],
    "Auditor": ["view"],
}


def seed_integrations_roles() -> dict[str, int]:
    added: dict[str, int] = {}
    with transaction.atomic():
        group, _ = Group.objects.get_or_create(name=ADMIN)
        Role.objects.update_or_create(
            group=group,
            defaults={
                "code": "integration_admin",
                "system_role": True,
                "description": (
                    "Configura integraciones con ERP, SCADA y archivos, sus llaves y mapeos; "
                    "reintenta mensajes y ve su contenido completo con motivo. Alcance de empresa."
                ),
            },
        )
        for name, codenames in ROLES.items():
            target = Group.objects.filter(name=name).first()
            if target is None:
                continue
            wanted = Permission.objects.filter(
                content_type__app_label="integrations", codename__in=codenames
            )
            current = granted_or_withheld(target)
            missing = [p for p in wanted if p.pk not in current]
            target.permissions.add(*missing)
            added[name] = len(missing)
    return added


class Command(BaseCommand):
    help = "Crea el rol de integraciones y asigna los permisos de consulta (idempotente)."

    def handle(self, *args: Any, **options: Any) -> None:
        for name, count in seed_integrations_roles().items():
            self.stdout.write(f"{name}: {count} permiso(s) agregado(s).")
