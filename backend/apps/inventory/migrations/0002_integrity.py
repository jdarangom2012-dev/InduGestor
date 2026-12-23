"""Integridad del inventario en PostgreSQL (además de los servicios).

1. FK compuestas: planta, material, producto, tercero, lote producido, ejecución, ubicación y
   tipo de estación de la misma empresa; ubicaciones y recipientes de la misma planta.
2. Disparadores:
   - ubicación: la línea es de la planta y el recipiente tiene capacidad de almacenamiento.
   - saldo: solo lo escribe el disparador de movimientos (``pg_trigger_depth``).
   - movimiento: solo inserción; la ejecución es de la planta; un contramovimiento repite lote,
     cantidad y ejecución de su original con las ubicaciones invertidas y no revierte otro
     contramovimiento; una ubicación inactiva no recibe; una ubicación exclusiva solo recibe su
     material. Después de insertar aplica el saldo y rechaza el negativo salvo en ubicaciones
     de línea autorizadas.
   - lote: no se elimina y su identidad (empresa, material o producto, código, propietario y lote
     de origen) no cambia.
   - consumo: solo inserción; coherente con su movimiento, su ejecución, su lote producido y su
     material; un consumo manual nuevo exige la ejecución abierta; ``cycle_no`` dentro de los
     baches planeados (nulo en continuas); un lote bloqueado, en cuarentena o vencido exige
     excepción autorizada.
   - validación y genealogía: solo inserción; se valida un consumo que espera validación; un
     vínculo es coherente con su consumo y no enlaza un lote con su propio lote producido.
"""

from django.db import migrations

COMPOSITE = [
    ("inventorypolicy", "inv_policy_plant_fk", "plant_id, company_id", "organization_plant"),
    ("storagelocation", "inv_loc_plant_fk", "plant_id, company_id", "organization_plant"),
    (
        "storagelocation",
        "inv_loc_material_fk",
        "assigned_material_id, company_id",
        "catalog_material",
    ),
    ("storagelocation", "inv_loc_equipment_fk", "equipment_id, plant_id", "assets_equipment"),
    ("transferroute", "inv_route_plant_fk", "plant_id, company_id", "organization_plant"),
    ("transferroute", "inv_route_source_fk", "source_id, plant_id", "inventory_storagelocation"),
    ("transferroute", "inv_route_target_fk", "target_id, plant_id", "inventory_storagelocation"),
    ("inventorylot", "inv_lot_material_fk", "material_id, company_id", "catalog_material"),
    ("inventorylot", "inv_lot_product_fk", "product_id, company_id", "catalog_product"),
    ("inventorylot", "inv_lot_owner_fk", "owner_id, company_id", "catalog_thirdparty"),
    ("inventorylot", "inv_lot_batch_fk", "source_batch_id, company_id", "execution_batch"),
    ("inventorybalance", "inv_bal_plant_fk", "plant_id, company_id", "organization_plant"),
    (
        "inventorybalance",
        "inv_bal_location_fk",
        "location_id, plant_id",
        "inventory_storagelocation",
    ),
    ("inventorybalance", "inv_bal_lot_fk", "lot_id, company_id", "inventory_inventorylot"),
    ("inventorymovement", "inv_mov_plant_fk", "plant_id, company_id", "organization_plant"),
    ("inventorymovement", "inv_mov_lot_fk", "lot_id, company_id", "inventory_inventorylot"),
    (
        "inventorymovement",
        "inv_mov_from_fk",
        "from_location_id, plant_id",
        "inventory_storagelocation",
    ),
    (
        "inventorymovement",
        "inv_mov_to_fk",
        "to_location_id, plant_id",
        "inventory_storagelocation",
    ),
    ("inventorymovement", "inv_mov_run_fk", "run_id, company_id", "execution_productionrun"),
    (
        "inventorymovement",
        "inv_mov_reverses_fk",
        "reverses_id, company_id",
        "inventory_inventorymovement",
    ),
    ("materialconsumption", "inv_cons_plant_fk", "plant_id, company_id", "organization_plant"),
    ("materialconsumption", "inv_cons_run_fk", "run_id, company_id", "execution_productionrun"),
    ("materialconsumption", "inv_cons_batch_fk", "batch_id, company_id", "execution_batch"),
    ("materialconsumption", "inv_cons_material_fk", "material_id, company_id", "catalog_material"),
    ("materialconsumption", "inv_cons_lot_fk", "lot_id, company_id", "inventory_inventorylot"),
    (
        "materialconsumption",
        "inv_cons_location_fk",
        "location_id, plant_id",
        "inventory_storagelocation",
    ),
    (
        "materialconsumption",
        "inv_cons_station_fk",
        "station_type_id, company_id",
        "inventory_stationtype",
    ),
    (
        "materialconsumption",
        "inv_cons_movement_fk",
        "movement_id, company_id",
        "inventory_inventorymovement",
    ),
    (
        "materialconsumption",
        "inv_cons_reverses_fk",
        "reverses_id, company_id",
        "inventory_materialconsumption",
    ),
    (
        "consumptionvalidation",
        "inv_val_consumption_fk",
        "consumption_id, company_id",
        "inventory_materialconsumption",
    ),
    ("genealogylink", "inv_gen_lot_fk", "source_lot_id, company_id", "inventory_inventorylot"),
    ("genealogylink", "inv_gen_batch_fk", "target_batch_id, company_id", "execution_batch"),
    (
        "genealogylink",
        "inv_gen_consumption_fk",
        "consumption_id, company_id",
        "inventory_materialconsumption",
    ),
]

