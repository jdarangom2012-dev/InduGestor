"""Entrega de permisos por defecto a los roles y permisos retirados a mano.

Los comandos ``seed_*_roles`` agregan los permisos que cada rol trae por defecto y se repiten en
cada actualización. Cuando una persona quita un permiso a un rol (Jazzmin o la API), el permiso
queda en ``Role.withheld_permissions`` (ver ``signals``) y los comandos no lo devuelven. Al
volver a marcarlo a mano, sale de esa lista.
"""

from collections.abc import Iterable

from django.apps import apps
from django.contrib.auth.models import Group, Permission

from .authz import ASSIGNABLE_APPS, SUPERUSER_ONLY_PERMS
from .models import Role

# La consulta de la estructura usa los permisos ``view_*`` de Django; los demás permisos
# genéricos (add, change, delete) no los usa el MES.
ORGANIZATION_VIEW = frozenset(
    {
        "organization.view_company",
        "organization.view_site",
        "organization.view_plant",
        "organization.view_area",
        "organization.view_productionline",
        "organization.view_shift",
    }
)


def label(permission: Permission) -> str:
    return f"{permission.content_type.app_label}.{permission.codename}"


def functional_permissions() -> list[Permission]:
    """Permisos que el MES comprueba, sin los reservados al superusuario (crear empresas)."""
    labels = set(ORGANIZATION_VIEW)
    for app_label in ASSIGNABLE_APPS:
        if apps.is_installed(f"apps.{app_label}"):
            for model in apps.get_app_config(app_label).get_models():
                labels |= {f"{app_label}.{codename}" for codename, _ in model._meta.permissions}
    labels -= SUPERUSER_ONLY_PERMS
    return [
        permission
        for permission in Permission.objects.filter(
            content_type__app_label__in=ASSIGNABLE_APPS
        ).select_related("content_type")
        if label(permission) in labels
    ]


def granted_or_withheld(group: Group) -> set[int]:
    """Permisos que un comando no debe agregar: el rol ya los tiene o alguien se los quitó."""
    return set(group.permissions.values_list("pk", flat=True)) | set(
        Role.objects.filter(group=group, withheld_permissions__isnull=False).values_list(
            "withheld_permissions", flat=True
        )
    )


def grant_defaults(group: Group, permissions: Iterable[Permission]) -> int:
    skip = granted_or_withheld(group)
    missing = [permission for permission in permissions if permission.pk not in skip]
    group.permissions.add(*missing)
    return len(missing)
