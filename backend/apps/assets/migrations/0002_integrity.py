"""Integridad de recursos industriales que solo PostgreSQL puede garantizar.

1. FK compuestas: empresa, planta, área, línea, tipo, nodo, dispositivo y equipo coherentes.
2. Árbol de equipos sin ciclos y con 10 niveles como máximo, con bloqueo por planta para que
   dos movimientos concurrentes no formen un ciclo entre ambos.
3. ``retired`` es definitivo en equipos, nodos y dispositivos.
4. Un equipo nuevo o activo exige un tipo activo, y un tipo con equipos activos no se desactiva.
5. Valores de capacidad: columna según el tipo de dato, dimensión de la unidad y límites.
6. La señal usa un dispositivo asociado a su equipo; la asociación en uso no se retira.
7. Mapeos solo en señales de estado y con valores canónicos del tipo de dato.
8. Versiones publicadas: consecutivas, sin borrado y sin más cambio que quedar reemplazadas.

Los disparadores bloquean la fila de la que dependen (``FOR SHARE`` o ``FOR NO KEY UPDATE``):
la regla se cumple también con transacciones concurrentes y con SQL directo.
"""

from django.db import migrations

MAX_DEPTH = 10

# (tabla, restricción, columnas, tabla destino, columnas destino)
KEYS = [
    (
        "equipment",
        "ast_eq_plant_company_fk",
        "plant_id, company_id",
        "organization_plant",
        "id, company_id",
    ),
    (
        "equipment",
        "ast_eq_type_company_fk",
        "equipment_type_id, company_id",
        "assets_equipmenttype",
        "id, company_id",
    ),
    ("equipment", "ast_eq_area_plant_fk", "area_id, plant_id", "organization_area", "id, plant_id"),
    (
        "equipment",
        "ast_eq_line_area_fk",
        "line_id, area_id",
        "organization_productionline",
        "id, area_id",
    ),
    (
        "equipment",
        "ast_eq_parent_plant_fk",
        "parent_id, plant_id",
        "assets_equipment",
        "id, plant_id",
    ),
    (
        "equipment",
        "ast_eq_replaced_plant_fk",
        "replaced_by_id, plant_id",
        "assets_equipment",
        "id, plant_id",
    ),
    (
        "equipmentcapabilityvalue",
        "ast_val_equipment_type_fk",
        "equipment_id, equipment_type_id",
        "assets_equipment",
        "id, equipment_type_id",
    ),
    (
        "equipmentcapabilityvalue",
        "ast_val_definition_type_fk",
        "definition_id, equipment_type_id",
        "assets_equipmenttypecapability",
        "id, equipment_type_id",
    ),
    (
        "devicedefinition",
        "ast_dev_node_plant_fk",
        "edge_node_id, plant_id",
        "assets_edgenodedefinition",
        "id, plant_id",
    ),
    (
        "equipmentdeviceassociation",
        "ast_assoc_equipment_plant_fk",
        "equipment_id, plant_id",
        "assets_equipment",
        "id, plant_id",
    ),
    (
        "equipmentdeviceassociation",
        "ast_assoc_device_plant_fk",
        "device_id, plant_id",
        "assets_devicedefinition",
        "id, plant_id",
    ),
    (
        "logicalsignal",
        "ast_sig_equipment_plant_fk",
        "equipment_id, plant_id",
        "assets_equipment",
        "id, plant_id",
    ),
    (
        "logicalsignal",
        "ast_sig_device_plant_fk",
        "device_definition_id, plant_id",
        "assets_devicedefinition",
        "id, plant_id",
    ),
    (
        "plantconfiguration",
        "ast_conf_version_plant_fk",
        "last_published_version_id, plant_id",
        "assets_plantconfigurationversion",
        "id, plant_id",
    ),
]
KEYS_FORWARD = "\n".join(
    f"ALTER TABLE assets_{table} ADD CONSTRAINT {name} "
    f"FOREIGN KEY ({columns}) REFERENCES {target} ({target_columns});"
    for table, name, columns, target, target_columns in KEYS
)
KEYS_BACKWARD = "\n".join(
    f"ALTER TABLE assets_{table} DROP CONSTRAINT {name};" for table, name, *_ in reversed(KEYS)
)

