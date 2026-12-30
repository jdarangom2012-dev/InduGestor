"""Da al Administrador de planta todos los permisos del MES, menos crear empresas y sedes.

Pedido del orquestador del 2026-12-28. El rol entra a todos los módulos; crear empresas y sedes
queda reservado al superusuario. El alcance no cambia: asignado a una planta actúa en esa planta y
consulta lo que es de la empresa; asignado a la empresa completa también lo administra.

Es idempotente e incluye los permisos de módulos nuevos al repetirlo. No devuelve los permisos
que el superusuario le haya quitado al rol, ni asigna roles a usuarios.
"""

from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.security.grants import functional_permissions, grant_defaults
from apps.security.models import Role


class Command(BaseCommand):
    help = "Da al Administrador de planta todos los permisos, menos crear empresas y sedes (idempotente)."

    def handle(self, *args: Any, **options: Any) -> None:
        with transaction.atomic():
            role = Role.objects.select_related("group").filter(code="plant-admin").first()
            if role is None:
                raise CommandError("No existe el rol «Administrador de planta»; ejecuta migrate.")
            added = grant_defaults(role.group, functional_permissions())
        self.stdout.write(f"{role.name}: {added} permiso(s) agregado(s).")
