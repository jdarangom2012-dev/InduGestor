"""Backend de permisos con alcance: los permisos salen solo de asignaciones vigentes.

``user.has_perm(perm)`` responde si el usuario tiene ``perm`` en **algún** alcance; las vistas
deben preguntar además por el alcance concreto con ``apps.security.authz``. Los permisos de
grupos asignados directamente o individuales no cuentan (no tienen alcance).
"""

from typing import Any

from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.models import Permission

from .authz import Authorization


class ScopedPermissionBackend(ModelBackend):
    def get_user_permissions(self, user_obj: Any, obj: Any = None) -> set[str]:
        return set()

    def get_group_permissions(self, user_obj: Any, obj: Any = None) -> set[str]:
        return set()

    def get_all_permissions(self, user_obj: Any, obj: Any = None) -> set[str]:
        if not user_obj.is_active or user_obj.is_anonymous or obj is not None:
            return set()
        if user_obj.is_superuser:
            # Todos los permisos (los métodos de usuario y grupo de arriba devuelven vacío).
            if not hasattr(user_obj, "_superuser_perm_cache"):
                user_obj._superuser_perm_cache = {
                    f"{app}.{codename}"
                    for app, codename in Permission.objects.values_list(
                        "content_type__app_label", "codename"
                    )
                }
            return set(user_obj._superuser_perm_cache)
        return set(Authorization.for_user(user_obj).all_perms())

    def has_perm(self, user_obj: Any, perm: str, obj: Any = None) -> bool:
        if not user_obj.is_active or obj is not None:
            return False
        if user_obj.is_superuser:
            return True
        return perm in self.get_all_permissions(user_obj)

    def with_perm(self, *args: Any, **kwargs: Any) -> Any:  # pragma: no cover
        raise NotImplementedError("Usa apps.security.authz para consultar por alcance.")
