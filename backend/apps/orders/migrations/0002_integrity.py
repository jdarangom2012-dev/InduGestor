"""Integridad de órdenes en PostgreSQL (además de los servicios).

1. FK compuestas: planta, producto, versión de receta, material, orden y secuencia de la misma
   empresa.
2. Disparadores:
   - orden: la línea es de la planta; transiciones válidas; empresa, planta, número y origen no
     cambian; producto, versión, cantidad y unidad solo cambian en borrador o planeada; fechas,
     línea y prioridad solo en borrador, planeada o retenida; al liberar, la versión de receta está
     aprobada y es del producto de la orden; solo se elimina un borrador sin historial.
   - requerimientos: solo se escriben con la orden en borrador o planeada (bloqueándola).
   - historial y divisiones: solo inserción.
   - outbox: se inserta pendiente; solo pasa de pendiente a cancelada; el mensaje no cambia.
   - secuencia: nace en borrador; transiciones borrador → activa → retirada; la retirada no
     cambia; tras emitir números no cambian alcance, planta, prefijo, relleno ni reinicio; los
     emitidos nunca disminuyen y el siguiente valor solo retrocede al empezar un año nuevo.
"""

from django.db import migrations

COMPOSITE = """
ALTER TABLE orders_productionorder
    ADD CONSTRAINT ord_order_plant_same_company_fk
    FOREIGN KEY (plant_id, company_id) REFERENCES organization_plant (id, company_id);
ALTER TABLE orders_productionorder
    ADD CONSTRAINT ord_order_product_same_company_fk
    FOREIGN KEY (product_id, company_id) REFERENCES catalog_product (id, company_id);
ALTER TABLE orders_productionorder
    ADD CONSTRAINT ord_order_recipe_same_company_fk
    FOREIGN KEY (recipe_version_id, company_id) REFERENCES recipes_recipeversion (id, company_id);
ALTER TABLE orders_productionorder
    ADD CONSTRAINT ord_order_parent_same_company_fk
    FOREIGN KEY (parent_id, company_id) REFERENCES orders_productionorder (id, company_id);
ALTER TABLE orders_orderrequirement
    ADD CONSTRAINT ord_req_order_same_company_fk
    FOREIGN KEY (order_id, company_id) REFERENCES orders_productionorder (id, company_id);
ALTER TABLE orders_orderrequirement
    ADD CONSTRAINT ord_req_material_same_company_fk
    FOREIGN KEY (material_id, company_id) REFERENCES catalog_material (id, company_id);
ALTER TABLE orders_orderstatushistory
    ADD CONSTRAINT ord_hist_order_same_company_fk
    FOREIGN KEY (order_id, company_id) REFERENCES orders_productionorder (id, company_id);
ALTER TABLE orders_ordersplit
    ADD CONSTRAINT ord_split_parent_same_company_fk
    FOREIGN KEY (parent_id, company_id) REFERENCES orders_productionorder (id, company_id);
ALTER TABLE orders_ordersplit
    ADD CONSTRAINT ord_split_child_same_company_fk
    FOREIGN KEY (child_id, company_id) REFERENCES orders_productionorder (id, company_id);
ALTER TABLE orders_executionoutbox
    ADD CONSTRAINT ord_outbox_order_same_company_fk
    FOREIGN KEY (order_id, company_id) REFERENCES orders_productionorder (id, company_id);
ALTER TABLE orders_executionoutbox
    ADD CONSTRAINT ord_outbox_plant_same_company_fk
    FOREIGN KEY (plant_id, company_id) REFERENCES organization_plant (id, company_id);
ALTER TABLE orders_ordernumbersequence
    ADD CONSTRAINT ord_seq_plant_same_company_fk
    FOREIGN KEY (plant_id, company_id) REFERENCES organization_plant (id, company_id);
ALTER TABLE orders_executionroute
    ADD CONSTRAINT ord_route_plant_same_company_fk
    FOREIGN KEY (plant_id, company_id) REFERENCES organization_plant (id, company_id);
ALTER TABLE orders_planningconstraint
    ADD CONSTRAINT ord_pc_plant_same_company_fk
    FOREIGN KEY (plant_id, company_id) REFERENCES organization_plant (id, company_id);
"""

