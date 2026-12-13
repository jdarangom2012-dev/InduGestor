"""Invitaciones: enlace firmado, con vencimiento y de un solo uso.

El token firma el ``public_id`` del usuario y una huella de su estado (estado, contraseña y
fecha de invitación). Al activar la cuenta (o reenviar la invitación) la huella cambia y el
enlace anterior deja de servir. Vence a las ``INVITATION_TIMEOUT`` segundos (72 h por defecto).
"""

import hashlib
from typing import Any

from django.conf import settings
from django.core import signing
from django.core.mail import send_mail

from .models import User

_SALT = "indugestor.accounts.invitation"


def _fingerprint(user: User) -> str:
    raw = f"{user.status}|{user.password}|{user.invited_at.isoformat() if user.invited_at else ''}"
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def make_token(user: User) -> str:
    return signing.dumps({"u": str(user.public_id), "f": _fingerprint(user)}, salt=_SALT)


def check_token(token: str) -> User | None:
    """Usuario invitado del token, o ``None`` si el token no sirve (sin decir por qué)."""
    try:
        data: Any = signing.loads(token, salt=_SALT, max_age=settings.INVITATION_TIMEOUT)
    except signing.BadSignature:
        return None
    if not isinstance(data, dict):
        return None
    user = User.objects.filter(public_id=data.get("u"), status=User.Status.INVITED).first()
    if user is None or data.get("f") != _fingerprint(user):
        return None
    return user


def link(user: User) -> str:
    return f"{settings.FRONTEND_URL}/#/activar?token={make_token(user)}"


def send(user: User) -> None:
    hours = settings.INVITATION_TIMEOUT // 3600
    send_mail(
        subject="Te invitaron a InduGestor MES",
        message=(
            f"Hola {user.display_name}:\n\n"
            "Te crearon una cuenta en InduGestor MES.\n"
            f"Tu usuario es: {user.username}\n\n"
            f"Abre este enlace para definir tu contraseña (vence en {hours} horas):\n\n"
            f"{link(user)}\n\n"
            "Si no esperabas esta invitación, ignora este correo.\n"
        ),
        from_email=None,
        recipient_list=[user.email],
    )
