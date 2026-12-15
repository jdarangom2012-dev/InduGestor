"""Identidad del usuario (Sprint 02).

- ``public_id``: UUID aleatorio para las API nuevas. El PK entero no cambia.
- Estado operativo (invitado, activo, bloqueado), idioma, zona horaria, fechas de invitación y
  activación, y datos del bloqueo administrativo.
- Usuario y correo normalizados (minúsculas) y únicos sin distinguir mayúsculas en PostgreSQL.
  Si dos usuarios existentes chocan al normalizar, la migración se detiene y los nombra: hay
  que resolverlo a mano (no se fusionan cuentas automáticamente).
- Un usuario inactivo (``is_active=False``) pasa a bloqueado con un motivo explícito.
"""

import unicodedata
import uuid

import django.db.models.deletion
import django.db.models.functions.text
from django.conf import settings
from django.db import migrations, models
from django.utils import timezone

import apps.common.validators


def backfill_public_id(apps, schema_editor):
    user_model = apps.get_model("accounts", "User")
    for user in user_model.objects.filter(public_id__isnull=True).only("pk").iterator():
        user_model.objects.filter(pk=user.pk).update(public_id=uuid.uuid4())


def normalize_users(apps, schema_editor):
    user_model = apps.get_model("accounts", "User")
    seen_username: dict[str, str] = {}
    seen_email: dict[str, str] = {}
    collisions = []
    users = list(user_model.objects.order_by("pk"))
    for user in users:
        username = unicodedata.normalize("NFKC", user.username).strip().lower()
        email = (user.email or "").strip().lower()
        if username in seen_username:
            collisions.append(f"usuario '{username}': {seen_username[username]} y {user.username}")
        if email and email in seen_email:
            collisions.append(f"correo '{email}': {seen_email[email]} y {user.username}")
        seen_username[username] = user.username
        if email:
            seen_email[email] = user.username
    if collisions:
        raise RuntimeError(
            "No se puede normalizar usuarios y correos sin distinguir mayúsculas; resuelve "
            "estos duplicados y vuelve a migrar: " + "; ".join(collisions)
        )
    now = timezone.now()
    for user in users:
        user.username = unicodedata.normalize("NFKC", user.username).strip().lower()
        user.email = (user.email or "").strip().lower()
        if user.is_active:
            user.status = "active"
            user.activated_at = user.date_joined
        else:
            user.status = "blocked"
            user.blocked_at = now
            user.block_reason = "Cuenta inactiva antes de la migración de identidad."
        user.save(
            update_fields=[
                "username",
                "email",
                "status",
                "activated_at",
                "blocked_at",
                "block_reason",
            ]
        )


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0002_roles"),
        ("auth", "0012_alter_user_first_name_max_length"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="activated_at",
            field=models.DateTimeField(blank=True, null=True, verbose_name="activado el"),
        ),
        migrations.AddField(
            model_name="user",
            name="block_reason",
            field=models.CharField(blank=True, max_length=500, verbose_name="motivo del bloqueo"),
        ),
        migrations.AddField(
            model_name="user",
            name="blocked_at",
            field=models.DateTimeField(blank=True, null=True, verbose_name="bloqueado el"),
        ),
        migrations.AddField(
            model_name="user",
            name="blocked_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
                verbose_name="bloqueado por",
            ),
        ),
        migrations.AddField(
            model_name="user",
            name="invited_at",
            field=models.DateTimeField(blank=True, null=True, verbose_name="invitado el"),
        ),
        migrations.AddField(
            model_name="user",
            name="invited_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
                verbose_name="invitado por",
            ),
        ),
        migrations.AddField(
            model_name="user",
            name="preferred_language",
            field=models.CharField(
                choices=[("es", "Español"), ("en", "English")],
                default="es",
                max_length=5,
                verbose_name="idioma preferido",
            ),
        ),
        migrations.AddField(
            model_name="user",
            name="public_id",
            field=models.UUIDField(editable=False, null=True, verbose_name="identificador público"),
        ),
        migrations.RunPython(backfill_public_id, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="user",
            name="public_id",
            field=models.UUIDField(
                default=uuid.uuid4,
                editable=False,
                unique=True,
                verbose_name="identificador público",
            ),
        ),
        migrations.AddField(
            model_name="user",
            name="status",
            field=models.CharField(
                choices=[("invited", "Invitado"), ("active", "Activo"), ("blocked", "Bloqueado")],
                db_index=True,
                default="active",
                max_length=10,
                verbose_name="estado",
            ),
        ),
        migrations.AddField(
            model_name="user",
            name="timezone",
            field=models.CharField(
                default="America/Bogota",
                max_length=64,
                validators=[apps.common.validators.validate_timezone],
                verbose_name="zona horaria",
            ),
        ),
        migrations.AlterField(
            model_name="user",
            name="full_name",
            field=models.CharField(
                blank=True,
                help_text="Se compone de nombres y apellidos; se conserva por compatibilidad.",
                max_length=150,
                verbose_name="nombre completo",
            ),
        ),
        migrations.RunPython(normalize_users, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="user",
            constraint=models.UniqueConstraint(
                django.db.models.functions.text.Lower("email"), name="accounts_user_email_ci_uniq"
            ),
        ),
        migrations.AddConstraint(
            model_name="user",
            constraint=models.UniqueConstraint(
                django.db.models.functions.text.Lower("username"),
                name="accounts_user_username_ci_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="user",
            constraint=models.CheckConstraint(
                condition=models.Q(("status__in", ["invited", "active", "blocked"])),
                name="accounts_user_status_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="user",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("is_active", True), ("status", "active")),
                    models.Q(models.Q(("status", "active"), _negated=True), ("is_active", False)),
                    _connector="OR",
                ),
                name="accounts_user_active_matches_status",
            ),
        ),
        migrations.AddConstraint(
            model_name="user",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("status", "blocked"), _negated=True),
                    models.Q(
                        ("blocked_at__isnull", False), models.Q(("block_reason", ""), _negated=True)
                    ),
                    _connector="OR",
                ),
                name="accounts_user_block_has_reason",
            ),
        ),
    ]
