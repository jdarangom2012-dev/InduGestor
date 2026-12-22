"""Los límites de una capacidad con dimensión se expresan en la unidad base de esa dimensión.

Antes se comparaba el número tal como se escribió: con un máximo de 3000 (rpm), 50,01 rps
(3000,6 rpm) se aceptaba. Ahora el valor se convierte antes de comparar, con la fórmula del
catálogo: ``base = valor * factor + offset``. Sin dimensión, la comparación no cambia.

El valor convertido se redondea a 9 decimales: el factor de °F está redondeado y, sin esto,
212 °F superaría un máximo de 100 °C por 1e-10. Un valor en la unidad base no se redondea.
"""

from django.db import migrations

FORWARD = """
CREATE OR REPLACE FUNCTION assets_capability_value_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    def assets_equipmenttypecapability%ROWTYPE;
    unit catalog_unitofmeasure%ROWTYPE;
    base numeric := NEW.value_number;
    violation text;
BEGIN
    SELECT * INTO def FROM assets_equipmenttypecapability
     WHERE id = NEW.definition_id FOR SHARE;
    IF NOT FOUND THEN
        RETURN NEW;  -- La FK informa el error.
    END IF;
    IF NEW.uom_id IS NOT NULL THEN
        SELECT * INTO unit FROM catalog_unitofmeasure WHERE id = NEW.uom_id FOR SHARE;
        IF NOT unit.is_base THEN
            base := round(NEW.value_number * unit.factor + unit."offset", 9);
        END IF;
    END IF;
    IF TG_OP = 'INSERT' AND NOT def.is_active THEN
        violation := 'ast_val_definition_active';
    ELSIF (def.data_type IN ('decimal', 'integer')) <> (NEW.value_number IS NOT NULL)
       OR (def.data_type = 'boolean') <> (NEW.value_boolean IS NOT NULL)
       OR (def.data_type = 'text') <> (NEW.value_text IS NOT NULL)
       OR (def.data_type = 'integer' AND NEW.value_number <> trunc(NEW.value_number)) THEN
        violation := 'ast_val_data_type';
    ELSIF (def.unit_dimension_id IS NULL) <> (NEW.uom_id IS NULL)
       OR unit.dimension_id <> def.unit_dimension_id THEN
        violation := 'ast_val_unit_dimension';
    ELSIF NOT unit.is_active AND (TG_OP = 'INSERT' OR NEW.uom_id IS DISTINCT FROM OLD.uom_id) THEN
        violation := 'ast_val_unit_active';
    ELSIF base < def.minimum_value OR base > def.maximum_value THEN
        violation := 'ast_val_range';
    END IF;
    IF violation IS NOT NULL THEN
        RAISE EXCEPTION 'El valor no cumple la definición de la capacidad (%).', violation
            USING ERRCODE = 'check_violation', CONSTRAINT = violation;
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION assets_capability_definition_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF (NEW.data_type <> OLD.data_type
        OR NEW.unit_dimension_id IS DISTINCT FROM OLD.unit_dimension_id)
       AND EXISTS (SELECT 1 FROM assets_equipmentcapabilityvalue WHERE definition_id = NEW.id) THEN
        RAISE EXCEPTION 'La capacidad ya tiene valores registrados.'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'ast_cap_in_use';
    END IF;
    IF EXISTS (
        SELECT 1
          FROM assets_equipmentcapabilityvalue v
          LEFT JOIN catalog_unitofmeasure u ON u.id = v.uom_id
         CROSS JOIN LATERAL (
            SELECT CASE WHEN u.id IS NULL OR u.is_base THEN v.value_number
                        ELSE round(v.value_number * u.factor + u."offset", 9) END AS base
         ) b
         WHERE v.definition_id = NEW.id
           AND (b.base < NEW.minimum_value OR b.base > NEW.maximum_value)
    ) THEN
        RAISE EXCEPTION 'Hay valores registrados fuera de los límites nuevos.'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'ast_cap_range_in_use';
    END IF;
    RETURN NEW;
END;
$$;
"""

# Las dos funciones tal como las creó ``0002_integrity``; los disparadores no cambian.
BACKWARD = """
CREATE OR REPLACE FUNCTION assets_capability_value_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    def assets_equipmenttypecapability%ROWTYPE;
    unit_dim uuid;
    unit_active boolean;
    violation text;
BEGIN
    SELECT * INTO def FROM assets_equipmenttypecapability
     WHERE id = NEW.definition_id FOR SHARE;
    IF NOT FOUND THEN
        RETURN NEW;  -- La FK informa el error.
    END IF;
    IF TG_OP = 'INSERT' AND NOT def.is_active THEN
        violation := 'ast_val_definition_active';
    ELSIF (def.data_type IN ('decimal', 'integer')) <> (NEW.value_number IS NOT NULL)
       OR (def.data_type = 'boolean') <> (NEW.value_boolean IS NOT NULL)
       OR (def.data_type = 'text') <> (NEW.value_text IS NOT NULL)
       OR (def.data_type = 'integer' AND NEW.value_number <> trunc(NEW.value_number)) THEN
        violation := 'ast_val_data_type';
    ELSIF NEW.value_number < def.minimum_value OR NEW.value_number > def.maximum_value THEN
        violation := 'ast_val_range';
    ELSIF (def.unit_dimension_id IS NULL) <> (NEW.uom_id IS NULL) THEN
        violation := 'ast_val_unit_dimension';
    ELSIF NEW.uom_id IS NOT NULL THEN
        SELECT dimension_id, is_active INTO unit_dim, unit_active
          FROM catalog_unitofmeasure WHERE id = NEW.uom_id FOR SHARE;
        IF unit_dim <> def.unit_dimension_id THEN
            violation := 'ast_val_unit_dimension';
        ELSIF NOT unit_active AND (TG_OP = 'INSERT' OR NEW.uom_id IS DISTINCT FROM OLD.uom_id) THEN
            violation := 'ast_val_unit_active';
        END IF;
    END IF;
    IF violation IS NOT NULL THEN
        RAISE EXCEPTION 'El valor no cumple la definición de la capacidad (%).', violation
            USING ERRCODE = 'check_violation', CONSTRAINT = violation;
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION assets_capability_definition_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF (NEW.data_type <> OLD.data_type
        OR NEW.unit_dimension_id IS DISTINCT FROM OLD.unit_dimension_id)
       AND EXISTS (SELECT 1 FROM assets_equipmentcapabilityvalue WHERE definition_id = NEW.id) THEN
        RAISE EXCEPTION 'La capacidad ya tiene valores registrados.'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'ast_cap_in_use';
    END IF;
    IF EXISTS (SELECT 1 FROM assets_equipmentcapabilityvalue
                WHERE definition_id = NEW.id
                  AND (value_number < NEW.minimum_value OR value_number > NEW.maximum_value)) THEN
        RAISE EXCEPTION 'Hay valores registrados fuera de los límites nuevos.'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'ast_cap_range_in_use';
    END IF;
    RETURN NEW;
END;
$$;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("assets", "0003_initial_states"),
        ("catalog", "0004_code_charset"),
    ]

    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
