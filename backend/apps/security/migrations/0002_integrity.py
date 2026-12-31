"""La planta de una asignación pertenece a la empresa de la asignación."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("security", "0001_initial"), ("organization", "0002_integrity")]

    operations = [
        migrations.RunSQL(
            [
                """
                ALTER TABLE security_roleassignment
                    ADD CONSTRAINT security_assignment_plant_same_company_fk
                    FOREIGN KEY (plant_id, company_id)
                    REFERENCES organization_plant (id, company_id)
                """
            ],
            [
                (
                    "ALTER TABLE security_roleassignment"
                    " DROP CONSTRAINT security_assignment_plant_same_company_fk"
                )
            ],
        )
    ]
