from typing import Any

from django.contrib.auth import get_user_model
from django.http import HttpRequest

from apps.security.backends import ScopedPermissionBackend


class UsernameOrEmailBackend(ScopedPermissionBackend):
    """Inicia sesión con el usuario o el correo (sin distinguir mayúsculas).

    Los permisos los resuelve ``ScopedPermissionBackend`` (asignaciones con alcance).
    Solo entran usuarios en estado activo: invitados y bloqueados tienen ``is_active=False``.
    """

    def authenticate(
        self,
        request: HttpRequest | None,
        username: str | None = None,
        password: str | None = None,
        **kwargs: Any,
    ) -> Any:
        if not username or password is None:
            return None
        user_model = get_user_model()
        login = username.strip()
        field = "email__iexact" if "@" in login else "username__iexact"
        try:
            user = user_model._default_manager.get(**{field: login})
        except user_model.DoesNotExist:
            user_model().set_password(password)  # Iguala el tiempo de respuesta.
            return None
        if user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None