COMPOSITE_REVERSE = """
ALTER TABLE orders_planningconstraint DROP CONSTRAINT ord_pc_plant_same_company_fk;
ALTER TABLE orders_executionroute DROP CONSTRAINT ord_route_plant_same_company_fk;
ALTER TABLE orders_ordernumbersequence DROP CONSTRAINT ord_seq_plant_same_company_fk;
ALTER TABLE orders_executionoutbox DROP CONSTRAINT ord_outbox_plant_same_company_fk;
ALTER TABLE orders_executionoutbox DROP CONSTRAINT ord_outbox_order_same_company_fk;
ALTER TABLE orders_ordersplit DROP CONSTRAINT ord_split_child_same_company_fk;
ALTER TABLE orders_ordersplit DROP CONSTRAINT ord_split_parent_same_company_fk;
ALTER TABLE orders_orderstatushistory DROP CONSTRAINT ord_hist_order_same_company_fk;
ALTER TABLE orders_orderrequirement DROP CONSTRAINT ord_req_material_same_company_fk;
ALTER TABLE orders_orderrequirement DROP CONSTRAINT ord_req_order_same_company_fk;
ALTER TABLE orders_productionorder DROP CONSTRAINT ord_order_parent_same_company_fk;
ALTER TABLE orders_productionorder DROP CONSTRAINT ord_order_recipe_same_company_fk;
ALTER TABLE orders_productionorder DROP CONSTRAINT ord_order_product_same_company_fk;
ALTER TABLE orders_productionorder DROP CONSTRAINT ord_order_plant_same_company_fk;
"""

