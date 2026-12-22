"""Una capacidad solo se elimina si su tipo nunca se usó, aunque se intente sin pasar por la API.

Eliminar un tipo sin uso borra antes sus capacidades, una a una y de forma explícita. Este
disparador impide borrar una definición con valores, de un tipo con equipos o publicada en una
versión. No hay cascada.
"""

from django.db import migrations

FORWARD = """
CREATE FUNCTION assets_capability_delete_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM assets_equipmentcapabilityvalue WHERE definition_id = OLD.id)
       OR EXISTS (SELECT 1 FROM assets_equipment WHERE equipment_type_id = OLD.equipment_type_id)
       OR EXISTS (
            SELECT 1
              FROM assets_equipmenttype t
              JOIN organization_plant p ON p.company_id = t.company_id
              JOIN assets_plantconfigurationversion v ON v.plant_id = p.id
             WHERE t.id = OLD.equipment_type_id
               AND v.snapshot -> 'equipment_types'
                   @> jsonb_build_array(jsonb_build_object('id', t.id::text))
       ) THEN
        RAISE EXCEPTION 'La capacidad tiene referencias.'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'ast_cap_has_references';
    END IF;
    RETURN OLD;
END;
$$;
CREATE TRIGGER ast_cap_delete_guard BEFORE DELETE ON assets_equipmenttypecapability
    FOR EACH ROW EXECUTE FUNCTION assets_capability_delete_guard();
"""

BACKWARD = """
DROP TRIGGER ast_cap_delete_guard ON assets_equipmenttypecapability;
DROP FUNCTION assets_capability_delete_guard();
"""


class Migration(migrations.Migration):
    dependencies = [("assets", "0005_type_delete_guard")]

    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
