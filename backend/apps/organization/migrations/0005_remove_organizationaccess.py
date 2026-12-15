"""Retira ``OrganizationAccess``: su alcance ya vive en ``security.RoleAssignment``.

Los datos se convierten antes, en ``security.0002_system_roles`` (una asignación por cada
acceso y cada rol del usuario). Mantener las dos tablas duplicaría el alcance.
"""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("organization", "0004_access_company_integrity"),
        ("security", "0002_system_roles"),
    ]

    operations = [
        # Se retira explícitamente para que la migración sea reversible (0004 la elimina al
        # revertirse).
        migrations.RunSQL(
            "ALTER TABLE organization_organizationaccess "
            "DROP CONSTRAINT org_access_plant_same_company_fk;",
            "ALTER TABLE organization_organizationaccess "
            "ADD CONSTRAINT org_access_plant_same_company_fk "
            "FOREIGN KEY (plant_id, company_id) REFERENCES organization_plant (id, company_id);",
        ),
        migrations.RemoveConstraint(
            model_name="organizationaccess",
            name="org_access_company_uniq",
        ),
        migrations.RemoveConstraint(
            model_name="organizationaccess",
            name="org_access_plant_uniq",
        ),
        migrations.DeleteModel(
            name="OrganizationAccess",
        ),
    ]