TREE = f"""
CREATE FUNCTION assets_equipment_tree_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    ancestors integer := 0;
    height integer := 1;
    cycle boolean := false;
BEGIN
    IF TG_OP = 'UPDATE' AND NEW.parent_id IS NOT DISTINCT FROM OLD.parent_id THEN
        RETURN NEW;
    END IF;
    PERFORM pg_advisory_xact_lock(hashtext('assets_equipment'), hashtext(NEW.plant_id::text));
    IF NEW.parent_id IS NOT NULL THEN
        WITH RECURSIVE up(id, parent_id, lvl, path) AS (
            SELECT id, parent_id, 1, ARRAY[id] FROM assets_equipment WHERE id = NEW.parent_id
            UNION ALL
            SELECT e.id, e.parent_id, up.lvl + 1, up.path || e.id
              FROM assets_equipment e JOIN up ON e.id = up.parent_id
             WHERE NOT e.id = ANY(up.path) AND up.lvl <= {MAX_DEPTH + 1}
        )
        SELECT coalesce(max(lvl), 0), coalesce(bool_or(id = NEW.id), false)
          INTO ancestors, cycle FROM up;
        IF cycle THEN
            RAISE EXCEPTION 'El equipo no puede quedar dentro de su propia rama.'
                USING ERRCODE = 'check_violation', CONSTRAINT = 'ast_eq_no_cycle';
        END IF;
    END IF;
    IF TG_OP = 'UPDATE' THEN
        WITH RECURSIVE down(id, lvl, path) AS (
            SELECT id, 1, ARRAY[id] FROM assets_equipment WHERE id = NEW.id
            UNION ALL
            SELECT e.id, down.lvl + 1, down.path || e.id
              FROM assets_equipment e JOIN down ON e.parent_id = down.id
             WHERE NOT e.id = ANY(down.path) AND down.lvl <= {MAX_DEPTH + 1}
        )
        SELECT coalesce(max(lvl), 1) INTO height FROM down;
    END IF;
    IF ancestors + height > {MAX_DEPTH} THEN
        RAISE EXCEPTION 'El árbol de equipos supera {MAX_DEPTH} niveles.'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'ast_eq_max_depth';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER ast_eq_tree_guard
    BEFORE INSERT OR UPDATE OF parent_id, plant_id ON assets_equipment
    FOR EACH ROW EXECUTE FUNCTION assets_equipment_tree_guard();
"""

LIFECYCLE = """
CREATE FUNCTION assets_retired_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.lifecycle_status = 'retired' AND NEW.lifecycle_status <> 'retired' THEN
        RAISE EXCEPTION 'Un registro retirado no se reactiva.'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'ast_retired_is_final';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER ast_eq_retired_guard BEFORE UPDATE OF lifecycle_status ON assets_equipment
    FOR EACH ROW EXECUTE FUNCTION assets_retired_guard();
CREATE TRIGGER ast_node_retired_guard BEFORE UPDATE OF lifecycle_status ON assets_edgenodedefinition
    FOR EACH ROW EXECUTE FUNCTION assets_retired_guard();
CREATE TRIGGER ast_dev_retired_guard BEFORE UPDATE OF lifecycle_status ON assets_devicedefinition
    FOR EACH ROW EXECUTE FUNCTION assets_retired_guard();

CREATE FUNCTION assets_equipment_type_in_use() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    type_active boolean;
BEGIN
    IF TG_OP = 'INSERT' OR NEW.equipment_type_id <> OLD.equipment_type_id
       OR (NEW.lifecycle_status = 'active' AND OLD.lifecycle_status <> 'active') THEN
        SELECT is_active INTO type_active FROM assets_equipmenttype
         WHERE id = NEW.equipment_type_id FOR SHARE;
        IF NOT coalesce(type_active, true) THEN
            RAISE EXCEPTION 'El tipo de equipo está inactivo.'
                USING ERRCODE = 'check_violation', CONSTRAINT = 'ast_eq_type_active';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER ast_eq_type_active_guard
    BEFORE INSERT OR UPDATE OF equipment_type_id, lifecycle_status ON assets_equipment
    FOR EACH ROW EXECUTE FUNCTION assets_equipment_type_in_use();

CREATE FUNCTION assets_type_deactivation_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.is_active AND NOT NEW.is_active AND EXISTS (
        SELECT 1 FROM assets_equipment
         WHERE equipment_type_id = NEW.id AND lifecycle_status = 'active'
    ) THEN
        RAISE EXCEPTION 'El tipo tiene equipos activos.'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'ast_type_has_active_equipment';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER ast_type_deactivation_guard BEFORE UPDATE OF is_active ON assets_equipmenttype
    FOR EACH ROW EXECUTE FUNCTION assets_type_deactivation_guard();
"""

