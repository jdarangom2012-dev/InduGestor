"""Integridad de calidad en PostgreSQL (además de los servicios).

1. FK compuestas: producto, plan, versión, planta, lote producido, ejecución, inspección, receta y
   material de la misma empresa.
2. Disparadores:
   - plan: no se elimina; su empresa, producto y etapa no cambian.
   - versión: solo se elimina en borrador; enviada o aprobada su contenido no cambia; transiciones
     borrador → enviada → aprobada → obsoleta y enviada → borrador (devolución).
   - parámetro: solo se crea, cambia o elimina con la versión en borrador.
   - inspección: no se elimina; su identidad y su copia del plan no cambian; completada es final.
     Al crearla, el lote es de la planta, la ejecución es del lote y la versión está aprobada, es
     del producto del lote y de la etapa indicada.
   - resultado y evidencia: solo inserción; un resultado nuevo exige la inspección abierta.
   - decisión: solo inserción; el lote es de la planta y ``previous_status`` es el estado vigente
     del lote (dos decisiones concurrentes no se pisan). Después de insertar copia el estado al
     lote y a los lotes de inventario de ese lote producido.
   - lote producido: ``quality_status`` solo lo cambia el disparador de decisiones.
   - no conformidad: no se elimina; su identidad no cambia; abierta → en tratamiento → cerrada
     (o abierta → cerrada con disposición); cerrada es final.
   - regla de secuencia: no se elimina; solo se desactiva. La línea es de la empresa.
   - limpieza: solo inserción; la línea es de la planta.
"""

from django.db import migrations

COMPOSITE = [
    ("qualitypolicy", "qlt_policy_plant_fk", "plant_id, company_id", "organization_plant"),
    ("qualityplan", "qlt_plan_product_fk", "product_id, company_id", "catalog_product"),
    ("qualityplanversion", "qlt_ver_plan_fk", "plan_id, company_id", "quality_qualityplan"),
    (
        "qualityparameter",
        "qlt_par_version_fk",
        "version_id, company_id",
        "quality_qualityplanversion",
    ),
    ("inspection", "qlt_ins_plant_fk", "plant_id, company_id", "organization_plant"),
    ("inspection", "qlt_ins_batch_fk", "batch_id, company_id", "execution_batch"),
    ("inspection", "qlt_ins_run_fk", "run_id, company_id", "execution_productionrun"),
    (
        "inspection",
        "qlt_ins_version_fk",
        "plan_version_id, company_id",
        "quality_qualityplanversion",
    ),
    (
        "inspectionresult",
        "qlt_res_inspection_fk",
        "inspection_id, company_id",
        "quality_inspection",
    ),
    (
        "inspectionevidence",
        "qlt_evi_inspection_fk",
        "inspection_id, company_id",
        "quality_inspection",
    ),
    ("qualitydecision", "qlt_dec_plant_fk", "plant_id, company_id", "organization_plant"),
    ("qualitydecision", "qlt_dec_batch_fk", "batch_id, company_id", "execution_batch"),
    ("qualitydecision", "qlt_dec_inspection_fk", "inspection_id, company_id", "quality_inspection"),
    ("nonconformance", "qlt_nc_plant_fk", "plant_id, company_id", "organization_plant"),
    ("nonconformance", "qlt_nc_batch_fk", "batch_id, company_id", "execution_batch"),
    ("nonconformance", "qlt_nc_inspection_fk", "inspection_id, company_id", "quality_inspection"),
    ("sequencerule", "qlt_rule_source_recipe_fk", "source_recipe_id, company_id", "recipes_recipe"),
    ("sequencerule", "qlt_rule_target_recipe_fk", "target_recipe_id, company_id", "recipes_recipe"),
    (
        "sequencerule",
        "qlt_rule_source_material_fk",
        "source_material_id, company_id",
        "catalog_material",
    ),
    ("cleaningrecord", "qlt_clean_plant_fk", "plant_id, company_id", "organization_plant"),
]

