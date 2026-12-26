"""Usuarios locales del nodo, contraseñas con scrypt y sesiones del lado del servidor."""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
from collections import defaultdict, deque
from datetime import datetime, timedelta
from typing import Any

from .store import Conflict, Store, iso, new_id

ROLES = ("engineering", "supervisor", "operator", "viewer")
ROLE_LABELS = {
    "engineering": "Ingeniería",
    "supervisor": "Supervisor",
    "operator": "Operador",
    "viewer": "Consulta",
}
USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,63}$")
MIN_PASSWORD = 12
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**14, 8, 1
LOGIN_WINDOW_S = 300
LOGIN_MAX_FAILURES = 5


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=32
    )
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        _, n, r, p, salt, digest = encoded.split("$")
        computed = hashlib.scrypt(
            password.encode(),
            salt=base64.b64decode(salt),
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=32,
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(computed, base64.b64decode(digest))


# Hash fijo para que un usuario inexistente tarde lo mismo que una contraseña incorrecta.
_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


def validate_new_user(username: str, password: str, role: str) -> list[str]:
    errors = []
    if not USERNAME_RE.match(username or ""):
        errors.append("El usuario debe tener de 3 a 64 caracteres: minúsculas, números, . _ -")
    if len(password or "") < MIN_PASSWORD:
        errors.append(f"La contraseña debe tener al menos {MIN_PASSWORD} caracteres.")
    if role not in ROLES:
        errors.append("El rol debe ser engineering o viewer.")
    return errors


def create_user(store: Store, username: str, password: str, role: str, now: datetime) -> str:
    errors = validate_new_user(username, password, role)
    if errors:
        raise ValueError(" ".join(errors))
    user_id = new_id()
    with store.tx() as db:
        if db.execute(
            "SELECT 1 FROM local_user WHERE lower(username) = lower(?)", (username,)
        ).fetchone():
            raise Conflict("username_taken", "Ya existe un usuario con ese nombre.")
        db.execute(
            "INSERT INTO local_user (id, username, password_hash, role, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (user_id, username, hash_password(password), role, iso(now)),
        )
        store.audit(
            at=now,
            actor="cli",
            source="local",
            action="user.created",
            entity="local_user",
            entity_id=user_id,
            result="ok",
            correlation_id=new_id(),
            after={"username": username, "role": role},
            db=db,
        )
    return user_id


def set_password(store: Store, username: str, password: str, now: datetime) -> None:
    if len(password or "") < MIN_PASSWORD:
        raise ValueError(f"La contraseña debe tener al menos {MIN_PASSWORD} caracteres.")
    with store.tx() as db:
        row = db.execute(
            "SELECT id FROM local_user WHERE lower(username) = lower(?)", (username,)
        ).fetchone()
        if row is None:
            raise Conflict("not_found", "El usuario no existe.")
        db.execute(
            "UPDATE local_user SET password_hash = ? WHERE id = ?",
            (hash_password(password), row["id"]),
        )
        db.execute("DELETE FROM session WHERE user_id = ?", (row["id"],))
        store.audit(
            at=now,
            actor="cli",
            source="local",
            action="user.password_changed",
            entity="local_user",
            entity_id=row["id"],
            result="ok",
            correlation_id=new_id(),
            db=db,
        )


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class LoginThrottle:
    """Bloquea temporalmente un usuario o un origen tras 5 intentos fallidos en 5 minutos."""

    def __init__(self) -> None:
        self._failures: dict[str, deque[float]] = defaultdict(deque)

    def _prune(self, key: str, now: float) -> deque[float]:
        items = self._failures[key]
        while items and now - items[0] > LOGIN_WINDOW_S:
            items.popleft()
        return items

    def blocked(self, keys: list[str], now: float) -> bool:
        return any(len(self._prune(key, now)) >= LOGIN_MAX_FAILURES for key in keys)

    def fail(self, keys: list[str], now: float) -> None:
        for key in keys:
            self._failures[key].append(now)

    def reset(self, keys: list[str]) -> None:
        for key in keys:
            self._failures.pop(key, None)


def authenticate(store: Store, username: str, password: str) -> dict[str, Any] | None:
    row = store.one(
        "SELECT * FROM local_user WHERE lower(username) = lower(?) AND active = 1",
        (username or "",),
    )
    if row is None:
        verify_password(password or "", _DUMMY_HASH)
        return None
    return row if verify_password(password or "", row["password_hash"]) else None


def open_session(store: Store, user_id: str, now: datetime, hours: int) -> tuple[str, str]:
    token = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(24)
    with store.tx() as db:
        db.execute("DELETE FROM session WHERE expires_at < ?", (iso(now),))
        db.execute(
            "INSERT INTO session (token_hash, user_id, csrf_token, created_at, expires_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (_token_hash(token), user_id, csrf, iso(now), iso(now + timedelta(hours=hours))),
        )
    return token, csrf


def session_user(store: Store, token: str | None, now: datetime) -> dict[str, Any] | None:
    if not token:
        return None
    return store.one(
        "SELECT u.id, u.username, u.role, s.csrf_token, s.token_hash FROM session s "
        "JOIN local_user u ON u.id = s.user_id "
        "WHERE s.token_hash = ? AND s.expires_at > ? AND u.active = 1",
        (_token_hash(token), iso(now)),
    )


def close_session(store: Store, token: str | None) -> None:
    if token:
        with store.tx() as db:
            db.execute("DELETE FROM session WHERE token_hash = ?", (_token_hash(token),))