CAPABILITIES = """
CREATE FUNCTION assets_capability_value_guard() RETURNS trigger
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
CREATE TRIGGER ast_val_guard BEFORE INSERT OR UPDATE ON assets_equipmentcapabilityvalue
    FOR EACH ROW EXECUTE FUNCTION assets_capability_value_guard();

CREATE FUNCTION assets_capability_definition_guard() RETURNS trigger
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
CREATE TRIGGER ast_cap_definition_guard
    BEFORE UPDATE OF data_type, unit_dimension_id, minimum_value, maximum_value
    ON assets_equipmenttypecapability
    FOR EACH ROW EXECUTE FUNCTION assets_capability_definition_guard();
"""

SIGNALS = """
CREATE FUNCTION assets_signal_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.device_definition_id IS NOT NULL AND (
        TG_OP = 'INSERT'
        OR NEW.device_definition_id IS DISTINCT FROM OLD.device_definition_id
        OR NEW.equipment_id <> OLD.equipment_id
        OR (NEW.is_active AND NOT OLD.is_active)
    ) THEN
        PERFORM 1 FROM assets_equipment WHERE id = NEW.equipment_id FOR NO KEY UPDATE;
        IF NOT EXISTS (
            SELECT 1 FROM assets_equipmentdeviceassociation
             WHERE equipment_id = NEW.equipment_id AND device_id = NEW.device_definition_id
               AND is_active
        ) THEN
            RAISE EXCEPTION 'El dispositivo no está asociado al equipo de la señal.'
                USING ERRCODE = 'check_violation', CONSTRAINT = 'ast_sig_device_associated';
        END IF;
    END IF;
    IF TG_OP = 'UPDATE' AND (NEW.purpose <> OLD.purpose OR NEW.data_type <> OLD.data_type)
       AND EXISTS (SELECT 1 FROM assets_signalstatemapping
                    WHERE logical_signal_id = NEW.id AND is_active) THEN
        RAISE EXCEPTION 'La señal tiene mapeos de estado activos.'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'ast_sig_has_mappings';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER ast_sig_guard BEFORE INSERT OR UPDATE ON assets_logicalsignal
    FOR EACH ROW EXECUTE FUNCTION assets_signal_guard();

CREATE FUNCTION assets_association_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP <> 'INSERT' AND OLD.is_active AND (
        TG_OP = 'DELETE' OR NOT NEW.is_active
        OR NEW.equipment_id <> OLD.equipment_id OR NEW.device_id <> OLD.device_id
    ) THEN
        PERFORM 1 FROM assets_equipment WHERE id = OLD.equipment_id FOR NO KEY UPDATE;
        IF NOT EXISTS (
            SELECT 1 FROM assets_equipmentdeviceassociation
             WHERE equipment_id = OLD.equipment_id AND device_id = OLD.device_id
               AND is_active AND id <> OLD.id
        ) AND EXISTS (
            SELECT 1 FROM assets_logicalsignal
             WHERE equipment_id = OLD.equipment_id AND device_definition_id = OLD.device_id
               AND is_active
        ) THEN
            RAISE EXCEPTION 'Hay señales activas que usan esta asociación.'
                USING ERRCODE = 'check_violation', CONSTRAINT = 'ast_assoc_in_use';
        END IF;
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    IF NEW.is_active AND (
        TG_OP = 'INSERT' OR NOT OLD.is_active
        OR NEW.equipment_id <> OLD.equipment_id OR NEW.device_id <> OLD.device_id
    ) THEN
        PERFORM 1 FROM assets_equipment
          WHERE id = NEW.equipment_id AND lifecycle_status = 'retired' FOR SHARE;
        IF FOUND THEN
            RAISE EXCEPTION 'El equipo está retirado.'
                USING ERRCODE = 'check_violation', CONSTRAINT = 'ast_assoc_retired';
        END IF;
        PERFORM 1 FROM assets_devicedefinition
          WHERE id = NEW.device_id AND lifecycle_status = 'retired' FOR SHARE;
        IF FOUND THEN
            RAISE EXCEPTION 'El dispositivo está retirado.'
                USING ERRCODE = 'check_violation', CONSTRAINT = 'ast_assoc_retired';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER ast_assoc_guard
    BEFORE INSERT OR UPDATE OR DELETE ON assets_equipmentdeviceassociation
    FOR EACH ROW EXECUTE FUNCTION assets_association_guard();

CREATE FUNCTION assets_state_mapping_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    sig_purpose text;
    sig_type text;
BEGIN
    IF TG_OP = 'UPDATE' AND NOT NEW.is_active THEN
        RETURN NEW;
    END IF;
    SELECT purpose, data_type INTO sig_purpose, sig_type
      FROM assets_logicalsignal WHERE id = NEW.logical_signal_id FOR SHARE;
    IF NOT FOUND THEN
        RETURN NEW;  -- La FK informa el error.
    END IF;
    IF sig_purpose <> 'state' THEN
        RAISE EXCEPTION 'Solo las señales de estado tienen mapeos.'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'ast_map_signal_is_state';
    END IF;
    IF (sig_type = 'boolean' AND NEW.raw_value NOT IN ('true', 'false'))
       OR (sig_type = 'integer' AND NEW.raw_value !~ '^(0|-?[1-9][0-9]*)$')
       OR NEW.raw_value <> btrim(NEW.raw_value) THEN
        RAISE EXCEPTION 'El valor no corresponde al tipo de dato de la señal.'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'ast_map_raw_value_type';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER ast_map_guard BEFORE INSERT OR UPDATE ON assets_signalstatemapping
    FOR EACH ROW EXECUTE FUNCTION assets_state_mapping_guard();
"""