FORWARD_KEYS = "\n".join(
    f"ALTER TABLE quality_{table} ADD CONSTRAINT {name} "
    f"FOREIGN KEY ({columns}) REFERENCES {target} (id, {columns.split(', ')[1]});"
    for table, name, columns, target in COMPOSITE
)
REVERSE_KEYS = "\n".join(
    f"ALTER TABLE quality_{table} DROP CONSTRAINT {name};"
    for table, name, _columns, _target in reversed(COMPOSITE)
)

GUARDS = r"""
CREATE OR REPLACE FUNCTION quality_fail(message text, name text) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '%', message USING ERRCODE = 'check_violation', CONSTRAINT = name;
END;
$$;

CREATE OR REPLACE FUNCTION quality_insert_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM quality_fail('El registro es histórico: no se modifica ni se elimina.',
                         'qlt_insert_only');
    RETURN NULL;
END;
$$;

CREATE OR REPLACE FUNCTION quality_plan_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        PERFORM quality_fail('Un plan de calidad no se elimina.', 'qlt_plan_immutable');
    END IF;
    IF ROW(NEW.company_id, NEW.product_id, NEW.stage)
       IS DISTINCT FROM ROW(OLD.company_id, OLD.product_id, OLD.stage) THEN
        PERFORM quality_fail('La empresa, el producto y la etapa del plan no cambian.',
                             'qlt_plan_immutable');
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION quality_version_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.status <> 'draft' THEN
            PERFORM quality_fail('Solo se elimina una versión en borrador.', 'qlt_ver_frozen');
        END IF;
        RETURN OLD;
    END IF;
    IF ROW(NEW.company_id, NEW.plan_id, NEW.version_no)
       IS DISTINCT FROM ROW(OLD.company_id, OLD.plan_id, OLD.version_no) THEN
        PERFORM quality_fail('La identidad de la versión no cambia.', 'qlt_ver_frozen');
    END IF;
    IF OLD.status <> 'draft' AND ROW(NEW.frequency, NEW.frequency_value, NEW.effective_from,
           NEW.effective_to, NEW.change_summary, NEW.content_hash)
       IS DISTINCT FROM ROW(OLD.frequency, OLD.frequency_value, OLD.effective_from,
           OLD.effective_to, OLD.change_summary, OLD.content_hash) THEN
        PERFORM quality_fail('Una versión enviada o aprobada no cambia.', 'qlt_ver_frozen');
    END IF;
    IF NEW.status IS DISTINCT FROM OLD.status AND NOT (
           (OLD.status = 'draft' AND NEW.status = 'submitted')
        OR (OLD.status = 'submitted' AND NEW.status IN ('approved', 'draft'))
        OR (OLD.status = 'approved' AND NEW.status = 'obsolete')
    ) THEN
        PERFORM quality_fail('Transición de estado no permitida para la versión.',
                             'qlt_ver_transition');
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION quality_parameter_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    target uuid := CASE WHEN TG_OP = 'DELETE' THEN OLD.version_id ELSE NEW.version_id END;
BEGIN
    IF EXISTS (SELECT 1 FROM quality_qualityplanversion WHERE id = target AND status <> 'draft')
       OR (TG_OP = 'UPDATE' AND NEW.version_id <> OLD.version_id) THEN
        PERFORM quality_fail('Los parámetros de una versión enviada o aprobada no cambian.',
                             'qlt_ver_frozen');
    END IF;
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END;
$$;

CREATE OR REPLACE FUNCTION quality_inspection_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        PERFORM quality_fail('Una inspección no se elimina.', 'qlt_ins_immutable');
    END IF;
    IF TG_OP = 'INSERT' THEN
        IF NOT EXISTS (SELECT 1 FROM execution_batch
                        WHERE id = NEW.batch_id AND plant_id = NEW.plant_id) THEN
            PERFORM quality_fail('El lote no es de la planta de la inspección.', 'qlt_ins_batch');
        END IF;
        IF NEW.run_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM execution_productionrun WHERE id = NEW.run_id AND batch_id = NEW.batch_id
        ) THEN
            PERFORM quality_fail('La ejecución no es del lote.', 'qlt_ins_run');
        END IF;
        IF NOT EXISTS (
            SELECT 1 FROM quality_qualityplanversion v
              JOIN quality_qualityplan p ON p.id = v.plan_id
              JOIN execution_batch b ON b.id = NEW.batch_id
             WHERE v.id = NEW.plan_version_id AND v.status = 'approved'
               AND p.product_id = b.product_id AND p.stage = NEW.stage
        ) THEN
            PERFORM quality_fail('La versión del plan no está aprobada para este producto y etapa.',
                                 'qlt_ins_plan');
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.status = 'completed' THEN
        PERFORM quality_fail('Una inspección completada no cambia.', 'qlt_ins_immutable');
    END IF;
    IF ROW(NEW.company_id, NEW.plant_id, NEW.batch_id, NEW.run_id, NEW.plan_version_id,
           NEW.stage, NEW.plan_snapshot, NEW.sampling_time, NEW.inspector_id, NEW.cycle_no,
           NEW.sample_code)
       IS DISTINCT FROM
       ROW(OLD.company_id, OLD.plant_id, OLD.batch_id, OLD.run_id, OLD.plan_version_id,
           OLD.stage, OLD.plan_snapshot, OLD.sampling_time, OLD.inspector_id, OLD.cycle_no,
           OLD.sample_code) THEN
        PERFORM quality_fail('La identidad de la inspección no cambia.', 'qlt_ins_immutable');
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION quality_result_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM quality_inspection
                    WHERE id = NEW.inspection_id AND status = 'open') THEN
        PERFORM quality_fail('La inspección está completada: toma otra muestra.',
                             'qlt_res_inspection_open');
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION quality_decision_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    current_status text;
BEGIN
    SELECT quality_status INTO current_status FROM execution_batch
     WHERE id = NEW.batch_id AND plant_id = NEW.plant_id FOR UPDATE;
    IF current_status IS NULL THEN
        PERFORM quality_fail('El lote no es de la planta de la decisión.', 'qlt_dec_batch');
    END IF;
    IF current_status <> NEW.previous_status THEN
        PERFORM quality_fail('El estado de calidad del lote cambió; vuelve a consultarlo.',
                             'qlt_dec_stale');
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION quality_apply_decision() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    UPDATE execution_batch SET quality_status = NEW.status WHERE id = NEW.batch_id;
    UPDATE inventory_inventorylot
       SET status = CASE WHEN NEW.status = 'blocked' THEN 'blocked' ELSE 'available' END
     WHERE source_batch_id = NEW.batch_id;
    RETURN NULL;
END;
$$;

CREATE OR REPLACE FUNCTION quality_batch_status_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.quality_status IS DISTINCT FROM OLD.quality_status AND pg_trigger_depth() < 2 THEN
        PERFORM quality_fail('El estado de calidad del lote solo cambia con una decisión.',
                             'qlt_batch_status_direct');
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION quality_nonconformance_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        PERFORM quality_fail('Una no conformidad no se elimina.', 'qlt_nc_immutable');
    END IF;
    IF OLD.status = 'closed' THEN
        PERFORM quality_fail('Una no conformidad cerrada no cambia.', 'qlt_nc_immutable');
    END IF;
    IF ROW(NEW.company_id, NEW.plant_id, NEW.code, NEW.batch_id, NEW.inspection_id,
           NEW.severity, NEW.description, NEW.opened_by_id, NEW.created_at)
       IS DISTINCT FROM
       ROW(OLD.company_id, OLD.plant_id, OLD.code, OLD.batch_id, OLD.inspection_id,
           OLD.severity, OLD.description, OLD.opened_by_id, OLD.created_at) THEN
        PERFORM quality_fail('La identidad de la no conformidad no cambia.', 'qlt_nc_immutable');
    END IF;
    IF NEW.status IS DISTINCT FROM OLD.status AND NOT (
           (OLD.status = 'open' AND NEW.status IN ('in_treatment', 'closed'))
        OR (OLD.status = 'in_treatment' AND NEW.status = 'closed')
    ) THEN
        PERFORM quality_fail('Transición de estado no permitida para la no conformidad.',
                             'qlt_nc_transition');
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION quality_rule_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        PERFORM quality_fail('Una regla de secuencia no se elimina: desactívala.',
                             'qlt_rule_immutable');
    END IF;
    IF TG_OP = 'INSERT' THEN
        IF NEW.line_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM organization_productionline l
              JOIN organization_plant p ON p.id = l.plant_id
             WHERE l.id = NEW.line_id AND p.company_id = NEW.company_id
        ) THEN
            PERFORM quality_fail('La línea no es de la empresa de la regla.', 'qlt_rule_line');
        END IF;
        RETURN NEW;
    END IF;
    IF NOT (OLD.is_active AND NOT NEW.is_active) OR ROW(
           NEW.company_id, NEW.line_id, NEW.code, NEW.version_no, NEW.source_recipe_id,
           NEW.source_material_id, NEW.target_recipe_id, NEW.action, NEW.cleaning_valid_hours,
           NEW.description, NEW.created_by_id, NEW.created_at)
       IS DISTINCT FROM ROW(
           OLD.company_id, OLD.line_id, OLD.code, OLD.version_no, OLD.source_recipe_id,
           OLD.source_material_id, OLD.target_recipe_id, OLD.action, OLD.cleaning_valid_hours,
           OLD.description, OLD.created_by_id, OLD.created_at) THEN
        PERFORM quality_fail('Una regla de secuencia no cambia: crea su versión siguiente.',
                             'qlt_rule_immutable');
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION quality_cleaning_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM organization_productionline
                    WHERE id = NEW.line_id AND plant_id = NEW.plant_id) THEN
        PERFORM quality_fail('La línea no es de la planta de la limpieza.', 'qlt_clean_line');
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER quality_plan_guard
    BEFORE UPDATE OR DELETE ON quality_qualityplan
    FOR EACH ROW EXECUTE FUNCTION quality_plan_guard();
CREATE TRIGGER quality_version_guard
    BEFORE UPDATE OR DELETE ON quality_qualityplanversion
    FOR EACH ROW EXECUTE FUNCTION quality_version_guard();
CREATE TRIGGER quality_parameter_guard
    BEFORE INSERT OR UPDATE OR DELETE ON quality_qualityparameter
    FOR EACH ROW EXECUTE FUNCTION quality_parameter_guard();
CREATE TRIGGER quality_inspection_guard
    BEFORE INSERT OR UPDATE OR DELETE ON quality_inspection
    FOR EACH ROW EXECUTE FUNCTION quality_inspection_guard();
CREATE TRIGGER quality_result_insert_only
    BEFORE UPDATE OR DELETE ON quality_inspectionresult
    FOR EACH ROW EXECUTE FUNCTION quality_insert_only();
CREATE TRIGGER quality_result_guard
    BEFORE INSERT ON quality_inspectionresult
    FOR EACH ROW EXECUTE FUNCTION quality_result_guard();
CREATE TRIGGER quality_evidence_insert_only
    BEFORE UPDATE OR DELETE ON quality_inspectionevidence
    FOR EACH ROW EXECUTE FUNCTION quality_insert_only();
CREATE TRIGGER quality_decision_insert_only
    BEFORE UPDATE OR DELETE ON quality_qualitydecision
    FOR EACH ROW EXECUTE FUNCTION quality_insert_only();
CREATE TRIGGER quality_decision_guard
    BEFORE INSERT ON quality_qualitydecision
    FOR EACH ROW EXECUTE FUNCTION quality_decision_guard();
CREATE TRIGGER quality_apply_decision
    AFTER INSERT ON quality_qualitydecision
    FOR EACH ROW EXECUTE FUNCTION quality_apply_decision();
CREATE TRIGGER quality_batch_status_guard
    BEFORE UPDATE OF quality_status ON execution_batch
    FOR EACH ROW EXECUTE FUNCTION quality_batch_status_guard();
CREATE TRIGGER quality_nonconformance_guard
    BEFORE UPDATE OR DELETE ON quality_nonconformance
    FOR EACH ROW EXECUTE FUNCTION quality_nonconformance_guard();
CREATE TRIGGER quality_rule_guard
    BEFORE INSERT OR UPDATE OR DELETE ON quality_sequencerule
    FOR EACH ROW EXECUTE FUNCTION quality_rule_guard();
CREATE TRIGGER quality_cleaning_insert_only
    BEFORE UPDATE OR DELETE ON quality_cleaningrecord
    FOR EACH ROW EXECUTE FUNCTION quality_insert_only();
CREATE TRIGGER quality_cleaning_guard
    BEFORE INSERT ON quality_cleaningrecord
    FOR EACH ROW EXECUTE FUNCTION quality_cleaning_guard();
"""