GUARDS = r"""
CREATE OR REPLACE FUNCTION orders_line_in_plant(line uuid, plant uuid) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    IF line IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM organization_productionline WHERE id = line AND plant_id = plant
    ) THEN
        RAISE EXCEPTION 'La línea no pertenece a la planta.'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'ord_line_in_plant';
    END IF;
END;
$$;

CREATE OR REPLACE FUNCTION orders_order_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    ver record;
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.status <> 'draft'
           OR EXISTS (SELECT 1 FROM orders_orderstatushistory WHERE order_id = OLD.id) THEN
            RAISE EXCEPTION 'Una orden con historial no se elimina; cancélala.'
                USING ERRCODE = 'check_violation', CONSTRAINT = 'ord_order_immutable';
        END IF;
        RETURN OLD;
    END IF;
    PERFORM orders_line_in_plant(NEW.line_id, NEW.plant_id);
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'draft' THEN
            RAISE EXCEPTION 'Una orden nueva empieza en borrador.'
                USING ERRCODE = 'check_violation', CONSTRAINT = 'ord_order_transition';
        END IF;
        RETURN NEW;
    END IF;
    IF NEW.status IS DISTINCT FROM OLD.status AND NOT (
           (OLD.status = 'draft' AND NEW.status IN ('planned', 'cancelled'))
        OR (OLD.status = 'planned' AND NEW.status IN ('released', 'held', 'cancelled'))
        OR (OLD.status = 'released' AND NEW.status IN ('in_progress', 'held', 'cancelled'))
        OR (OLD.status = 'held' AND NEW.status IN ('planned', 'cancelled'))
        OR (OLD.status = 'in_progress' AND NEW.status IN ('completed', 'held'))
    ) THEN
        RAISE EXCEPTION 'Transición de estado no válida: % → %.', OLD.status, NEW.status
            USING ERRCODE = 'check_violation', CONSTRAINT = 'ord_order_transition';
    END IF;
    IF ROW(NEW.company_id, NEW.plant_id, NEW.order_no, NEW.origin, NEW.sequence_id,
           NEW.source_system, NEW.external_no, NEW.parent_id, NEW.created_at, NEW.created_by_id)
       IS DISTINCT FROM
       ROW(OLD.company_id, OLD.plant_id, OLD.order_no, OLD.origin, OLD.sequence_id,
           OLD.source_system, OLD.external_no, OLD.parent_id, OLD.created_at, OLD.created_by_id)
    THEN
        RAISE EXCEPTION 'La identidad de la orden no cambia.'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'ord_order_identity';
    END IF;
    IF OLD.status NOT IN ('draft', 'planned')
       AND ROW(NEW.product_id, NEW.recipe_version_id, NEW.planned_quantity, NEW.uom_id,
               NEW.external_type, NEW.content_hash, NEW.deviation_status)
           IS DISTINCT FROM
           ROW(OLD.product_id, OLD.recipe_version_id, OLD.planned_quantity, OLD.uom_id,
               OLD.external_type, OLD.content_hash, OLD.deviation_status) THEN
        RAISE EXCEPTION 'Fuera de borrador o planeada, producto, receta y cantidad no cambian.'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'ord_order_immutable';
    END IF;
    IF OLD.status NOT IN ('draft', 'planned', 'held')
       AND NEW.status NOT IN ('draft', 'planned', 'held')
       AND ROW(NEW.line_id, NEW.priority, NEW.planned_start, NEW.planned_end)
           IS DISTINCT FROM ROW(OLD.line_id, OLD.priority, OLD.planned_start, OLD.planned_end)
    THEN
        RAISE EXCEPTION 'Para reprogramar una orden liberada, primero retenla.'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'ord_order_immutable';
    END IF;
    IF NEW.status = 'released' AND OLD.status <> 'released' THEN
        SELECT v.status, r.product_id INTO ver
          FROM recipes_recipeversion v JOIN recipes_recipe r ON r.id = v.recipe_id
         WHERE v.id = NEW.recipe_version_id;
        IF ver.status IS DISTINCT FROM 'approved' OR ver.product_id IS DISTINCT FROM NEW.product_id
        THEN
            RAISE EXCEPTION 'Solo se libera con una versión aprobada de la receta del producto.'
                USING ERRCODE = 'check_violation', CONSTRAINT = 'ord_order_recipe_not_releasable';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER ord_order_guard
    BEFORE INSERT OR UPDATE OR DELETE ON orders_productionorder
    FOR EACH ROW EXECUTE FUNCTION orders_order_guard();

CREATE OR REPLACE FUNCTION orders_requirement_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    order_ids uuid[];
    state text;
BEGIN
    IF TG_OP = 'INSERT' THEN
        order_ids := ARRAY[NEW.order_id];
    ELSIF TG_OP = 'DELETE' THEN
        order_ids := ARRAY[OLD.order_id];
    ELSE
        order_ids := ARRAY[OLD.order_id, NEW.order_id];
    END IF;
    FOR state IN
        SELECT status FROM orders_productionorder WHERE id = ANY(order_ids) FOR SHARE
    LOOP
        IF state NOT IN ('draft', 'planned') THEN
            RAISE EXCEPTION 'Los requerimientos solo cambian con la orden en borrador o planeada.'
                USING ERRCODE = 'check_violation', CONSTRAINT = 'ord_req_not_editable';
        END IF;
    END LOOP;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER ord_req_guard
    BEFORE INSERT OR UPDATE OR DELETE ON orders_orderrequirement
    FOR EACH ROW EXECUTE FUNCTION orders_requirement_guard();

CREATE OR REPLACE FUNCTION orders_insert_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Registro de solo inserción.'
        USING ERRCODE = 'check_violation', CONSTRAINT = 'ord_insert_only';
END;
$$;

CREATE TRIGGER ord_hist_insert_only
    BEFORE UPDATE OR DELETE ON orders_orderstatushistory
    FOR EACH ROW EXECUTE FUNCTION orders_insert_only();
CREATE TRIGGER ord_split_insert_only
    BEFORE UPDATE OR DELETE ON orders_ordersplit
    FOR EACH ROW EXECUTE FUNCTION orders_insert_only();

CREATE OR REPLACE FUNCTION orders_outbox_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Un mensaje de ejecución no se elimina.'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'ord_outbox_immutable';
    END IF;
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'pending' THEN
            RAISE EXCEPTION 'Un mensaje nuevo queda pendiente de integración.'
                USING ERRCODE = 'check_violation', CONSTRAINT = 'ord_outbox_transition';
        END IF;
        RETURN NEW;
    END IF;
    IF NOT (OLD.status = 'pending' AND NEW.status = 'cancelled') THEN
        RAISE EXCEPTION 'Un mensaje solo pasa de pendiente a cancelado.'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'ord_outbox_transition';
    END IF;
    IF ROW(NEW.company_id, NEW.plant_id, NEW.order_id, NEW.message_id, NEW.contract_version,
           NEW.target, NEW.payload, NEW.payload_sha256, NEW.correlation_id, NEW.created_by_id,
           NEW.created_at)
       IS DISTINCT FROM
       ROW(OLD.company_id, OLD.plant_id, OLD.order_id, OLD.message_id, OLD.contract_version,
           OLD.target, OLD.payload, OLD.payload_sha256, OLD.correlation_id, OLD.created_by_id,
           OLD.created_at) THEN
        RAISE EXCEPTION 'El mensaje de ejecución es inmutable.'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'ord_outbox_immutable';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER ord_outbox_guard
    BEFORE INSERT OR UPDATE OR DELETE ON orders_executionoutbox
    FOR EACH ROW EXECUTE FUNCTION orders_outbox_guard();

CREATE OR REPLACE FUNCTION orders_sequence_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.status <> 'draft' OR OLD.issued_count > 0 THEN
            RAISE EXCEPTION 'Solo se elimina una secuencia en borrador sin números emitidos.'
                USING ERRCODE = 'check_violation', CONSTRAINT = 'ord_seq_immutable';
        END IF;
        RETURN OLD;
    END IF;
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'draft' OR NEW.issued_count <> 0 THEN
            RAISE EXCEPTION 'Una secuencia nueva empieza en borrador y sin números emitidos.'
                USING ERRCODE = 'check_violation', CONSTRAINT = 'ord_seq_transition';
        END IF;
        RETURN NEW;
    END IF;
    IF NEW.status IS DISTINCT FROM OLD.status AND NOT (
           (OLD.status = 'draft' AND NEW.status = 'active')
        OR (OLD.status = 'active' AND NEW.status = 'retired')
    ) THEN
        RAISE EXCEPTION 'Transición de secuencia no válida: % → %.', OLD.status, NEW.status
            USING ERRCODE = 'check_violation', CONSTRAINT = 'ord_seq_transition';
    END IF;
    IF OLD.status = 'retired' AND ROW(NEW.*) IS DISTINCT FROM ROW(OLD.*) THEN
        RAISE EXCEPTION 'Una secuencia retirada no cambia.'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'ord_seq_immutable';
    END IF;
    IF ROW(NEW.company_id, NEW.scope, NEW.plant_id) IS DISTINCT FROM
       ROW(OLD.company_id, OLD.scope, OLD.plant_id) AND OLD.status <> 'draft' THEN
        RAISE EXCEPTION 'El alcance de una secuencia activa no cambia; retírala y clónala.'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'ord_seq_immutable';
    END IF;
    IF OLD.issued_count > 0 AND ROW(NEW.prefix, NEW.padding, NEW.reset) IS DISTINCT FROM
       ROW(OLD.prefix, OLD.padding, OLD.reset) THEN
        RAISE EXCEPTION 'Una secuencia que ya emitió números no cambia; retírala y clónala.'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'ord_seq_immutable';
    END IF;
    IF NEW.issued_count < OLD.issued_count THEN
        RAISE EXCEPTION 'Los números emitidos no disminuyen.'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'ord_seq_immutable';
    END IF;
    IF OLD.issued_count > 0 AND NEW.next_value < OLD.next_value
       AND NOT (NEW.period_year IS NOT NULL AND NEW.period_year > OLD.period_year) THEN
        RAISE EXCEPTION 'El siguiente valor de una secuencia usada no retrocede.'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'ord_seq_immutable';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER ord_seq_guard
    BEFORE INSERT OR UPDATE OR DELETE ON orders_ordernumbersequence
    FOR EACH ROW EXECUTE FUNCTION orders_sequence_guard();

CREATE OR REPLACE FUNCTION orders_plant_line_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM orders_line_in_plant(NEW.line_id, NEW.plant_id);
    RETURN NEW;
END;
$$;

CREATE TRIGGER ord_route_line_guard
    BEFORE INSERT OR UPDATE ON orders_executionroute
    FOR EACH ROW EXECUTE FUNCTION orders_plant_line_guard();
CREATE TRIGGER ord_pc_line_guard
    BEFORE INSERT OR UPDATE ON orders_planningconstraint
    FOR EACH ROW EXECUTE FUNCTION orders_plant_line_guard();
"""