VERSIONS = """
CREATE FUNCTION assets_version_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    expected integer;
BEGIN
    IF TG_OP = 'INSERT' THEN
        SELECT coalesce(max(version_number), 0) + 1 INTO expected
          FROM assets_plantconfigurationversion WHERE plant_id = NEW.plant_id;
        IF NEW.version_number <> expected THEN
            RAISE EXCEPTION 'Las versiones son consecutivas: se esperaba %.', expected
                USING ERRCODE = 'check_violation', CONSTRAINT = 'ast_ver_consecutive';
        END IF;
        RETURN NEW;
    END IF;
    IF TG_OP = 'UPDATE' AND OLD.status = 'published' AND NEW.status = 'superseded'
       AND to_jsonb(NEW) - 'status' = to_jsonb(OLD) - 'status' THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'Las versiones publicadas son inmutables.'
        USING ERRCODE = 'check_violation', CONSTRAINT = 'ast_ver_immutable';
END;
$$;
CREATE TRIGGER ast_ver_guard
    BEFORE INSERT OR UPDATE OR DELETE ON assets_plantconfigurationversion
    FOR EACH ROW EXECUTE FUNCTION assets_version_guard();
"""

TRIGGERS_DROP = """
DROP TRIGGER ast_ver_guard ON assets_plantconfigurationversion;
DROP TRIGGER ast_map_guard ON assets_signalstatemapping;
DROP TRIGGER ast_assoc_guard ON assets_equipmentdeviceassociation;
DROP TRIGGER ast_sig_guard ON assets_logicalsignal;
DROP TRIGGER ast_cap_definition_guard ON assets_equipmenttypecapability;
DROP TRIGGER ast_val_guard ON assets_equipmentcapabilityvalue;
DROP TRIGGER ast_type_deactivation_guard ON assets_equipmenttype;
DROP TRIGGER ast_eq_type_active_guard ON assets_equipment;
DROP TRIGGER ast_dev_retired_guard ON assets_devicedefinition;
DROP TRIGGER ast_node_retired_guard ON assets_edgenodedefinition;
DROP TRIGGER ast_eq_retired_guard ON assets_equipment;
DROP TRIGGER ast_eq_tree_guard ON assets_equipment;
DROP FUNCTION assets_version_guard();
DROP FUNCTION assets_state_mapping_guard();
DROP FUNCTION assets_association_guard();
DROP FUNCTION assets_signal_guard();
DROP FUNCTION assets_capability_definition_guard();
DROP FUNCTION assets_capability_value_guard();
DROP FUNCTION assets_type_deactivation_guard();
DROP FUNCTION assets_equipment_type_in_use();
DROP FUNCTION assets_retired_guard();
DROP FUNCTION assets_equipment_tree_guard();
"""


class Migration(migrations.Migration):
    dependencies = [("assets", "0001_initial")]

    operations = [
        migrations.RunSQL(KEYS_FORWARD, KEYS_BACKWARD),
        migrations.RunSQL(
            [TREE, LIFECYCLE, CAPABILITIES, SIGNALS, VERSIONS],
            [TRIGGERS_DROP],
        ),
    ]
