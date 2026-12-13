"""Auditoría ampliada (Sprint 02): identificador público, resultado, correlación consultable,
cambios redactados y acciones de identidad y seguridad. Los eventos existentes se conservan: se
les asigna un ``public_id``, ``outcome`` según su acción o resultado y ``correlation_id``
copiado de sus detalles (los detalles no se modifican).
"""

import uuid

from django.conf import settings
from django.db import migrations, models

# gen_random_uuid() es nativo desde PostgreSQL 13. Se usa SQL para no cargar cada evento.
BACKFILL = """
UPDATE audit_auditevent SET
    public_id = gen_random_uuid(),
    correlation_id = LEFT(COALESCE(details->>'correlation_id', ''), 64),
    outcome = CASE
        WHEN action IN ('auth.login_failed', 'auth.login_locked') THEN 'failure'
        WHEN action = 'organization.denied' OR details->>'result' = 'denied' THEN 'denied'
        ELSE 'success'
    END
WHERE public_id IS NULL;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("audit", "0002_organization_events"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="auditevent",
            name="changes",
            field=models.JSONField(blank=True, default=dict, verbose_name="cambios"),
        ),
        migrations.AddField(
            model_name="auditevent",
            name="correlation_id",
            field=models.CharField(blank=True, max_length=64, verbose_name="id de correlación"),
        ),
        migrations.AddField(
            model_name="auditevent",
            name="outcome",
            field=models.CharField(
                choices=[("success", "Éxito"), ("denied", "Rechazado"), ("failure", "Fallido")],
                default="success",
                max_length=10,
                verbose_name="resultado",
            ),
        ),
        migrations.AddField(
            model_name="auditevent",
            name="public_id",
            field=models.UUIDField(editable=False, null=True, verbose_name="identificador público"),
        ),
        migrations.RunSQL(BACKFILL, migrations.RunSQL.noop),
        migrations.AlterField(
            model_name="auditevent",
            name="public_id",
            field=models.UUIDField(
                default=uuid.uuid4,
                editable=False,
                unique=True,
                verbose_name="identificador público",
            ),
        ),
        migrations.AlterField(
            model_name="auditevent",
            name="action",
            field=models.CharField(
                choices=[
                    ("auth.login", "Inicio de sesión"),
                    ("auth.login_failed", "Intento de inicio de sesión fallido"),
                    ("auth.login_locked", "Cuenta bloqueada temporalmente"),
                    ("auth.logout", "Cierre de sesión"),
                    ("auth.password_changed", "Cambio de contraseña"),
                    ("auth.password_reset_requested", "Solicitud de recuperación"),
                    ("auth.password_reset_done", "Contraseña restablecida"),
                    ("organization.created", "Creación de maestro organizacional"),
                    ("organization.updated", "Modificación de maestro organizacional"),
                    ("organization.activated", "Activación de maestro organizacional"),
                    ("organization.deactivated", "Desactivación de maestro organizacional"),
                    ("organization.deleted", "Eliminación de maestro organizacional sin uso"),
                    ("organization.denied", "Operación organizacional rechazada"),
                    ("organization.context_changed", "Cambio de contexto organizacional"),
                    ("organization.access_granted", "Acceso organizacional otorgado"),
                    ("organization.access_revoked", "Acceso organizacional retirado"),
                    ("auth.logout_failed", "Cierre de sesión rechazado"),
                    ("auth.session_refreshed", "Sesión renovada"),
                    ("auth.password_change_failed", "Cambio de contraseña rechazado"),
                    ("auth.password_reset_failed", "Restablecimiento rechazado"),
                    ("auth.invitation_accepted", "Invitación aceptada"),
                    ("auth.invitation_failed", "Activación de invitación rechazada"),
                    ("auth.profile_updated", "Perfil propio modificado"),
                    ("security.session_revoked", "Sesión revocada"),
                    ("security.user_invited", "Usuario invitado"),
                    ("security.user_updated", "Usuario modificado"),
                    ("security.user_blocked", "Usuario bloqueado"),
                    ("security.user_unblocked", "Usuario desbloqueado"),
                    ("security.role_created", "Rol creado"),
                    ("security.role_updated", "Rol modificado"),
                    ("security.role_deleted", "Rol eliminado"),
                    ("security.role_permissions_changed", "Permisos de rol cambiados"),
                    ("security.assignment_created", "Rol asignado"),
                    ("security.assignment_updated", "Asignación de rol modificada"),
                    ("security.assignment_revoked", "Asignación de rol retirada"),
                    ("audit.viewed", "Consulta de auditoría"),
                    ("audit.exported", "Exportación de auditoría"),
                ],
                db_index=True,
                max_length=64,
                verbose_name="acción",
            ),
        ),
        migrations.AddIndex(
            model_name="auditevent",
            index=models.Index(fields=["correlation_id"], name="audit_correlation_idx"),
        ),
        migrations.AddIndex(
            model_name="auditevent",
            index=models.Index(fields=["action", "created_at"], name="audit_action_idx"),
        ),
        migrations.AddIndex(
            model_name="auditevent",
            index=models.Index(fields=["actor", "created_at"], name="audit_actor_idx"),
        ),
        migrations.AddConstraint(
            model_name="auditevent",
            constraint=models.CheckConstraint(
                condition=models.Q(("outcome__in", ["success", "denied", "failure"])),
                name="audit_outcome_valid",
            ),
        ),
    ]
