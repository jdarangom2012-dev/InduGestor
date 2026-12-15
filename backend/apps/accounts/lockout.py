"""Bloqueo temporal tras varios intentos fallidos, con un contador canónico por cuenta.

- Si el identificador escrito (usuario o correo, con cualquier combinación de mayúsculas)
  corresponde a una cuenta, todos sus intentos cuentan en un único contador ligado a su
  ``public_id``. Así, alternar entre usuario y correo no multiplica los intentos.
- Si no corresponde a ninguna cuenta, el contador es por identificador normalizado. La
  respuesta y el tiempo son los mismos que para una cuenta real: no se revela si existe.
- Las claves de la caché (Redis en producción) son un HMAC estable con ``SECRET_KEY``: no
  contienen usuarios, correos ni ``public_id`` en texto claro.

La búsqueda de la cuenta usa la misma regla que el backend de autenticación
(``UsernameOrEmailBackend``): con ``@`` se busca por correo y sin él por usuario.
"""

from typing import Any
from uuid import UUID

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.utils.crypto import salted_hmac

_SALT = "indugestor.accounts.lockout"


def normalize(identifier: str) -> str:
    return identifier.strip().lower()


def find_account(identifier: str) -> UUID | None:
    """El ``public_id`` de la cuenta que corresponde al identificador escrito, o ``None``."""
    login = identifier.strip()
    if not login:
        return None
    field = "email__iexact" if "@" in login else "username__iexact"
    manager = get_user_model()._default_manager
    return manager.filter(**{field: login}).values_list("public_id", flat=True).first()


def _digest(value: str) -> str:
    return salted_hmac(_SALT, value, algorithm="sha256").hexdigest()


def _account_key(public_id: UUID) -> str:
    return f"auth:fails:acct:{_digest(f'acct:{public_id}')}"


def account_key(user: Any) -> str:
    return _account_key(user.public_id)


def identifier_key(identifier: str) -> str:
    return f"auth:fails:id:{_digest(f'id:{normalize(identifier)}')}"


def key_for(identifier: str) -> str:
    """Clave canónica: por cuenta si existe; si no, por identificador normalizado."""
    public_id = find_account(identifier)
    return _account_key(public_id) if public_id is not None else identifier_key(identifier)


def is_locked(key: str) -> bool:
    return cache.get(key, 0) >= settings.AUTH_LOCKOUT_ATTEMPTS


def register_failure(key: str) -> int:
    timeout = settings.AUTH_LOCKOUT_MINUTES * 60
    if cache.add(key, 1, timeout):
        return 1
    try:
        return cache.incr(key)
    except ValueError:
        cache.set(key, 1, timeout)
        return 1


def reset(key: str) -> None:
    cache.delete(key)


def reset_account(user: Any) -> None:
    """Limpia el contador de la cuenta (login correcto o contraseña restablecida)."""
    cache.delete(account_key(user))
