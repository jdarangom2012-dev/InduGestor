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
        ORG_CREATED = "organization.created", "Creación de maestro organizacional"
        ORG_UPDATED = "organization.updated", "Modificación de maestro organizacional"
        ORG_ACTIVATED = "organization.activated", "Activación de maestro organizacional"
        ORG_DEACTIVATED = "organization.deactivated", "Desactivación de maestro organizacional"
        ORG_DELETED = "organization.deleted", "Eliminación de maestro organizacional sin uso"
        ORG_DENIED = "organization.denied", "Operación organizacional rechazada"
        CONTEXT_CHANGED = "organization.context_changed", "Cambio de contexto organizacional"
        ACCESS_GRANTED = "organization.access_granted", "Acceso organizacional otorgado"
        ACCESS_REVOKED = "organization.access_revoked", "Acceso organizacional retirado"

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
    # Entidad y organización responsables (sin FK: el evento sobrevive a cualquier cambio).
    entity_type = models.CharField("tipo de entidad", max_length=40, blank=True)
    entity_id = models.CharField("id de entidad", max_length=64, blank=True)
    company_id = models.UUIDField("empresa", null=True, blank=True)
    plant_id = models.UUIDField("planta", null=True, blank=True)

    objects = AuditEventQuerySet.as_manager()

    class Meta:
        verbose_name = "evento de auditoría"
        verbose_name_plural = "eventos de auditoría"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["entity_type", "entity_id"], name="audit_entity_idx"),
            models.Index(fields=["company_id", "created_at"], name="audit_company_idx"),
            models.Index(fields=["plant_id", "created_at"], name="audit_plant_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.created_at:%Y-%m-%d %H:%M} · {self.get_action_display()} · {self.username}"

    def save(self, *args: object, **kwargs: object) -> None:
        if self.pk is not None:
            raise PermissionError("Los eventos de auditoría son inmutables.")
        super().save(*args, **kwargs)  # type: ignore[arg-type]

    def delete(self, *args: object, **kwargs: object) -> tuple[int, dict[str, int]]:
        raise PermissionError("Los eventos de auditoría son inmutables.")
