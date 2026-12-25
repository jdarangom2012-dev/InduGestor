"""Rol del sistema «Analista de producción» (decisión 8 del Sprint 10).

Consulta paros y OEE y recalcula snapshots con motivo (``oee.recalculate``). Los permisos se
asignan con ``seed_oee_roles``. La reversión elimina el rol solo si nadie lo tiene asignado.
"""

import uuid

from django.db import migrations

NAME = "Analista de producción"
CODE = "production-analyst"
DESCRIPTION = (
    "Analiza paros y OEE de su empresa o planta y recalcula snapshots con motivo para "
    "reproducir el cálculo de un periodo."
)


def forward(apps, schema_editor):
    group_model = apps.get_model("auth", "Group")
    role_model = apps.get_model("security", "Role")
    group, _ = group_model.objects.get_or_create(name=NAME)
    role_model.objects.get_or_create(
        group=group,
        defaults={
            "id": uuid.uuid4(),
            "code": CODE,
            "description": DESCRIPTION,
            "system_role": True,
        },
    )


def backward(apps, schema_editor):
    role_model = apps.get_model("security", "Role")
    assignment_model = apps.get_model("security", "RoleAssignment")
    role = role_model.objects.filter(code=CODE).select_related("group").first()
    if role is None or assignment_model.objects.filter(role=role).exists():
        return
    group = role.group
    role.delete()
    group.delete()


class Migration(migrations.Migration):
    dependencies = [
        ("oee", "0002_integrity"),
        ("security", "0002_system_roles"),
    ]

    operations = [migrations.RunPython(forward, backward)]