FORWARD_KEYS = "\n".join(
    f"ALTER TABLE inventory_{table} ADD CONSTRAINT {name} "
    f"FOREIGN KEY ({columns}) REFERENCES {target} (id, {columns.split(', ')[1]});"
    for table, name, columns, target in COMPOSITE
)
REVERSE_KEYS = "\n".join(
    f"ALTER TABLE inventory_{table} DROP CONSTRAINT {name};"
    for table, name, _columns, _target in reversed(COMPOSITE)
)

GUARDS = r"""
CREATE OR REPLACE FUNCTION inventory_fail(message text, name text) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '%', message USING ERRCODE = 'check_violation', CONSTRAINT = name;
END;
$$;

CREATE OR REPLACE FUNCTION inventory_insert_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM inventory_fail('El registro es histórico: no se modifica ni se elimina.',
                           'inv_insert_only');
    RETURN NULL;
END;
$$;

CREATE OR REPLACE FUNCTION inventory_location_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.line_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM organization_productionline
         WHERE id = NEW.line_id AND plant_id = NEW.plant_id
    ) THEN
        PERFORM inventory_fail('La línea no es de la planta de la ubicación.', 'inv_loc_line');
    END IF;
    IF NEW.equipment_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM assets_equipment
         WHERE id = NEW.equipment_id AND storage_capacity IS NOT NULL
    ) THEN
        PERFORM inventory_fail('El equipo no es un recipiente con capacidad de almacenamiento.',
                               'inv_loc_vessel');
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION inventory_balance_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF pg_trigger_depth() < 2 THEN
        PERFORM inventory_fail('Un saldo solo cambia mediante movimientos.',
                               'inv_balance_direct');
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION inventory_lot_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        PERFORM inventory_fail('Un lote no se elimina.', 'inv_lot_immutable');
    END IF;
    IF NEW.company_id IS DISTINCT FROM OLD.company_id
       OR NEW.material_id IS DISTINCT FROM OLD.material_id
       OR NEW.product_id IS DISTINCT FROM OLD.product_id
       OR NEW.lot_code IS DISTINCT FROM OLD.lot_code
       OR NEW.owner_id IS DISTINCT FROM OLD.owner_id
       OR NEW.source_batch_id IS DISTINCT FROM OLD.source_batch_id THEN
        PERFORM inventory_fail('La identidad del lote no cambia.', 'inv_lot_immutable');
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION inventory_movement_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    orig record;
    dest record;
    lot record;
BEGIN
    IF NEW.run_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM execution_productionrun WHERE id = NEW.run_id AND plant_id = NEW.plant_id
    ) THEN
        PERFORM inventory_fail('La ejecución no es de la planta del movimiento.',
                               'inv_mov_run_plant');
    END IF;
    IF NEW.movement_type = 'reversal' THEN
        SELECT * INTO orig FROM inventory_inventorymovement WHERE id = NEW.reverses_id;
        IF orig.movement_type = 'reversal'
           OR orig.lot_id IS DISTINCT FROM NEW.lot_id
           OR orig.quantity IS DISTINCT FROM NEW.quantity
           OR orig.run_id IS DISTINCT FROM NEW.run_id
           OR orig.from_location_id IS DISTINCT FROM NEW.to_location_id
           OR orig.to_location_id IS DISTINCT FROM NEW.from_location_id THEN
            PERFORM inventory_fail('El contramovimiento no corresponde a su original.',
                                   'inv_mov_reversal');
        END IF;
    END IF;
    IF NEW.to_location_id IS NOT NULL THEN
        SELECT is_active, exclusive_material, assigned_material_id INTO dest
          FROM inventory_storagelocation WHERE id = NEW.to_location_id;
        IF NOT dest.is_active AND NEW.movement_type <> 'reversal' THEN
            PERFORM inventory_fail('La ubicación de destino está inactiva.', 'inv_loc_inactive');
        END IF;
        IF dest.exclusive_material THEN
            SELECT material_id INTO lot FROM inventory_inventorylot WHERE id = NEW.lot_id;
            IF lot.material_id IS DISTINCT FROM dest.assigned_material_id THEN
                PERFORM inventory_fail('La ubicación solo recibe su material asignado.',
                                       'inv_loc_material');
            END IF;
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION inventory_apply_movement() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    result numeric;
    negative boolean;
BEGIN
    IF NEW.from_location_id IS NOT NULL THEN
        INSERT INTO inventory_inventorybalance AS b
               (id, company_id, plant_id, location_id, lot_id, quantity, updated_at)
        VALUES (gen_random_uuid(), NEW.company_id, NEW.plant_id, NEW.from_location_id,
                NEW.lot_id, -NEW.quantity, now())
        ON CONFLICT (location_id, lot_id)
        DO UPDATE SET quantity = b.quantity - NEW.quantity, updated_at = now()
        RETURNING quantity INTO result;
        IF result < 0 THEN
            SELECT allow_negative INTO negative
              FROM inventory_storagelocation WHERE id = NEW.from_location_id;
            IF NOT negative THEN
                PERFORM inventory_fail('El movimiento deja un saldo negativo.',
                                       'inv_negative_balance');
            END IF;
        END IF;
    END IF;
    IF NEW.to_location_id IS NOT NULL THEN
        INSERT INTO inventory_inventorybalance AS b
               (id, company_id, plant_id, location_id, lot_id, quantity, updated_at)
        VALUES (gen_random_uuid(), NEW.company_id, NEW.plant_id, NEW.to_location_id,
                NEW.lot_id, NEW.quantity, now())
        ON CONFLICT (location_id, lot_id)
        DO UPDATE SET quantity = b.quantity + NEW.quantity, updated_at = now();
    END IF;
    RETURN NULL;
END;
$$;

CREATE OR REPLACE FUNCTION inventory_consumption_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    run record;
    mov record;
    orig record;
    lot record;
    today date;
BEGIN
    SELECT r.plant_id, r.batch_id, r.status, r.line_mode, r.planned_cycles, p.timezone
      INTO run
      FROM execution_productionrun r JOIN organization_plant p ON p.id = r.plant_id
     WHERE r.id = NEW.run_id;
    IF run.plant_id IS DISTINCT FROM NEW.plant_id OR run.batch_id IS DISTINCT FROM NEW.batch_id
    THEN
        PERFORM inventory_fail('El consumo no corresponde a la ejecución y su lote.',
                               'inv_cons_run');
    END IF;
    SELECT material_id, status, expiry_date INTO lot
      FROM inventory_inventorylot WHERE id = NEW.lot_id;
    IF lot.material_id IS DISTINCT FROM NEW.material_id THEN
        PERFORM inventory_fail('El lote no es del material consumido.', 'inv_cons_material');
    END IF;
    SELECT * INTO mov FROM inventory_inventorymovement WHERE id = NEW.movement_id;
    IF mov.run_id IS DISTINCT FROM NEW.run_id OR mov.lot_id IS DISTINCT FROM NEW.lot_id
       OR mov.quantity IS DISTINCT FROM NEW.quantity THEN
        PERFORM inventory_fail('El consumo no corresponde a su movimiento.', 'inv_cons_movement');
    END IF;
    IF NEW.reverses_id IS NULL THEN
        IF mov.movement_type <> 'consumption'
           OR mov.from_location_id IS DISTINCT FROM NEW.location_id THEN
            PERFORM inventory_fail('El consumo no corresponde a su movimiento.',
                                   'inv_cons_movement');
        END IF;
        IF NEW.source = 'manual' AND run.status NOT IN ('running', 'paused') THEN
            PERFORM inventory_fail('La ejecución no está abierta.', 'inv_cons_run_closed');
        END IF;
        IF run.line_mode = 'cycles' THEN
            IF NEW.cycle_no IS NOT NULL AND NEW.cycle_no > run.planned_cycles THEN
                PERFORM inventory_fail('El bache supera los baches planeados.',
                                       'inv_cons_cycle_range');
            END IF;
        ELSIF NEW.cycle_no IS NOT NULL THEN
            PERFORM inventory_fail('Una ejecución continua no tiene baches.',
                                   'inv_cons_cycle_range');
        END IF;
        today := (now() AT TIME ZONE run.timezone)::date;
        IF (lot.status <> 'available' OR (lot.expiry_date IS NOT NULL AND lot.expiry_date < today))
           AND NEW.approved_by_id IS NULL THEN
            PERFORM inventory_fail('El lote no es utilizable sin excepción autorizada.',
                                   'inv_lot_not_usable');
        END IF;
    ELSE
        SELECT * INTO orig FROM inventory_materialconsumption WHERE id = NEW.reverses_id;
        IF orig.reverses_id IS NOT NULL OR orig.run_id IS DISTINCT FROM NEW.run_id
           OR orig.lot_id IS DISTINCT FROM NEW.lot_id OR orig.quantity IS DISTINCT FROM NEW.quantity
           OR orig.location_id IS DISTINCT FROM NEW.location_id
           OR mov.movement_type <> 'reversal' OR mov.reverses_id IS DISTINCT FROM orig.movement_id
        THEN
            PERFORM inventory_fail('La corrección no corresponde al consumo original.',
                                   'inv_cons_reversal');
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION inventory_validation_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM inventory_materialconsumption
         WHERE id = NEW.consumption_id AND requires_validation AND reverses_id IS NULL
    ) THEN
        PERFORM inventory_fail('El consumo no espera validación.', 'inv_validation_target');
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION inventory_genealogy_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    cons record;
BEGIN
    IF EXISTS (
        SELECT 1 FROM inventory_inventorylot
         WHERE id = NEW.source_lot_id AND source_batch_id = NEW.target_batch_id
    ) THEN
        PERFORM inventory_fail('Un lote no se consume en su propio lote producido.',
                               'inv_gen_self');
    END IF;
    SELECT lot_id, batch_id, quantity, reverses_id INTO cons
      FROM inventory_materialconsumption WHERE id = NEW.consumption_id;
    IF cons.lot_id IS DISTINCT FROM NEW.source_lot_id
       OR cons.batch_id IS DISTINCT FROM NEW.target_batch_id
       OR NEW.quantity IS DISTINCT FROM
          (CASE WHEN cons.reverses_id IS NULL THEN cons.quantity ELSE -cons.quantity END) THEN
        PERFORM inventory_fail('El vínculo no corresponde a su consumo.', 'inv_gen_consumption');
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER inventory_location_guard
    BEFORE INSERT OR UPDATE ON inventory_storagelocation
    FOR EACH ROW EXECUTE FUNCTION inventory_location_guard();
CREATE TRIGGER inventory_balance_guard
    BEFORE INSERT OR UPDATE OR DELETE ON inventory_inventorybalance
    FOR EACH ROW EXECUTE FUNCTION inventory_balance_guard();
CREATE TRIGGER inventory_lot_guard
    BEFORE UPDATE OR DELETE ON inventory_inventorylot
    FOR EACH ROW EXECUTE FUNCTION inventory_lot_guard();
CREATE TRIGGER inventory_movement_insert_only
    BEFORE UPDATE OR DELETE ON inventory_inventorymovement
    FOR EACH ROW EXECUTE FUNCTION inventory_insert_only();
CREATE TRIGGER inventory_movement_guard
    BEFORE INSERT ON inventory_inventorymovement
    FOR EACH ROW EXECUTE FUNCTION inventory_movement_guard();
CREATE TRIGGER inventory_apply_movement
    AFTER INSERT ON inventory_inventorymovement
    FOR EACH ROW EXECUTE FUNCTION inventory_apply_movement();
CREATE TRIGGER inventory_consumption_insert_only
    BEFORE UPDATE OR DELETE ON inventory_materialconsumption
    FOR EACH ROW EXECUTE FUNCTION inventory_insert_only();
CREATE TRIGGER inventory_consumption_guard
    BEFORE INSERT ON inventory_materialconsumption
    FOR EACH ROW EXECUTE FUNCTION inventory_consumption_guard();
CREATE TRIGGER inventory_validation_insert_only
    BEFORE UPDATE OR DELETE ON inventory_consumptionvalidation
    FOR EACH ROW EXECUTE FUNCTION inventory_insert_only();
CREATE TRIGGER inventory_validation_guard
    BEFORE INSERT ON inventory_consumptionvalidation
    FOR EACH ROW EXECUTE FUNCTION inventory_validation_guard();
CREATE TRIGGER inventory_genealogy_insert_only
    BEFORE UPDATE OR DELETE ON inventory_genealogylink
    FOR EACH ROW EXECUTE FUNCTION inventory_insert_only();
CREATE TRIGGER inventory_genealogy_guard
    BEFORE INSERT ON inventory_genealogylink
    FOR EACH ROW EXECUTE FUNCTION inventory_genealogy_guard();
"""

