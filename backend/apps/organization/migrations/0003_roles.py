"""Permisos de la estructura organizacional por rol.

- Administrador corporativo: lectura, administración de empresas y plantas, y cambios de estado.
- Administrador de planta: lectura, administración de su planta y cambios de estado.
- Roles existentes (Administrador, Supervisor, Operario, Calidad): solo lectura.

Crear empresas (``add_company``) queda reservado al superusuario hasta que el orquestador
defina el rol responsable. El alcance (qué empresas o plantas) se asigna con OrganizationAccess.
"""

from django.contrib.auth.management import create_permissions
from django.contrib.contenttypes.management import create_contenttypes
from django.db import migrations

VIEW = [
    "view_company",
    "view_site",
    "view_plant",
    "view_area",
    "view_productionline",
    "view_shift",
]
CORPORATE = "Administrador corporativo"
PLANT = "Administrador de planta"
ROLES = {
    CORPORATE: [*VIEW, "manage_company", "manage_plant", "deactivate_structure"],
    PLANT: [*VIEW, "manage_plant", "deactivate_structure"],
    "Administrador": VIEW,
    "Supervisor": VIEW,
    "Operario": VIEW,
    "Calidad": VIEW,
}


def assign(apps, schema_editor):
    # Los permisos se crean normalmente después de migrar; aquí se necesitan ya.
    app_config = apps.get_app_config("organization")
    app_config.models_module = True
    create_contenttypes(app_config, apps=apps, verbosity=0)
    create_permissions(app_config, apps=apps, verbosity=0)
    app_config.models_module = None
    group_model = apps.get_model("auth", "Group")
    permission_model = apps.get_model("auth", "Permission")
    for name, codenames in ROLES.items():
        group, _ = group_model.objects.get_or_create(name=name)
        perms = permission_model.objects.filter(
            content_type__app_label="organization", codename__in=codenames
        )
        group.permissions.add(*perms)


def unassign(apps, schema_editor):
    group_model = apps.get_model("auth", "Group")
    permission_model = apps.get_model("auth", "Permission")
    perms = permission_model.objects.filter(content_type__app_label="organization")
    for group in group_model.objects.filter(name__in=list(ROLES)):
        group.permissions.remove(*perms)
    group_model.objects.filter(name__in=[CORPORATE, PLANT], user__isnull=True).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("organization", "0002_composite_keys"),
        ("accounts", "0002_roles"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [migrations.RunPython(assign, unassign)]
