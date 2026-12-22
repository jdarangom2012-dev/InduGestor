"""Un tipo de equipo con referencias no se elimina, aunque se intente sin pasar por la API.

Las llaves foráneas ya impiden borrar un tipo con equipos o capacidades, pero el snapshot de una
versión publicada lo nombra dentro de un JSON. El disparador revisa las tres cosas.
"""

from django.db import migrations

FORWARD = """
CREATE FUNCTION assets_type_delete_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM assets_equipment WHERE equipment_type_id = OLD.id)
       OR EXISTS (SELECT 1 FROM assets_equipmenttypecapability WHERE equipment_type_id = OLD.id)
       OR EXISTS (
            SELECT 1
              FROM assets_plantconfigurationversion v
              JOIN organization_plant p ON p.id = v.plant_id
             WHERE p.company_id = OLD.company_id
               AND v.snapshot -> 'equipment_types'
                   @> jsonb_build_array(jsonb_build_object('id', OLD.id::text))
       ) THEN
        RAISE EXCEPTION 'El tipo de equipo tiene referencias.'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'ast_type_has_references';
    END IF;
    RETURN OLD;
END;
$$;
CREATE TRIGGER ast_type_delete_guard BEFORE DELETE ON assets_equipmenttype
    FOR EACH ROW EXECUTE FUNCTION assets_type_delete_guard();
"""

BACKWARD = """
DROP TRIGGER ast_type_delete_guard ON assets_equipmenttype;
DROP FUNCTION assets_type_delete_guard();
"""


class Migration(migrations.Migration):
    dependencies = [("assets", "0004_limits_in_base_unit")]

    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