DROP_GUARDS = r"""
DROP TRIGGER IF EXISTS inventory_genealogy_guard ON inventory_genealogylink;
DROP TRIGGER IF EXISTS inventory_genealogy_insert_only ON inventory_genealogylink;
DROP TRIGGER IF EXISTS inventory_validation_guard ON inventory_consumptionvalidation;
DROP TRIGGER IF EXISTS inventory_validation_insert_only ON inventory_consumptionvalidation;
DROP TRIGGER IF EXISTS inventory_consumption_guard ON inventory_materialconsumption;
DROP TRIGGER IF EXISTS inventory_consumption_insert_only ON inventory_materialconsumption;
DROP TRIGGER IF EXISTS inventory_apply_movement ON inventory_inventorymovement;
DROP TRIGGER IF EXISTS inventory_movement_guard ON inventory_inventorymovement;
DROP TRIGGER IF EXISTS inventory_movement_insert_only ON inventory_inventorymovement;
DROP TRIGGER IF EXISTS inventory_lot_guard ON inventory_inventorylot;
DROP TRIGGER IF EXISTS inventory_balance_guard ON inventory_inventorybalance;
DROP TRIGGER IF EXISTS inventory_location_guard ON inventory_storagelocation;
DROP FUNCTION IF EXISTS inventory_genealogy_guard();
DROP FUNCTION IF EXISTS inventory_validation_guard();
DROP FUNCTION IF EXISTS inventory_consumption_guard();
DROP FUNCTION IF EXISTS inventory_apply_movement();
DROP FUNCTION IF EXISTS inventory_movement_guard();
DROP FUNCTION IF EXISTS inventory_lot_guard();
DROP FUNCTION IF EXISTS inventory_balance_guard();
DROP FUNCTION IF EXISTS inventory_location_guard();
DROP FUNCTION IF EXISTS inventory_insert_only();
DROP FUNCTION IF EXISTS inventory_fail(text, text);
"""


# Destinos opcionales de importación (Sprint 08): la ubicación es de la planta de la orden o de
# la empresa del requerimiento.
ORDER_KEYS = """
ALTER TABLE orders_productionorder ADD CONSTRAINT ord_dest_location_fk
    FOREIGN KEY (destination_location_id, plant_id)
    REFERENCES inventory_storagelocation (id, plant_id);
ALTER TABLE orders_orderrequirement ADD CONSTRAINT ord_req_location_fk
    FOREIGN KEY (location_id, company_id) REFERENCES inventory_storagelocation (id, company_id);
"""
DROP_ORDER_KEYS = """
ALTER TABLE orders_orderrequirement DROP CONSTRAINT ord_req_location_fk;
ALTER TABLE orders_productionorder DROP CONSTRAINT ord_dest_location_fk;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("inventory", "0001_initial"),
        ("orders", "0004_import_optional_targets"),
    ]

    operations = [
        migrations.RunSQL(FORWARD_KEYS, REVERSE_KEYS),
        migrations.RunSQL(ORDER_KEYS, DROP_ORDER_KEYS),
        migrations.RunSQL(GUARDS, DROP_GUARDS),
    ]
