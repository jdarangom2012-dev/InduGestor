import unicodedata
import uuid
from typing import Any

from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils import timezone

from apps.common.validators import validate_timezone


class Role(models.TextChoices):
    """Roles base. Se implementan como grupos de Django (ver migración 0002)."""

    ADMIN = "Administrador", "Administrador"
    SUPERVISOR = "Supervisor", "Supervisor"
    OPERATOR = "Operario", "Operario"
    QUALITY = "Calidad", "Calidad"


def normalize_email(value: str) -> str:
    return (value or "").strip().lower()


def normalize_login(value: str) -> str:
    """Usuario normalizado: NFKC, sin espacios exteriores y en minúsculas."""
    return unicodedata.normalize("NFKC", value or "").strip().lower()


def normalize_name(value: str) -> str:
    """Nombre o apellido: NFKC y espacios internos simples."""
    return " ".join(unicodedata.normalize("NFKC", value or "").split())


# Campos que save() recalcula; se agregan a update_fields para no perder la normalización.
DERIVED_FIELDS = {
    "email",
    "username",
    "first_name",
    "last_name",
    "full_name",
    "is_active",
    "status",
    "blocked_at",
    "block_reason",
    "activated_at",
    "blocked_by",
}


class User(AbstractUser):
    """Usuario de InduGestor. Inicia sesión con usuario o correo.

    El PK entero se conserva para uso interno (sesiones, claves foráneas existentes). Las API
    nuevas identifican al usuario solo por ``public_id`` (UUID aleatorio, inmutable).

    Estado operativo (``status``): invitado, activo o bloqueado (bloqueo administrativo con
    motivo, fecha y actor). El bloqueo temporal por intentos fallidos es otra cosa: vive en la
    caché (``accounts.lockout``) y vence solo. ``is_active`` refleja ``status == active`` y
    PostgreSQL lo exige.
    """

    class Status(models.TextChoices):
        INVITED = "invited", "Invitado"
        ACTIVE = "active", "Activo"
        BLOCKED = "blocked", "Bloqueado"

    class Language(models.TextChoices):
        SPANISH = "es", "Español"
        ENGLISH = "en", "English"

    public_id = models.UUIDField(
        "identificador público", default=uuid.uuid4, unique=True, editable=False
    )
    email = models.EmailField("correo", unique=True)
    full_name = models.CharField(
        "nombre completo",
        max_length=150,
        blank=True,
        help_text="Se compone de nombres y apellidos; se conserva por compatibilidad.",
    )
    must_change_password = models.BooleanField(
        "debe cambiar la contraseña",
        default=False,
        help_text="Obliga a definir una contraseña nueva en el próximo inicio de sesión.",
    )
    preferred_language = models.CharField(
        "idioma preferido", max_length=5, choices=Language.choices, default=Language.SPANISH
    )
    timezone = models.CharField(
        "zona horaria", max_length=64, default="America/Bogota", validators=[validate_timezone]
    )
    status = models.CharField(
        "estado", max_length=10, choices=Status.choices, default=Status.ACTIVE, db_index=True
    )
    invited_at = models.DateTimeField("invitado el", null=True, blank=True)
    invited_by = models.ForeignKey(
        "self",
        verbose_name="invitado por",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    activated_at = models.DateTimeField("activado el", null=True, blank=True)
    blocked_at = models.DateTimeField("bloqueado el", null=True, blank=True)
    blocked_by = models.ForeignKey(
        "self",
        verbose_name="bloqueado por",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    block_reason = models.CharField("motivo del bloqueo", max_length=500, blank=True)

    REQUIRED_FIELDS = ["email"]

    class Meta:
        verbose_name = "usuario"
        verbose_name_plural = "usuarios"
        constraints = [
            models.UniqueConstraint(Lower("email"), name="accounts_user_email_ci_uniq"),
            models.UniqueConstraint(Lower("username"), name="accounts_user_username_ci_uniq"),
            models.CheckConstraint(
                condition=Q(status__in=["invited", "active", "blocked"]),
                name="accounts_user_status_valid",
            ),
            # is_active es una consecuencia del estado: no pueden contradecirse.
            models.CheckConstraint(
                condition=Q(status="active", is_active=True)
                | (~Q(status="active") & Q(is_active=False)),
                name="accounts_user_active_matches_status",
            ),
            models.CheckConstraint(
                condition=~Q(status="blocked")
                | (Q(blocked_at__isnull=False) & ~Q(block_reason="")),
                name="accounts_user_block_has_reason",
            ),
        ]

    def save(self, *args: object, **kwargs: object) -> None:
        self.email = normalize_email(self.email)
        self.username = normalize_login(self.username)
        self.first_name = normalize_name(self.first_name)
        self.last_name = normalize_name(self.last_name)
        composed = " ".join(p for p in (self.first_name, self.last_name) if p)
        if composed:
            self.full_name = composed[:150]
        if self.is_active != self._initial_active and self.status == self._initial_status:
            # Compatibilidad: se cambió is_active directamente (administración de Django,
            # código anterior). Desactivar es un bloqueo administrativo con fecha y motivo;
            # reactivar lo levanta.
            if not self.is_active:
                self.status = self.Status.BLOCKED
                self.blocked_at = self.blocked_at or timezone.now()
                self.block_reason = self.block_reason or "Cuenta desactivada (is_active)."
            elif self.status == self.Status.BLOCKED:
                self.status = self.Status.ACTIVE
                self.blocked_at = None
                self.blocked_by = None
                self.block_reason = ""
        self.is_active = self.status == self.Status.ACTIVE
        if self.is_active and self.activated_at is None:
            self.activated_at = timezone.now()
        update_fields = kwargs.get("update_fields")
        if update_fields is not None:
            kwargs["update_fields"] = set(update_fields) | DERIVED_FIELDS  # type: ignore[arg-type]
        super().save(*args, **kwargs)  # type: ignore[arg-type]
        self._initial_status, self._initial_active = self.status, self.is_active

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._initial_status, self._initial_active = self.status, self.is_active

    @property
    def display_name(self) -> str:
        return self.full_name or self.get_full_name() or self.username

    @property
    def initials(self) -> str:
        parts = [p for p in self.display_name.replace(".", " ").split() if p]
        return "".join(p[0] for p in parts[:2]).upper() or self.username[:2].upper()

    @property
    def roles(self) -> list[str]:
        """Nombres de los roles con asignación vigente (o Administrador si es superusuario)."""
        from apps.security.authz import effective_role_names

        names = effective_role_names(self)
        if self.is_superuser and Role.ADMIN.value not in names:
            names.insert(0, Role.ADMIN.value)
        return names
