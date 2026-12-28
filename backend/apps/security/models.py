"""Roles, asignaciones con alcance y vigencia, y sesiones de usuario.

- Un **rol** es una capa sobre un ``Group`` de Django: el grupo y sus ``Permission`` son la
  fuente de verdad de los permisos; el rol agrega código estable, descripción, si es del
  sistema y si está activo.
- Una **asignación** une usuario, rol y alcance (empresa completa o una planta) con vigencia y
  estado. Las asignaciones vigentes son la única fuente de permisos y de alcance de un usuario
  que no es superusuario (reemplazan a ``organization.OrganizationAccess``; migración 0002).
- Una **sesión** registra cada sesión de Django por el HMAC de su clave (nunca la clave), para
  listarla y revocarla.

PostgreSQL garantiza: tipo de alcance coherente con empresa/planta, planta de la empresa
indicada (FK compuesta), vigencia válida, una sola asignación activa igual y estados válidos.
"""

import uuid

from django.conf import settings
from django.contrib.auth.models import Group, Permission
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Lower

role_code_validator = RegexValidator(
    r"^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$",
    "Usa de 1 a 40 caracteres: letras sin tildes, números, punto, guion o guion bajo.",
    code="invalid_code",
)


class Role(models.Model):
    """Rol del MES apoyado en un grupo de Django (uno a uno)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    group = models.OneToOneField(
        Group, verbose_name="grupo", on_delete=models.PROTECT, related_name="role"
    )
    code = models.CharField("código", max_length=40, validators=[role_code_validator])
    description = models.TextField("descripción", max_length=1000, blank=True)
    system_role = models.BooleanField(
        "rol del sistema",
        default=False,
        help_text="Creado por las migraciones: no se elimina ni cambia de código.",
    )
    is_active = models.BooleanField("activo", default=True)
    withheld_permissions = models.ManyToManyField(
        Permission,
        verbose_name="permisos retirados",
        blank=True,
        editable=False,
        related_name="+",
        help_text="Quitados a mano: los comandos seed_*_roles no los devuelven.",
    )
    created_at = models.DateTimeField("creado el", auto_now_add=True)
    updated_at = models.DateTimeField("modificado el", auto_now=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="creado por",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="modificado por",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )

    class Meta:
        verbose_name = "rol"
        verbose_name_plural = "roles"
        ordering = ["group__name"]
        constraints = [
            models.UniqueConstraint(Lower("code"), name="security_role_code_ci_uniq"),
        ]
        # Solo los permisos funcionales de seguridad (los CRUD genéricos no se usan).
        default_permissions = ()
        permissions = [
            ("manage_users", "Administrar usuarios y sus asignaciones"),
            ("manage_roles", "Administrar roles y sus permisos"),
            ("view_audit", "Consultar la auditoría"),
            ("export_audit", "Exportar la auditoría"),
            ("revoke_sessions", "Revocar sesiones de otros usuarios"),
        ]

    def __str__(self) -> str:
        return self.group.name

    @property
    def name(self) -> str:
        return self.group.name


class RoleAssignment(models.Model):
    """Rol de un usuario con alcance (empresa o planta), vigencia y estado."""

    class ScopeType(models.TextChoices):
        COMPANY = "company", "Empresa (corporativo)"
        PLANT = "plant", "Planta"

    class Status(models.TextChoices):
        ACTIVE = "active", "Activa"
        REVOKED = "revoked", "Retirada"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="usuario",
        on_delete=models.PROTECT,
        related_name="role_assignments",
    )
    role = models.ForeignKey(
        Role, verbose_name="rol", on_delete=models.PROTECT, related_name="assignments"
    )
    scope_type = models.CharField("tipo de alcance", max_length=10, choices=ScopeType.choices)
    company = models.ForeignKey(
        "organization.Company",
        verbose_name="empresa",
        on_delete=models.PROTECT,
        related_name="role_assignments",
    )
    plant = models.ForeignKey(
        "organization.Plant",
        verbose_name="planta",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="role_assignments",
    )
    valid_from = models.DateTimeField("vigente desde")
    valid_until = models.DateTimeField(
        "vigente hasta", null=True, blank=True, help_text="Vacío: sin vencimiento."
    )
    status = models.CharField(
        "estado", max_length=10, choices=Status.choices, default=Status.ACTIVE
    )
    revoked_at = models.DateTimeField("retirada el", null=True, blank=True)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="retirada por",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    revoke_reason = models.CharField("motivo del retiro", max_length=500, blank=True)
    created_at = models.DateTimeField("creada el", auto_now_add=True)
    updated_at = models.DateTimeField("modificada el", auto_now=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="asignada por",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="modificada por",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )

    class Meta:
        verbose_name = "asignación de rol"
        verbose_name_plural = "asignaciones de rol"
        default_permissions = ()
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=(Q(scope_type="company") & Q(plant__isnull=True))
                | (Q(scope_type="plant") & Q(plant__isnull=False)),
                name="security_assignment_scope_coherent",
            ),
            models.CheckConstraint(
                condition=Q(valid_until__isnull=True) | Q(valid_until__gt=F("valid_from")),
                name="security_assignment_validity",
            ),
            models.CheckConstraint(
                condition=Q(status__in=["active", "revoked"]),
                name="security_assignment_status_valid",
            ),
            models.CheckConstraint(
                condition=Q(status="active", revoked_at__isnull=True)
                | Q(status="revoked", revoked_at__isnull=False),
                name="security_assignment_revoked_has_date",
            ),
            # Una sola asignación activa del mismo rol en el mismo alcance.
            models.UniqueConstraint(
                fields=["user", "role", "company", "plant"],
                condition=Q(status="active"),
                nulls_distinct=False,
                name="security_assignment_active_uniq",
            ),
        ]
        indexes = [
            models.Index(fields=["user", "status"], name="security_asg_user_status_idx"),
            models.Index(fields=["company", "status"], name="security_asg_company_idx"),
            models.Index(fields=["plant", "status"], name="security_asg_plant_idx"),
        ]

    def __str__(self) -> str:
        scope = self.plant.name if self.plant_id else self.company.trade_name  # type: ignore[union-attr]
        return f"{self.user} → {self.role} ({scope})"

    def save(self, *args: object, **kwargs: object) -> None:
        # La empresa de una asignación de planta es siempre la de su planta (la FK compuesta
        # de la migración 0002 lo exige también en PostgreSQL).
        if self.plant_id:
            self.company_id = self.plant.company_id  # type: ignore[union-attr]
        super().save(*args, **kwargs)  # type: ignore[arg-type]


class UserSession(models.Model):
    """Sesión de Django identificada por el HMAC de su clave (la clave nunca se guarda)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="usuario",
        on_delete=models.CASCADE,
        related_name="tracked_sessions",
    )
    key_hash = models.CharField("HMAC de la clave de sesión", max_length=64, unique=True)
    created_at = models.DateTimeField("iniciada el", auto_now_add=True)
    last_seen_at = models.DateTimeField("última actividad")
    # Datos sensibles: solo los ve el propio usuario y quien puede revocar sus sesiones.
    ip_address = models.GenericIPAddressField("IP", null=True, blank=True)
    user_agent = models.CharField("navegador", max_length=200, blank=True)
    revoked_at = models.DateTimeField("revocada el", null=True, blank=True)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="revocada por",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    revoke_reason = models.CharField("motivo", max_length=500, blank=True)

    class Meta:
        verbose_name = "sesión"
        verbose_name_plural = "sesiones"
        default_permissions = ()
        ordering = ["-last_seen_at"]
        indexes = [
            models.Index(fields=["user", "revoked_at"], name="security_session_user_idx"),
        ]

    @property
    def is_active(self) -> bool:
        return self.revoked_at is None