GUARDS_REVERSE = """
DROP TRIGGER IF EXISTS ord_pc_line_guard ON orders_planningconstraint;
DROP TRIGGER IF EXISTS ord_route_line_guard ON orders_executionroute;
DROP FUNCTION IF EXISTS orders_plant_line_guard();
DROP TRIGGER IF EXISTS ord_seq_guard ON orders_ordernumbersequence;
DROP FUNCTION IF EXISTS orders_sequence_guard();
DROP TRIGGER IF EXISTS ord_outbox_guard ON orders_executionoutbox;
DROP FUNCTION IF EXISTS orders_outbox_guard();
DROP TRIGGER IF EXISTS ord_split_insert_only ON orders_ordersplit;
DROP TRIGGER IF EXISTS ord_hist_insert_only ON orders_orderstatushistory;
DROP FUNCTION IF EXISTS orders_insert_only();
DROP TRIGGER IF EXISTS ord_req_guard ON orders_orderrequirement;
DROP FUNCTION IF EXISTS orders_requirement_guard();
DROP TRIGGER IF EXISTS ord_order_guard ON orders_productionorder;
DROP FUNCTION IF EXISTS orders_order_guard();
DROP FUNCTION IF EXISTS orders_line_in_plant(uuid, uuid);
"""


class Migration(migrations.Migration):
    dependencies = [("orders", "0001_initial")]

    operations = [
        migrations.RunSQL(COMPOSITE, COMPOSITE_REVERSE),
        migrations.RunSQL(GUARDS, GUARDS_REVERSE),
    ]
