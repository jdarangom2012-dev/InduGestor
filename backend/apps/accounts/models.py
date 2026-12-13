from django.contrib.auth.models import AbstractUser
from django.db import models


class Role(models.TextChoices):
    """Roles base. Se implementan como grupos de Django (ver migración 0002)."""

    ADMIN = "Administrador", "Administrador"
    SUPERVISOR = "Supervisor", "Supervisor"
    OPERATOR = "Operario", "Operario"
    QUALITY = "Calidad", "Calidad"


class User(AbstractUser):
    """Usuario de InduGestor. Inicia sesión con usuario o correo."""

    email = models.EmailField("correo", unique=True)
    full_name = models.CharField("nombre completo", max_length=150, blank=True)
    must_change_password = models.BooleanField(
        "debe cambiar la contraseña",
        default=False,
        help_text="Obliga a definir una contraseña nueva en el próximo inicio de sesión.",
    )

    REQUIRED_FIELDS = ["email"]

    class Meta:
        verbose_name = "usuario"
        verbose_name_plural = "usuarios"

    def save(self, *args: object, **kwargs: object) -> None:
        self.email = self.email.strip().lower()
        super().save(*args, **kwargs)  # type: ignore[arg-type]

    @property
    def display_name(self) -> str:
        return self.full_name or self.get_full_name() or self.username

    @property
    def initials(self) -> str:
        parts = [p for p in self.display_name.replace(".", " ").split() if p]
        return "".join(p[0] for p in parts[:2]).upper() or self.username[:2].upper()

    @property
    def roles(self) -> list[str]:
        names = list(self.groups.order_by("name").values_list("name", flat=True))
        if self.is_superuser and Role.ADMIN.value not in names:
            names.insert(0, Role.ADMIN.value)
        return names
