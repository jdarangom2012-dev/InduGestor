"""Claves foráneas compuestas que PostgreSQL hace cumplir:

- El área superior pertenece a la misma planta que el área hija.
- La línea pertenece a la misma planta que su área (``plant`` es una copia verificada).

Ambas apuntan a la restricción única (id, plant_id) de ``organization_area``.
"""

from django.db import migrations

FORWARD = """
ALTER TABLE organization_area
    ADD CONSTRAINT org_area_parent_same_plant_fk
    FOREIGN KEY (parent_id, plant_id) REFERENCES organization_area (id, plant_id)
    DEFERRABLE INITIALLY DEFERRED;
ALTER TABLE organization_productionline
    ADD CONSTRAINT org_line_area_same_plant_fk
    FOREIGN KEY (area_id, plant_id) REFERENCES organization_area (id, plant_id)
    DEFERRABLE INITIALLY DEFERRED;
"""

BACKWARD = """
ALTER TABLE organization_productionline DROP CONSTRAINT org_line_area_same_plant_fk;
ALTER TABLE organization_area DROP CONSTRAINT org_area_parent_same_plant_fk;
"""


class Migration(migrations.Migration):
    dependencies = [("organization", "0001_initial")]

    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
