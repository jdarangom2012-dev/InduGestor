"""Roles del sistema y sus permisos iniciales.

- Estructura: todos la consultan. El administrador corporativo administra empresa y plantas; el de
  planta, su planta.
- Seguridad (matriz en docs/claude/SPRINT-02-ENTREGA.md): el administrador corporativo gestiona
  usuarios, roles, sesiones y auditoría; el de planta, usuarios, sesiones y consulta de auditoría; el
  auditor consulta y exporta la auditoría.

Los demás permisos de cada módulo se asignan con los comandos ``seed_*_roles``.
"""

import uuid

from django.contrib.auth.management import create_permissions
from django.contrib.contenttypes.management import create_contenttypes
from django.db import migrations

CORPORATE = "Administrador corporativo"
PLANT = "Administrador de planta"
SYSTEM = {
    # grupo: (código, descripción)
    CORPORATE: (
        "corporate-admin",
        "Administra la estructura, los usuarios, los roles y la auditoría de su empresa.",
    ),
    PLANT: ("plant-admin", "Administra su planta y los usuarios con asignaciones en ella."),
    "Administrador": ("admin", "Rol base del Sprint 00 (solo lectura de la estructura)."),
    "Supervisor": ("supervisor", "Supervisión de producción (solo lectura de la estructura)."),
    "Operario": ("operator", "Operación de planta (solo lectura de la estructura)."),
    "Calidad": ("quality", "Calidad (solo lectura de la estructura)."),
    "Auditor": ("auditor", "Consulta y exporta la auditoría de su empresa."),
}
VIEW = [
    f"organization.view_{name}"
    for name in ("company", "site", "plant", "area", "productionline", "shift")
]
EXTRA = {
    CORPORATE: [
        "organization.manage_company",
        "organization.manage_plant",
        "organization.deactivate_structure",
        "security.manage_users",
        "security.manage_roles",
        "security.view_audit",
        "security.export_audit",
        "security.revoke_sessions",
    ],
    PLANT: [
        "organization.manage_plant",
        "organization.deactivate_structure",
        "security.manage_users",
        "security.view_audit",
        "security.revoke_sessions",
    ],
    "Auditor": ["security.view_audit", "security.export_audit"],
}


def forward(apps, schema_editor):
    # Los permisos se crean normalmente después de migrar; aquí se necesitan ya.
    for label in ("organization", "security"):
        app_config = apps.get_app_config(label)
        app_config.models_module = True
        create_contenttypes(app_config, apps=apps, verbosity=0)
        create_permissions(app_config, apps=apps, verbosity=0)
        app_config.models_module = None
    group_model = apps.get_model("auth", "Group")
    role_model = apps.get_model("security", "Role")
    permission_model = apps.get_model("auth", "Permission")
    for name, (code, description) in SYSTEM.items():
        group, _ = group_model.objects.get_or_create(name=name)
        role_model.objects.get_or_create(
            group=group,
            defaults={
                "id": uuid.uuid4(),
                "code": code,
                "description": description,
                "system_role": True,
            },
        )
        for permission in [*VIEW, *EXTRA.get(name, [])]:
            app_label, codename = permission.split(".")
            group.permissions.add(
                permission_model.objects.get(content_type__app_label=app_label, codename=codename)
            )


class Migration(migrations.Migration):
    dependencies = [
        ("security", "0002_integrity"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