DROP_GUARDS = r"""
DROP TRIGGER IF EXISTS quality_cleaning_guard ON quality_cleaningrecord;
DROP TRIGGER IF EXISTS quality_cleaning_insert_only ON quality_cleaningrecord;
DROP TRIGGER IF EXISTS quality_rule_guard ON quality_sequencerule;
DROP TRIGGER IF EXISTS quality_nonconformance_guard ON quality_nonconformance;
DROP TRIGGER IF EXISTS quality_batch_status_guard ON execution_batch;
DROP TRIGGER IF EXISTS quality_apply_decision ON quality_qualitydecision;
DROP TRIGGER IF EXISTS quality_decision_guard ON quality_qualitydecision;
DROP TRIGGER IF EXISTS quality_decision_insert_only ON quality_qualitydecision;
DROP TRIGGER IF EXISTS quality_evidence_insert_only ON quality_inspectionevidence;
DROP TRIGGER IF EXISTS quality_result_guard ON quality_inspectionresult;
DROP TRIGGER IF EXISTS quality_result_insert_only ON quality_inspectionresult;
DROP TRIGGER IF EXISTS quality_inspection_guard ON quality_inspection;
DROP TRIGGER IF EXISTS quality_parameter_guard ON quality_qualityparameter;
DROP TRIGGER IF EXISTS quality_version_guard ON quality_qualityplanversion;
DROP TRIGGER IF EXISTS quality_plan_guard ON quality_qualityplan;
DROP FUNCTION IF EXISTS quality_cleaning_guard();
DROP FUNCTION IF EXISTS quality_rule_guard();
DROP FUNCTION IF EXISTS quality_nonconformance_guard();
DROP FUNCTION IF EXISTS quality_batch_status_guard();
DROP FUNCTION IF EXISTS quality_apply_decision();
DROP FUNCTION IF EXISTS quality_decision_guard();
DROP FUNCTION IF EXISTS quality_result_guard();
DROP FUNCTION IF EXISTS quality_inspection_guard();
DROP FUNCTION IF EXISTS quality_parameter_guard();
DROP FUNCTION IF EXISTS quality_version_guard();
DROP FUNCTION IF EXISTS quality_plan_guard();
DROP FUNCTION IF EXISTS quality_insert_only();
DROP FUNCTION IF EXISTS quality_fail(text, text);
"""


class Migration(migrations.Migration):
    dependencies = [
        ("quality", "0001_initial"),
        ("inventory", "0002_integrity"),
    ]

    operations = [
        migrations.RunSQL(FORWARD_KEYS, REVERSE_KEYS),
        migrations.RunSQL(GUARDS, DROP_GUARDS),
    ]
