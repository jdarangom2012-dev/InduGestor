"""Roles del sistema sobre los grupos existentes y conversión de los accesos del Sprint 01.

1. Cada grupo existente recibe su ``Role`` (código estable). Los grupos creados por migraciones
   anteriores son roles del sistema. Se agrega el rol del sistema «Auditor».
2. Permisos de seguridad por rol (ver docs/claude/SPRINT-02-ENTREGA.md, matriz):
   - Administrador corporativo: usuarios, roles, auditoría (consulta y exportación), sesiones.
   - Administrador de planta: usuarios, auditoría (consulta) y sesiones, dentro de su planta.
   - Auditor: consulta de la estructura y auditoría (consulta y exportación).
3. Cada ``OrganizationAccess`` se convierte en una asignación por cada rol que tenía el usuario
   (mismo alcance, vigente desde la fecha del acceso, sin vencimiento, ``created_by`` = quien lo
   otorgó). Un acceso de un usuario sin grupo no otorgaba permisos, pero se conserva íntegro con
   el rol del sistema «Acceso sin rol (Sprint 01)», que no tiene permisos.
4. La reversión reconstruye exactamente un acceso por (usuario, empresa, planta) con su fecha y
   quién lo otorgó, y elimina los roles, el grupo «Auditor» y el grupo de accesos sin rol.
"""

import uuid

from django.contrib.auth.management import create_permissions
from django.contrib.contenttypes.management import create_contenttypes
from django.db import migrations

SYSTEM = {
    # grupo: (código, descripción)
    "Administrador corporativo": (
        "corporate-admin",
        "Administra la estructura, los usuarios, los roles y la auditoría de su empresa.",
    ),
    "Administrador de planta": (
        "plant-admin",
        "Administra su planta y los usuarios con asignaciones en ella.",
    ),
    "Administrador": ("admin", "Rol base del Sprint 00 (solo lectura de la estructura)."),
    "Supervisor": ("supervisor", "Supervisión de producción (solo lectura de la estructura)."),
    "Operario": ("operator", "Operación de planta (solo lectura de la estructura)."),
    "Calidad": ("quality", "Calidad (solo lectura de la estructura)."),
    "Auditor": ("auditor", "Consulta y exporta la auditoría de su empresa."),
}
LEGACY_GROUP = "Acceso sin rol (Sprint 01)"
LEGACY_CODE = "legacy-access"
VIEW = [
    "organization.view_company",
    "organization.view_site",
    "organization.view_plant",
    "organization.view_area",
    "organization.view_productionline",
    "organization.view_shift",
]
SECURITY_PERMS = {
    "Administrador corporativo": [
        "security.manage_users",
        "security.manage_roles",
        "security.view_audit",
        "security.export_audit",
        "security.revoke_sessions",
    ],
    "Administrador de planta": [
        "security.manage_users",
        "security.view_audit",
        "security.revoke_sessions",
    ],
    "Auditor": [*VIEW, "security.view_audit", "security.export_audit"],
}


def _perm(apps, label):
    app_label, codename = label.split(".")
    return apps.get_model("auth", "Permission").objects.get(
        content_type__app_label=app_label, codename=codename
    )


def _code_for(name, taken):
    base = "".join(c if c.isalnum() else "-" for c in name.lower()).strip("-")[:32] or "rol"
    code, n = base, 2
    while code in taken:
        code, n = f"{base}-{n}", n + 1
    taken.add(code)
    return code


def forward(apps, schema_editor):
    # Los permisos se crean normalmente después de migrar; aquí se necesitan ya.
    app_config = apps.get_app_config("security")
    app_config.models_module = True
    create_contenttypes(app_config, apps=apps, verbosity=0)
    create_permissions(app_config, apps=apps, verbosity=0)
    app_config.models_module = None
    group_model = apps.get_model("auth", "Group")
    role_model = apps.get_model("security", "Role")
    assignment_model = apps.get_model("security", "RoleAssignment")
    access_model = apps.get_model("organization", "OrganizationAccess")

    group_model.objects.get_or_create(name="Auditor")
    taken = {code for code, _ in SYSTEM.values()}
    for group in group_model.objects.order_by("name"):
        if group.name in SYSTEM:
            code, description = SYSTEM[group.name]
            system = True
        else:
            code, description, system = _code_for(group.name, taken), "", False
        role_model.objects.get_or_create(
            group=group,
            defaults={
                "id": uuid.uuid4(),
                "code": code,
                "description": description,
                "system_role": system,
            },
        )
    for name, perms in SECURITY_PERMS.items():
        group_model.objects.get(name=name).permissions.add(*[_perm(apps, p) for p in perms])

    legacy = None
    for access in access_model.objects.select_related("user").order_by("pk"):
        roles = list(role_model.objects.filter(group__user=access.user))
        if not roles:
            if legacy is None:
                group, _ = group_model.objects.get_or_create(name=LEGACY_GROUP)
                legacy, _ = role_model.objects.get_or_create(
                    group=group,
                    defaults={
                        "id": uuid.uuid4(),
                        "code": LEGACY_CODE,
                        "description": "Conserva accesos del Sprint 01 sin rol. No otorga permisos.",
                        "system_role": True,
                    },
                )
            roles = [legacy]
        for role in roles:
            assignment_model.objects.get_or_create(
                user_id=access.user_id,
                role=role,
                company_id=access.company_id,
                plant_id=access.plant_id,
                status="active",
                defaults={
                    "id": uuid.uuid4(),
                    "scope_type": "plant" if access.plant_id else "company",
                    "valid_from": access.created_at,
                    "created_by_id": access.granted_by_id,
                },
            )


def backward(apps, schema_editor):
    access_model = apps.get_model("organization", "OrganizationAccess")
    assignment_model = apps.get_model("security", "RoleAssignment")
    seen = set()
    for row in assignment_model.objects.filter(status="active").order_by("valid_from", "pk"):
        key = (row.user_id, row.company_id, row.plant_id)
        if key in seen:
            continue
        seen.add(key)
        access, created = access_model.objects.get_or_create(
            user_id=row.user_id,
            company_id=row.company_id,
            plant_id=row.plant_id,
            defaults={"granted_by_id": row.created_by_id},
        )
        if created:
            # created_at es auto_now_add: se restaura la fecha original del acceso.
            access_model.objects.filter(pk=access.pk).update(created_at=row.valid_from)
    assignment_model.objects.all().delete()
    apps.get_model("security", "Role").objects.all().delete()
    group_model = apps.get_model("auth", "Group")
    group_model.objects.filter(name__in=["Auditor", LEGACY_GROUP], user__isnull=True).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("security", "0001_initial"),
        ("organization", "0004_access_company_integrity"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [migrations.RunPython(forward, backward)]
