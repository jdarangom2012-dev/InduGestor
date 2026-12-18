import uuid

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
        # Sprint 02: identidad, roles, sesiones y auditoría.
        LOGOUT_FAILED = "auth.logout_failed", "Cierre de sesión rechazado"
        SESSION_REFRESHED = "auth.session_refreshed", "Sesión renovada"
        PASSWORD_CHANGE_FAILED = "auth.password_change_failed", "Cambio de contraseña rechazado"
        PASSWORD_RESET_FAILED = "auth.password_reset_failed", "Restablecimiento rechazado"
        INVITATION_ACCEPTED = "auth.invitation_accepted", "Invitación aceptada"
        INVITATION_FAILED = "auth.invitation_failed", "Activación de invitación rechazada"
        PROFILE_UPDATED = "auth.profile_updated", "Perfil propio modificado"
        SESSION_REVOKED = "security.session_revoked", "Sesión revocada"
        USER_INVITED = "security.user_invited", "Usuario invitado"
        USER_UPDATED = "security.user_updated", "Usuario modificado"
        USER_BLOCKED = "security.user_blocked", "Usuario bloqueado"
        USER_UNBLOCKED = "security.user_unblocked", "Usuario desbloqueado"
        ROLE_CREATED = "security.role_created", "Rol creado"
        ROLE_UPDATED = "security.role_updated", "Rol modificado"
        ROLE_DELETED = "security.role_deleted", "Rol eliminado"
        ROLE_PERMISSIONS_CHANGED = "security.role_permissions_changed", "Permisos de rol cambiados"
        ASSIGNMENT_CREATED = "security.assignment_created", "Rol asignado"
        ASSIGNMENT_UPDATED = "security.assignment_updated", "Asignación de rol modificada"
        ASSIGNMENT_REVOKED = "security.assignment_revoked", "Asignación de rol retirada"
        AUDIT_VIEWED = "audit.viewed", "Consulta de auditoría"
        AUDIT_EXPORTED = "audit.exported", "Exportación de auditoría"
        # Sprint 03: catálogos.
        UNIT_CREATED = "catalog.unit_created", "Unidad creada"
        UNIT_UPDATED = "catalog.unit_updated", "Unidad modificada"
        UNIT_ACTIVATED = "catalog.unit_activated", "Unidad activada"
        UNIT_DEACTIVATED = "catalog.unit_deactivated", "Unidad desactivada"
        CATEGORY_CREATED = "catalog.category_created", "Categoría creada"
        CATEGORY_UPDATED = "catalog.category_updated", "Categoría modificada"
        CATEGORY_ACTIVATED = "catalog.category_activated", "Categoría activada"
        CATEGORY_DEACTIVATED = "catalog.category_deactivated", "Categoría desactivada"
        MATERIAL_CREATED = "catalog.material_created", "Material creado"
        MATERIAL_UPDATED = "catalog.material_updated", "Material modificado"
        MATERIAL_ACTIVATED = "catalog.material_activated", "Material activado"
        MATERIAL_DEACTIVATED = "catalog.material_deactivated", "Material desactivado"
        PRODUCT_CREATED = "catalog.product_created", "Producto creado"
        PRODUCT_UPDATED = "catalog.product_updated", "Producto modificado"
        PRODUCT_ACTIVATED = "catalog.product_activated", "Producto activado"
        PRODUCT_DEACTIVATED = "catalog.product_deactivated", "Producto desactivado"
        ALTERNATE_CODE_CREATED = "catalog.alternate_code_created", "Código alterno creado"
        ALTERNATE_CODE_UPDATED = "catalog.alternate_code_updated", "Código alterno modificado"
        ALTERNATE_CODE_DEACTIVATED = (
            "catalog.alternate_code_deactivated",
            "Código alterno desactivado",
        )
        IMPORT_VALIDATED = "catalog.import_validated", "Importación validada"
        IMPORT_EXECUTED = "catalog.import_executed", "Importación ejecutada"
        IMPORT_FAILED = "catalog.import_failed", "Importación fallida"
        CATALOG_EXPORTED = "catalog.exported", "Exportación de catálogo"
        CATALOG_DENIED = "catalog.denied", "Operación de catálogo rechazada"

    class Outcome(models.TextChoices):
        SUCCESS = "success", "Éxito"
        DENIED = "denied", "Rechazado"
        FAILURE = "failure", "Fallido"

    public_id = models.UUIDField(
        "identificador público", default=uuid.uuid4, unique=True, editable=False
    )
    created_at = models.DateTimeField("fecha", auto_now_add=True, db_index=True)
    outcome = models.CharField(
        "resultado", max_length=10, choices=Outcome.choices, default=Outcome.SUCCESS
    )
    correlation_id = models.CharField("id de correlación", max_length=64, blank=True)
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
    # Cambios redactados: {"campo": {"before": ..., "after": ...}}.
    changes = models.JSONField("cambios", default=dict, blank=True)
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
            models.Index(fields=["correlation_id"], name="audit_correlation_idx"),
            models.Index(fields=["action", "created_at"], name="audit_action_idx"),
            models.Index(fields=["actor", "created_at"], name="audit_actor_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(outcome__in=["success", "denied", "failure"]),
                name="audit_outcome_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.created_at:%Y-%m-%d %H:%M} · {self.get_action_display()} · {self.username}"

    def save(self, *args: object, **kwargs: object) -> None:
        if self.pk is not None:
            raise PermissionError("Los eventos de auditoría son inmutables.")
        super().save(*args, **kwargs)  # type: ignore[arg-type]

    def delete(self, *args: object, **kwargs: object) -> tuple[int, dict[str, int]]:
        raise PermissionError("Los eventos de auditoría son inmutables.")
