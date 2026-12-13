"""Bloqueo temporal tras varios intentos fallidos (por usuario escrito)."""

from django.conf import settings
from django.core.cache import cache


def _key(username: str) -> str:
    return f"auth:fails:{username.strip().lower()}"


def is_locked(username: str) -> bool:
    return cache.get(_key(username), 0) >= settings.AUTH_LOCKOUT_ATTEMPTS


def register_failure(username: str) -> int:
    key = _key(username)
    timeout = settings.AUTH_LOCKOUT_MINUTES * 60
    if cache.add(key, 1, timeout):
        return 1
    try:
        return cache.incr(key)
    except ValueError:
        cache.set(key, 1, timeout)
        return 1


def reset(username: str) -> None:
    cache.delete(_key(username))
