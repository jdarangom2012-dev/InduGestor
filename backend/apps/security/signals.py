"""Registra la sesión al iniciar sesión y la cierra al salir."""

from typing import Any

from django.contrib.auth.signals import user_logged_in, user_logged_out
from django.dispatch import receiver
from django.http import HttpRequest

from . import sessions


@receiver(user_logged_in, dispatch_uid="security_track_session")
def on_login(sender: Any, request: HttpRequest | None, user: Any, **kwargs: Any) -> None:
    if request is not None and hasattr(request, "session"):
        sessions.track(request, user)


@receiver(user_logged_out, dispatch_uid="security_close_session")
def on_logout(sender: Any, request: HttpRequest | None, user: Any, **kwargs: Any) -> None:
    if request is None or user is None:
        return
    row = sessions.current_session(request)
    if row is not None and row.revoked_at is None:
        sessions.revoke(type(row).objects.filter(id=row.id), actor=user, reason="Cierre de sesión")
