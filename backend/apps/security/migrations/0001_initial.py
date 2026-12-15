"""Roles, asignaciones con alcance y vigencia, y sesiones (Sprint 02).

La FK compuesta (plant_id, company_id) → planta (id, company_id) impide en PostgreSQL una
asignación "empresa A + planta de la empresa B". Con alcance de empresa (plant_id nulo) no se
evalúa (MATCH SIMPLE); la restricción CHECK de coherencia exige entonces que no haya planta.
"""

import uuid

import django.core.validators
import django.db.models.deletion
import django.db.models.functions.text
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("auth", "0012_alter_user_first_name_max_length"),
        ("organization", "0004_access_company_integrity"),
        ("accounts", "0003_user_identity"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Role",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                (
                    "code",
                    models.CharField(
                        max_length=40,
                        validators=[
                            django.core.validators.RegexValidator(
                                "^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$",
                                "Usa de 1 a 40 caracteres: letras sin tildes, números, punto, guion o guion bajo.",
                                code="invalid_code",
                            )
                        ],
                        verbose_name="código",
                    ),
                ),
                (
                    "description",
                    models.TextField(blank=True, max_length=1000, verbose_name="descripción"),
                ),
                (
                    "system_role",
                    models.BooleanField(
                        default=False,
                        help_text="Creado por las migraciones: no se elimina ni cambia de código.",
                        verbose_name="rol del sistema",
                    ),
                ),
                ("is_active", models.BooleanField(default=True, verbose_name="activo")),
                ("created_at", models.DateTimeField(auto_now_add=True, verbose_name="creado el")),
                ("updated_at", models.DateTimeField(auto_now=True, verbose_name="modificado el")),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="creado por",
                    ),
                ),
                (
                    "group",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="role",
                        to="auth.group",
                        verbose_name="grupo",
                    ),
                ),
                (
                    "updated_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="modificado por",
                    ),
                ),
            ],
            options={
                "verbose_name": "rol",
                "verbose_name_plural": "roles",
                "ordering": ["group__name"],
                "permissions": [
                    ("manage_users", "Administrar usuarios y sus asignaciones"),
                    ("manage_roles", "Administrar roles y sus permisos"),
                    ("view_audit", "Consultar la auditoría"),
                    ("export_audit", "Exportar la auditoría"),
                    ("revoke_sessions", "Revocar sesiones de otros usuarios"),
                ],
                "default_permissions": (),
            },
        ),
        migrations.CreateModel(
            name="RoleAssignment",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                (
                    "scope_type",
                    models.CharField(
                        choices=[("company", "Empresa (corporativo)"), ("plant", "Planta")],
                        max_length=10,
                        verbose_name="tipo de alcance",
                    ),
                ),
                ("valid_from", models.DateTimeField(verbose_name="vigente desde")),
                (
                    "valid_until",
                    models.DateTimeField(
                        blank=True,
                        help_text="Vacío: sin vencimiento.",
                        null=True,
                        verbose_name="vigente hasta",
                    ),
                ),
                (
                    "status",
                    models.CharField(
                        choices=[("active", "Activa"), ("revoked", "Retirada")],
                        default="active",
                        max_length=10,
                        verbose_name="estado",
                    ),
                ),
                (
                    "revoked_at",
                    models.DateTimeField(blank=True, null=True, verbose_name="retirada el"),
                ),
                (
                    "revoke_reason",
                    models.CharField(blank=True, max_length=500, verbose_name="motivo del retiro"),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True, verbose_name="creada el")),
                ("updated_at", models.DateTimeField(auto_now=True, verbose_name="modificada el")),
                (
                    "company",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="role_assignments",
                        to="organization.company",
                        verbose_name="empresa",
                    ),
                ),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="asignada por",
                    ),
                ),
                (
                    "plant",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="role_assignments",
                        to="organization.plant",
                        verbose_name="planta",
                    ),
                ),
                (
                    "revoked_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="retirada por",
                    ),
                ),
                (
                    "role",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="assignments",
                        to="security.role",
                        verbose_name="rol",
                    ),
                ),
                (
                    "updated_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="modificada por",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="role_assignments",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="usuario",
                    ),
                ),
            ],
            options={
                "verbose_name": "asignación de rol",
                "verbose_name_plural": "asignaciones de rol",
                "ordering": ["-created_at"],
                "default_permissions": (),
            },
        ),
        migrations.CreateModel(
            name="UserSession",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                (
                    "key_hash",
                    models.CharField(
                        max_length=64, unique=True, verbose_name="HMAC de la clave de sesión"
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True, verbose_name="iniciada el")),
                ("last_seen_at", models.DateTimeField(verbose_name="última actividad")),
                (
                    "ip_address",
                    models.GenericIPAddressField(blank=True, null=True, verbose_name="IP"),
                ),
                (
                    "user_agent",
                    models.CharField(blank=True, max_length=200, verbose_name="navegador"),
                ),
                (
                    "revoked_at",
                    models.DateTimeField(blank=True, null=True, verbose_name="revocada el"),
                ),
                (
                    "revoke_reason",
                    models.CharField(blank=True, max_length=500, verbose_name="motivo"),
                ),
                (
                    "revoked_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="revocada por",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="tracked_sessions",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="usuario",
                    ),
                ),
            ],
            options={
                "verbose_name": "sesión",
                "verbose_name_plural": "sesiones",
                "ordering": ["-last_seen_at"],
                "default_permissions": (),
            },
        ),
        migrations.AddConstraint(
            model_name="role",
            constraint=models.UniqueConstraint(
                django.db.models.functions.text.Lower("code"), name="security_role_code_ci_uniq"
            ),
        ),
        migrations.AddIndex(
            model_name="roleassignment",
            index=models.Index(fields=["user", "status"], name="security_asg_user_status_idx"),
        ),
        migrations.AddIndex(
            model_name="roleassignment",
            index=models.Index(fields=["company", "status"], name="security_asg_company_idx"),
        ),
        migrations.AddIndex(
            model_name="roleassignment",
            index=models.Index(fields=["plant", "status"], name="security_asg_plant_idx"),
        ),
        migrations.AddConstraint(
            model_name="roleassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("scope_type", "company"), ("plant__isnull", True)),
                    models.Q(("scope_type", "plant"), ("plant__isnull", False)),
                    _connector="OR",
                ),
                name="security_assignment_scope_coherent",
            ),
        ),
        migrations.AddConstraint(
            model_name="roleassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("valid_until__isnull", True),
                    ("valid_until__gt", models.F("valid_from")),
                    _connector="OR",
                ),
                name="security_assignment_validity",
            ),
        ),
        migrations.AddConstraint(
            model_name="roleassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(("status__in", ["active", "revoked"])),
                name="security_assignment_status_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="roleassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("revoked_at__isnull", True), ("status", "active")),
                    models.Q(("revoked_at__isnull", False), ("status", "revoked")),
                    _connector="OR",
                ),
                name="security_assignment_revoked_has_date",
            ),
        ),
        migrations.AddConstraint(
            model_name="roleassignment",
            constraint=models.UniqueConstraint(
                condition=models.Q(("status", "active")),
                fields=("user", "role", "company", "plant"),
                name="security_assignment_active_uniq",
                nulls_distinct=False,
            ),
        ),
        migrations.AddIndex(
            model_name="usersession",
            index=models.Index(fields=["user", "revoked_at"], name="security_session_user_idx"),
        ),
        migrations.RunSQL(
            """
            ALTER TABLE security_roleassignment
                ADD CONSTRAINT security_assignment_plant_same_company_fk
                FOREIGN KEY (plant_id, company_id) REFERENCES organization_plant (id, company_id);
            """,
            """
            ALTER TABLE security_roleassignment
                DROP CONSTRAINT security_assignment_plant_same_company_fk;
            """,
        ),
    ]
