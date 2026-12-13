from django.conf import settings
from django.db import models


class AuditEventQuerySet(models.QuerySet["AuditEvent"]):
    def update(self, **kwargs: object) -> int:
        raise PermissionError("Los eventos de auditoría son inmutables.")

    def delete(self) -> tuple[int, dict[str, int]]:
        raise PermissionError("Los eventos de auditoría son inmutables.")


class AuditEvent(models.Model):
    """Registro inmutable de acciones relevantes (solo inserción)."""

    class Action(models.TextChoices):
        LOGIN_SUCCESS = "auth.login", "Inicio de sesión"
        LOGIN_FAILED = "auth.login_failed", "Intento de inicio de sesión fallido"
        LOGIN_LOCKED = "auth.login_locked", "Cuenta bloqueada temporalmente"
        LOGOUT = "auth.logout", "Cierre de sesión"
        PASSWORD_CHANGED = "auth.password_changed", "Cambio de contraseña"
        PASSWORD_RESET_REQUESTED = "auth.password_reset_requested", "Solicitud de recuperación"
        PASSWORD_RESET_DONE = "auth.password_reset_done", "Contraseña restablecida"

    created_at = models.DateTimeField("fecha", auto_now_add=True, db_index=True)
    action = models.CharField("acción", max_length=64, choices=Action.choices, db_index=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="usuario",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="audit_events",
    )
    # Usuario tal como se escribió (útil en intentos fallidos sin usuario válido).
    username = models.CharField("usuario escrito", max_length=254, blank=True)
    ip_address = models.GenericIPAddressField("IP", null=True, blank=True)
    user_agent = models.CharField("navegador", max_length=300, blank=True)
    details = models.JSONField("detalles", default=dict, blank=True)

    objects = AuditEventQuerySet.as_manager()

    class Meta:
        verbose_name = "evento de auditoría"
        verbose_name_plural = "eventos de auditoría"
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.created_at:%Y-%m-%d %H:%M} · {self.get_action_display()} · {self.username}"

    def save(self, *args: object, **kwargs: object) -> None:
        if self.pk is not None:
            raise PermissionError("Los eventos de auditoría son inmutables.")
        super().save(*args, **kwargs)  # type: ignore[arg-type]

    def delete(self, *args: object, **kwargs: object) -> tuple[int, dict[str, int]]:
        raise PermissionError("Los eventos de auditoría son inmutables.")
