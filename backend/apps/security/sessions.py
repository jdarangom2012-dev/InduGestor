"""Seguimiento y revocación de sesiones de Django.

- Cada sesión autenticada tiene una fila ``UserSession`` identificada por el HMAC-SHA256 de
  su clave (con una clave derivada de ``SECRET_KEY``). La clave usable nunca se guarda.
- ``SessionRevocationMiddleware`` (después de ``AuthenticationMiddleware``) consulta la fila
  en cada solicitud autenticada: si está revocada, vacía la sesión y la solicitud continúa
  como anónima (la API responde 401). La consulta usa un índice único.
- ``last_seen_at`` se actualiza como máximo cada ``SESSION_ACTIVITY_INTERVAL`` segundos.
- La rotación (``cycle_key``: inicio de sesión, ``/auth/refresh/``, cambio de contraseña)
  actualiza el hash de la misma fila: la sesión sigue siendo la misma para el usuario.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from django.conf import settings
from django.contrib.auth import logout
from django.contrib.auth.models import AnonymousUser
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.utils import timezone
from django.utils.crypto import salted_hmac

from apps.common.network import client_ip

from .models import UserSession

_SALT = "indugestor.security.session-key"
USER_AGENT_MAX = 200


def hash_session_key(session_key: str) -> str:
    return salted_hmac(_SALT, session_key, algorithm="sha256").hexdigest()


def _current_key(request: HttpRequest) -> str | None:
    session = getattr(request, "session", None)
    if session is None:
        return None
    if not session.session_key:
        session.save()
    return session.session_key


def current_session(request: HttpRequest) -> UserSession | None:
    """La fila de la sesión de esta solicitud (``None`` si no hay sesión autenticada)."""
    cached = getattr(request, "_tracked_session", None)
    if cached is not None:
        return cached  # type: ignore[no-any-return]
    key = getattr(getattr(request, "session", None), "session_key", None)
    if not key:
        return None
    return UserSession.objects.filter(key_hash=hash_session_key(key)).first()


def track(request: HttpRequest, user: Any) -> UserSession:
    """Registra la sesión actual del usuario (tras iniciar sesión)."""
    key = _current_key(request)
    assert key is not None
    now = timezone.now()
    row, _ = UserSession.objects.update_or_create(
        key_hash=hash_session_key(key),
        defaults={
            "user": user,
            "last_seen_at": now,
            "ip_address": client_ip(request),
            "user_agent": request.META.get("HTTP_USER_AGENT", "")[:USER_AGENT_MAX],
            "revoked_at": None,
            "revoked_by": None,
            "revoke_reason": "",
        },
    )
    request._tracked_session = row  # type: ignore[attr-defined]
    return row


def rotate(request: HttpRequest) -> UserSession | None:
    """Cambia la clave de la sesión (``cycle_key``) y conserva su fila de seguimiento."""
    old_key = request.session.session_key
    request.session.cycle_key()
    new_key = request.session.session_key
    row = None
    if old_key:
        row = UserSession.objects.filter(key_hash=hash_session_key(old_key)).first()
    if row is not None and new_key:
        row.key_hash = hash_session_key(new_key)
        row.last_seen_at = timezone.now()
        row.save(update_fields=["key_hash", "last_seen_at"])
        request._tracked_session = row  # type: ignore[attr-defined]
        return row
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        return track(request, user)
    return None


def rekey(request: HttpRequest, old_key: str | None) -> None:
    """Tras un ``cycle_key`` hecho por Django (p. ej. ``update_session_auth_hash``)."""
    new_key = request.session.session_key
    if not old_key or not new_key or old_key == new_key:
        return
    UserSession.objects.filter(key_hash=hash_session_key(old_key)).update(
        key_hash=hash_session_key(new_key)
    )
    request.__dict__.pop("_tracked_session", None)


def active_sessions(user: Any) -> Any:
    """Sesiones no revocadas y no vencidas por inactividad."""
    cutoff = timezone.now() - timedelta(seconds=settings.SESSION_COOKIE_AGE)
    return UserSession.objects.filter(user=user, revoked_at__isnull=True, last_seen_at__gt=cutoff)


def revoke(sessions: Any, *, actor: Any, reason: str, at: Any = None) -> int:
    """Revoca las sesiones indicadas (``QuerySet``) que sigan activas. Devuelve cuántas."""
    return int(
        sessions.filter(revoked_at__isnull=True).update(
            revoked_at=at or timezone.now(),
            revoked_by=actor if getattr(actor, "is_authenticated", False) else None,
            revoke_reason=reason[:500],
        )
    )


def revoke_all(user: Any, *, actor: Any, reason: str, except_id: Any = None) -> int:
    queryset = UserSession.objects.filter(user=user)
    if except_id is not None:
        queryset = queryset.exclude(id=except_id)
    return revoke(queryset, actor=actor, reason=reason)


class SessionRevocationMiddleware:
    """Rechaza al instante las sesiones revocadas y anota la última actividad."""

    def __init__(self, get_response: Any) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            self._check(request, user)
        return self.get_response(request)

    def _check(self, request: HttpRequest, user: Any) -> None:
        key = request.session.session_key
        if not key:
            return
        row = (
            UserSession.objects.filter(key_hash=hash_session_key(key))
            .only("id", "user_id", "revoked_at", "last_seen_at")
            .first()
        )
        if row is None:
            # Sesión anterior al seguimiento (o creada fuera del inicio de sesión): se registra.
            track(request, user)
            return
        if row.revoked_at is not None or row.user_id != user.pk:
            logout(request)  # Vacía la sesión y borra la cookie en la respuesta.
            request.user = AnonymousUser()
            return
        request._tracked_session = row  # type: ignore[attr-defined]
        now = timezone.now()
        interval = timedelta(seconds=settings.SESSION_ACTIVITY_INTERVAL)
        if now - row.last_seen_at >= interval:
            # Una sola escritura por intervalo; condicionada para no pisar una revocación.
            with transaction.atomic():
                UserSession.objects.filter(id=row.id, revoked_at__isnull=True).update(
                    last_seen_at=now
                )
