"""Relaciones compuestas que faltaban (revisión 1 del PR 14).

- La secuencia de una orden y la de origen de un clon son de la misma empresa.
- Una secuencia de planta solo numera órdenes de esa planta (disparador).
- El mensaje de la bandeja de salida es de la misma planta que su orden.
"""

from django.conf import settings
from django.db import migrations, models

FORWARD = """
ALTER TABLE orders_productionorder
    ADD CONSTRAINT ord_order_sequence_same_company_fk
    FOREIGN KEY (sequence_id, company_id) REFERENCES orders_ordernumbersequence (id, company_id);
ALTER TABLE orders_ordernumbersequence
    ADD CONSTRAINT ord_seq_clone_same_company_fk
    FOREIGN KEY (cloned_from_id, company_id)
    REFERENCES orders_ordernumbersequence (id, company_id);
ALTER TABLE orders_executionoutbox
    ADD CONSTRAINT ord_outbox_order_same_plant_fk
    FOREIGN KEY (order_id, plant_id) REFERENCES orders_productionorder (id, plant_id);

CREATE OR REPLACE FUNCTION orders_order_sequence_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    seq_plant uuid;
    seq_scope text;
BEGIN
    IF NEW.sequence_id IS NULL THEN
        RETURN NEW;
    END IF;
    SELECT plant_id, scope INTO seq_plant, seq_scope
        FROM orders_ordernumbersequence WHERE id = NEW.sequence_id;
    IF seq_scope = 'plant' AND seq_plant IS DISTINCT FROM NEW.plant_id THEN
        RAISE EXCEPTION 'La secuencia de otra planta no numera esta orden.'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'ord_order_sequence_plant';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER ord_order_sequence_guard
    BEFORE INSERT OR UPDATE OF sequence_id, plant_id ON orders_productionorder
    FOR EACH ROW EXECUTE FUNCTION orders_order_sequence_guard();
"""

REVERSE = """
DROP TRIGGER IF EXISTS ord_order_sequence_guard ON orders_productionorder;
DROP FUNCTION IF EXISTS orders_order_sequence_guard();
ALTER TABLE orders_executionoutbox DROP CONSTRAINT ord_outbox_order_same_plant_fk;
ALTER TABLE orders_ordernumbersequence DROP CONSTRAINT ord_seq_clone_same_company_fk;
ALTER TABLE orders_productionorder DROP CONSTRAINT ord_order_sequence_same_company_fk;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0005_rotational_speed"),
        ("orders", "0002_integrity"),
        ("organization", "0006_line_area_key"),
        ("recipes", "0004_dual_control_out_of_hash"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddConstraint(
            model_name="ordernumbersequence",
            constraint=models.UniqueConstraint(
                fields=("id", "company"), name="ord_seq_id_company_uniq"
            ),
        ),
        migrations.AddConstraint(
            model_name="productionorder",
            constraint=models.UniqueConstraint(
                fields=("id", "plant"), name="ord_order_id_plant_uniq"
            ),
        ),
        migrations.RunSQL(FORWARD, REVERSE),
    ]
