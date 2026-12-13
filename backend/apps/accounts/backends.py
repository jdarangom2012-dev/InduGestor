from typing import Any

from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.http import HttpRequest


class UsernameOrEmailBackend(ModelBackend):
    """Permite iniciar sesión con el nombre de usuario o con el correo."""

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
