"""Relaciones compuestas que faltaban (revisión 1 del PR 14).

FK compuestas para que PostgreSQL rechace, también con SQL directo:

- un archivo almacenado, un lote de reproceso o una orden existente/resultante de otra empresa;
- un archivo, una orden en staging o un mensaje de otro lote (aunque sea de la misma empresa);
- un clon de versión de otro perfil;
- el lote de importación de una orden, de otra empresa.

Y un disparador para que una equivalencia apunte a una unidad existente o a una planta o línea de
su misma empresa.
"""

from django.conf import settings
from django.db import migrations, models

FORWARD = """
ALTER TABLE imports_importprofileversion
    ADD CONSTRAINT imp_pver_clone_same_profile_fk
    FOREIGN KEY (cloned_from_id, profile_id) REFERENCES imports_importprofileversion (id, profile_id);
ALTER TABLE imports_importbatch
    ADD CONSTRAINT imp_batch_reprocess_same_company_fk
    FOREIGN KEY (reprocess_of_id, company_id) REFERENCES imports_importbatch (id, company_id);
ALTER TABLE imports_importfile
    ADD CONSTRAINT imp_file_stored_same_company_fk
    FOREIGN KEY (stored_id, company_id) REFERENCES imports_storedfile (id, company_id);
ALTER TABLE imports_stagedorder
    ADD CONSTRAINT imp_staged_file_same_batch_fk
    FOREIGN KEY (source_file_id, batch_id) REFERENCES imports_importfile (id, batch_id);
ALTER TABLE imports_stagedorder
    ADD CONSTRAINT imp_staged_target_same_company_fk
    FOREIGN KEY (target_order_id, company_id) REFERENCES orders_productionorder (id, company_id);
ALTER TABLE imports_stagedorder
    ADD CONSTRAINT imp_staged_result_same_company_fk
    FOREIGN KEY (result_order_id, company_id) REFERENCES orders_productionorder (id, company_id);
ALTER TABLE imports_stagedorderline
    ADD CONSTRAINT imp_sline_staged_same_batch_fk
    FOREIGN KEY (staged_order_id, batch_id) REFERENCES imports_stagedorder (id, batch_id);
ALTER TABLE imports_stagedorderline
    ADD CONSTRAINT imp_sline_file_same_batch_fk
    FOREIGN KEY (source_file_id, batch_id) REFERENCES imports_importfile (id, batch_id);
ALTER TABLE imports_importmessage
    ADD CONSTRAINT imp_msg_file_same_batch_fk
    FOREIGN KEY (file_id, batch_id) REFERENCES imports_importfile (id, batch_id);
ALTER TABLE imports_importmessage
    ADD CONSTRAINT imp_msg_staged_same_batch_fk
    FOREIGN KEY (staged_order_id, batch_id) REFERENCES imports_stagedorder (id, batch_id);
ALTER TABLE orders_productionorder
    ADD CONSTRAINT ord_order_batch_same_company_fk
    FOREIGN KEY (import_batch_id, company_id) REFERENCES imports_importbatch (id, company_id);

CREATE OR REPLACE FUNCTION imports_mapping_target_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.kind = 'unit' AND NOT EXISTS (
        SELECT 1 FROM catalog_unitofmeasure WHERE id = NEW.internal_id
    ) THEN
        RAISE EXCEPTION 'La unidad de la equivalencia no existe.'
            USING ERRCODE = 'foreign_key_violation', CONSTRAINT = 'imp_map_target_company';
    ELSIF NEW.kind = 'plant' AND NOT EXISTS (
        SELECT 1 FROM organization_plant
        WHERE id = NEW.internal_id AND company_id = NEW.company_id
    ) THEN
        RAISE EXCEPTION 'La planta de la equivalencia no es de la empresa.'
            USING ERRCODE = 'foreign_key_violation', CONSTRAINT = 'imp_map_target_company';
    ELSIF NEW.kind = 'line' AND NOT EXISTS (
        SELECT 1 FROM organization_productionline l
        JOIN organization_plant p ON p.id = l.plant_id
        WHERE l.id = NEW.internal_id AND p.company_id = NEW.company_id
    ) THEN
        RAISE EXCEPTION 'La línea de la equivalencia no es de la empresa.'
            USING ERRCODE = 'foreign_key_violation', CONSTRAINT = 'imp_map_target_company';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER imp_map_target_guard
    BEFORE INSERT OR UPDATE ON imports_codemapping
    FOR EACH ROW EXECUTE FUNCTION imports_mapping_target_guard();
"""

REVERSE = """
DROP TRIGGER IF EXISTS imp_map_target_guard ON imports_codemapping;
DROP FUNCTION IF EXISTS imports_mapping_target_guard();
ALTER TABLE orders_productionorder DROP CONSTRAINT ord_order_batch_same_company_fk;
ALTER TABLE imports_importmessage DROP CONSTRAINT imp_msg_staged_same_batch_fk;
ALTER TABLE imports_importmessage DROP CONSTRAINT imp_msg_file_same_batch_fk;
ALTER TABLE imports_stagedorderline DROP CONSTRAINT imp_sline_file_same_batch_fk;
ALTER TABLE imports_stagedorderline DROP CONSTRAINT imp_sline_staged_same_batch_fk;
ALTER TABLE imports_stagedorder DROP CONSTRAINT imp_staged_result_same_company_fk;
ALTER TABLE imports_stagedorder DROP CONSTRAINT imp_staged_target_same_company_fk;
ALTER TABLE imports_stagedorder DROP CONSTRAINT imp_staged_file_same_batch_fk;
ALTER TABLE imports_importfile DROP CONSTRAINT imp_file_stored_same_company_fk;
ALTER TABLE imports_importbatch DROP CONSTRAINT imp_batch_reprocess_same_company_fk;
ALTER TABLE imports_importprofileversion DROP CONSTRAINT imp_pver_clone_same_profile_fk;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("imports", "0002_integrity"),
        ("orders", "0003_composite_relations"),
        ("organization", "0006_line_area_key"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddConstraint(
            model_name="importfile",
            constraint=models.UniqueConstraint(
                fields=("id", "batch"), name="imp_file_id_batch_uniq"
            ),
        ),
        migrations.AddConstraint(
            model_name="importprofileversion",
            constraint=models.UniqueConstraint(
                fields=("id", "profile"), name="imp_pver_id_profile_uniq"
            ),
        ),
        migrations.AddConstraint(
            model_name="stagedorder",
            constraint=models.UniqueConstraint(
                fields=("id", "batch"), name="imp_staged_id_batch_uniq"
            ),
        ),
        migrations.AddConstraint(
            model_name="storedfile",
            constraint=models.UniqueConstraint(
                fields=("id", "company"), name="imp_store_id_company_uniq"
            ),
        ),
        migrations.RunSQL(FORWARD, REVERSE),
    ]
