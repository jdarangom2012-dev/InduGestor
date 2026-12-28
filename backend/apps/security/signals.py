"""Sesiones (al entrar y salir) y permisos que se quitan o devuelven a un rol."""

from typing import Any

from django.contrib.auth.models import Group
from django.contrib.auth.signals import user_logged_in, user_logged_out
from django.db.models.signals import m2m_changed
from django.dispatch import receiver
from django.http import HttpRequest

from . import sessions
from .models import Role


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


@receiver(
    m2m_changed, sender=Group.permissions.through, dispatch_uid="security_withheld_permissions"
)
def on_role_permissions_changed(
    sender: Any, instance: Any, action: str, reverse: bool, pk_set: set[int] | None, **kwargs: Any
) -> None:
    """Recuerda lo que se quita a un rol, venga de la API, de «Roles» o de «Grupos» en Jazzmin."""
    if reverse or action not in ("post_add", "post_remove", "pre_clear"):
        return
    role = Role.objects.filter(group=instance).first()
    if role is None:
        return
    if action == "post_add":
        role.withheld_permissions.remove(*(pk_set or ()))
    elif action == "post_remove":
        role.withheld_permissions.add(*(pk_set or ()))
    else:
        role.withheld_permissions.add(*instance.permissions.all())
