"""Integridad de la ejecución en PostgreSQL (además de los servicios).

1. FK compuestas: planta, orden, lote, producto, causa y ejecución de la misma empresa.
2. Disparadores:
   - ejecución: nace ``running`` con la orden en ``in_progress`` y en su línea, con línea y área
     de la planta; transiciones ``running → paused|completed|aborted`` y
     ``paused → running|aborted``; ``completed`` y ``aborted`` son finales; los snapshots no
     cambian; no se elimina; la secuencia de eventos nunca retrocede.
   - lote: no se elimina y su identidad (empresa, planta, código, producto, receta) no cambia.
   - declaraciones y eventos: solo inserción, con la ejecución abierta. ``cycle_no`` obligatorio
     y dentro de ``planned_cycles`` en ejecuciones por baches y nulo en continuas; una corrección
     referencia una declaración normal de la misma ejecución y conserva su bache. La secuencia de
     eventos es consecutiva por ejecución.
   - pausas: se abren con la ejecución abierta; solo se cierran una vez; no se eliminan.
   - operadores: solo se cierra la vigencia; no se eliminan.
   - modo de línea: el equipo principal es de la misma línea.
   - destinos de ejecución (Sprint 06): crear, cambiar o eliminar el de una línea con una
     ejecución abierta, o el de su planta cuando la línea no tiene uno propio, se rechaza.
"""

from django.db import migrations

COMPOSITE = [
    ("productionrun", "exe_run_plant_fk", "plant_id, company_id", "organization_plant"),
    ("productionrun", "exe_run_order_fk", "order_id, company_id", "orders_productionorder"),
    ("productionrun", "exe_run_batch_fk", "batch_id, company_id", "execution_batch"),
    ("productionrun", "exe_run_product_fk", "product_id, company_id", "catalog_product"),
    (
        "productionrun",
        "exe_run_recipe_fk",
        "recipe_version_id, company_id",
        "recipes_recipeversion",
    ),
    (
        "productionrun",
        "exe_run_reason_fk",
        "end_reason_id, company_id",
        "execution_executionreason",
    ),
    ("batch", "exe_batch_plant_fk", "plant_id, company_id", "organization_plant"),
    ("batch", "exe_batch_product_fk", "product_id, company_id", "catalog_product"),
    ("batch", "exe_batch_recipe_fk", "recipe_version_id, company_id", "recipes_recipeversion"),
    ("batchnumbersequence", "exe_seq_plant_fk", "plant_id, company_id", "organization_plant"),
    ("lineexecutionconfig", "exe_linecfg_plant_fk", "plant_id, company_id", "organization_plant"),
    ("runoperatorassignment", "exe_op_run_fk", "run_id, company_id", "execution_productionrun"),
    ("runpause", "exe_pause_run_fk", "run_id, company_id", "execution_productionrun"),
    ("runpause", "exe_pause_reason_fk", "reason_id, company_id", "execution_executionreason"),
    ("productiondeclaration", "exe_decl_run_fk", "run_id, company_id", "execution_productionrun"),
    (
        "productiondeclaration",
        "exe_decl_reject_fk",
        "reject_reason_id, company_id",
        "execution_executionreason",
    ),
    (
        "productiondeclaration",
        "exe_decl_rework_fk",
        "rework_reason_id, company_id",
        "execution_executionreason",
    ),
    (
        "productiondeclaration",
        "exe_decl_correction_fk",
        "correction_reason_id, company_id",
        "execution_executionreason",
    ),
    ("executionevent", "exe_event_run_fk", "run_id, company_id", "execution_productionrun"),
]

FORWARD_KEYS = "\n".join(
    f"ALTER TABLE execution_{table} ADD CONSTRAINT {name} "
    f"FOREIGN KEY ({columns}) REFERENCES {target} (id, company_id);"
    for table, name, columns, target in COMPOSITE
)
REVERSE_KEYS = "\n".join(
    f"ALTER TABLE execution_{table} DROP CONSTRAINT {name};"
    for table, name, _columns, _target in reversed(COMPOSITE)
)

GUARDS = r"""
CREATE OR REPLACE FUNCTION execution_fail(message text, name text) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '%', message USING ERRCODE = 'check_violation', CONSTRAINT = name;
END;
$$;

CREATE OR REPLACE FUNCTION execution_run_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    ord record;
    ln record;
BEGIN
    IF TG_OP = 'DELETE' THEN
        PERFORM execution_fail('Una ejecución no se elimina.', 'exe_run_immutable');
    END IF;
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'running' OR NEW.next_event_seq < 1 THEN
            PERFORM execution_fail('Una ejecución nace en curso.', 'exe_run_transition');
        END IF;
        SELECT status, line_id, plant_id INTO ord
          FROM orders_productionorder WHERE id = NEW.order_id FOR SHARE;
        IF ord.status IS DISTINCT FROM 'in_progress' THEN
            PERFORM execution_fail('La orden debe estar en proceso.', 'exe_run_order_state');
        END IF;
        SELECT plant_id, area_id INTO ln FROM organization_productionline WHERE id = NEW.line_id;
        IF ord.line_id IS DISTINCT FROM NEW.line_id OR ln.plant_id IS DISTINCT FROM NEW.plant_id
           OR ln.area_id IS DISTINCT FROM NEW.area_id OR ord.plant_id IS DISTINCT FROM NEW.plant_id
        THEN
            PERFORM execution_fail('La línea no corresponde a la orden y su planta.',
                                   'exe_run_line_mismatch');
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.status IN ('completed', 'aborted') AND ROW(NEW.*) IS DISTINCT FROM ROW(OLD.*) THEN
        PERFORM execution_fail('Una ejecución terminada o abortada es inmutable.',
                               'exe_run_immutable');
    END IF;
    IF NEW.status IS DISTINCT FROM OLD.status AND NOT (
           (OLD.status = 'running' AND NEW.status IN ('paused', 'completed', 'aborted'))
        OR (OLD.status = 'paused' AND NEW.status IN ('running', 'aborted'))
    ) THEN
        PERFORM execution_fail(
            format('Transición de ejecución no válida: %s → %s.', OLD.status, NEW.status),
            'exe_run_transition');
    END IF;
    IF ROW(NEW.company_id, NEW.plant_id, NEW.area_id, NEW.line_id, NEW.order_id, NEW.batch_id,
           NEW.run_no, NEW.owner_mode, NEW.line_mode, NEW.cycle_capacity, NEW.planned_cycles,
           NEW.product_id, NEW.recipe_version_id, NEW.assigned_quantity, NEW.uom_id,
           NEW.shift_id, NEW.shift_date, NEW.shift_explicit_reason, NEW.timezone, NEW.snapshot,
           NEW.started_at, NEW.started_by_id, NEW.created_at)
       IS DISTINCT FROM
       ROW(OLD.company_id, OLD.plant_id, OLD.area_id, OLD.line_id, OLD.order_id, OLD.batch_id,
           OLD.run_no, OLD.owner_mode, OLD.line_mode, OLD.cycle_capacity, OLD.planned_cycles,
           OLD.product_id, OLD.recipe_version_id, OLD.assigned_quantity, OLD.uom_id,
           OLD.shift_id, OLD.shift_date, OLD.shift_explicit_reason, OLD.timezone, OLD.snapshot,
           OLD.started_at, OLD.started_by_id, OLD.created_at)
    THEN
        PERFORM execution_fail('El snapshot de inicio de la ejecución no cambia.',
                               'exe_run_snapshot');
    END IF;
    IF NEW.next_event_seq < OLD.next_event_seq THEN
        PERFORM execution_fail('La secuencia de eventos no retrocede.', 'exe_run_snapshot');
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER exe_run_guard
    BEFORE INSERT OR UPDATE OR DELETE ON execution_productionrun
    FOR EACH ROW EXECUTE FUNCTION execution_run_guard();

CREATE OR REPLACE FUNCTION execution_batch_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        PERFORM execution_fail('Un lote no se elimina.', 'exe_batch_immutable');
    END IF;
    IF ROW(NEW.company_id, NEW.plant_id, NEW.code, NEW.external_code, NEW.product_id,
           NEW.recipe_version_id, NEW.recipe_hash, NEW.created_at)
       IS DISTINCT FROM
       ROW(OLD.company_id, OLD.plant_id, OLD.code, OLD.external_code, OLD.product_id,
           OLD.recipe_version_id, OLD.recipe_hash, OLD.created_at) THEN
        PERFORM execution_fail('La identidad del lote no cambia.', 'exe_batch_immutable');
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER exe_batch_guard
    BEFORE UPDATE OR DELETE ON execution_batch
    FOR EACH ROW EXECUTE FUNCTION execution_batch_guard();

CREATE OR REPLACE FUNCTION execution_insert_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM execution_fail('Registro de solo inserción.', 'exe_insert_only');
    RETURN NULL;
END;
$$;

CREATE TRIGGER exe_decl_insert_only
    BEFORE UPDATE OR DELETE ON execution_productiondeclaration
    FOR EACH ROW EXECUTE FUNCTION execution_insert_only();
CREATE TRIGGER exe_event_insert_only
    BEFORE UPDATE OR DELETE ON execution_executionevent
    FOR EACH ROW EXECUTE FUNCTION execution_insert_only();

CREATE OR REPLACE FUNCTION execution_open_run(run uuid) RETURNS record
LANGUAGE plpgsql AS $$
DECLARE
    found record;
BEGIN
    SELECT status, line_mode, planned_cycles INTO found
      FROM execution_productionrun WHERE id = run FOR SHARE;
    IF found.status IS NULL OR found.status NOT IN ('running', 'paused') THEN
        PERFORM execution_fail('La ejecución no está abierta.', 'exe_run_not_open');
    END IF;
    RETURN found;
END;
$$;

CREATE OR REPLACE FUNCTION execution_declaration_insert() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    run record;
    original record;
BEGIN
    run := execution_open_run(NEW.run_id);
    IF NEW.kind = 'correction' THEN
        SELECT run_id, kind, cycle_no INTO original
          FROM execution_productiondeclaration WHERE id = NEW.corrects_id;
        IF original.run_id IS DISTINCT FROM NEW.run_id OR original.kind <> 'normal'
           OR original.cycle_no IS DISTINCT FROM NEW.cycle_no THEN
            PERFORM execution_fail(
                'La corrección referencia una declaración de la misma ejecución y su bache.',
                'exe_decl_correction');
        END IF;
    END IF;
    IF run.line_mode = 'cycles' THEN
        IF NEW.cycle_no IS NULL OR NEW.cycle_no < 1 OR NEW.cycle_no > run.planned_cycles THEN
            PERFORM execution_fail('El bache está fuera de los baches planeados.',
                                   'exe_decl_cycle_range');
        END IF;
    ELSIF NEW.cycle_no IS NOT NULL THEN
        PERFORM execution_fail('Una línea continua no declara baches.', 'exe_decl_cycle_range');
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER exe_decl_insert
    BEFORE INSERT ON execution_productiondeclaration
    FOR EACH ROW EXECUTE FUNCTION execution_declaration_insert();

CREATE OR REPLACE FUNCTION execution_event_insert() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    last integer;
BEGIN
    PERFORM 1 FROM execution_productionrun WHERE id = NEW.run_id FOR SHARE;
    SELECT COALESCE(max(seq), 0) INTO last FROM execution_executionevent WHERE run_id = NEW.run_id;
    IF NEW.seq <> last + 1 THEN
        PERFORM execution_fail('La secuencia de eventos es consecutiva por ejecución.',
                               'exe_event_seq_gap');
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER exe_event_insert
    BEFORE INSERT ON execution_executionevent
    FOR EACH ROW EXECUTE FUNCTION execution_event_insert();

CREATE OR REPLACE FUNCTION execution_pause_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        PERFORM execution_fail('Una pausa no se elimina.', 'exe_pause_immutable');
    END IF;
    IF TG_OP = 'INSERT' THEN
        PERFORM execution_open_run(NEW.run_id);
        IF NEW.ended_at IS NOT NULL THEN
            PERFORM execution_fail('Una pausa nueva está abierta.', 'exe_pause_immutable');
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.ended_at IS NOT NULL
       OR ROW(NEW.company_id, NEW.run_id, NEW.reason_id, NEW.comment, NEW.started_at,
              NEW.started_by_id, NEW.handover_pending)
          IS DISTINCT FROM
          ROW(OLD.company_id, OLD.run_id, OLD.reason_id, OLD.comment, OLD.started_at,
              OLD.started_by_id, OLD.handover_pending) THEN
        PERFORM execution_fail('Una pausa solo se cierra una vez.', 'exe_pause_immutable');
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER exe_pause_guard
    BEFORE INSERT OR UPDATE OR DELETE ON execution_runpause
    FOR EACH ROW EXECUTE FUNCTION execution_pause_guard();

CREATE OR REPLACE FUNCTION execution_operator_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        PERFORM execution_fail('Una asignación de operador no se elimina.', 'exe_op_immutable');
    END IF;
    IF OLD.assigned_to IS NOT NULL
       OR ROW(NEW.company_id, NEW.run_id, NEW.user_id, NEW.role, NEW.assigned_from,
              NEW.assigned_by_id)
          IS DISTINCT FROM
          ROW(OLD.company_id, OLD.run_id, OLD.user_id, OLD.role, OLD.assigned_from,
              OLD.assigned_by_id) THEN
        PERFORM execution_fail('Solo se cierra la vigencia de una asignación.', 'exe_op_immutable');
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER exe_op_guard
    BEFORE UPDATE OR DELETE ON execution_runoperatorassignment
    FOR EACH ROW EXECUTE FUNCTION execution_operator_guard();

CREATE OR REPLACE FUNCTION execution_linecfg_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    ln record;
BEGIN
    SELECT plant_id INTO ln FROM organization_productionline WHERE id = NEW.line_id;
    IF ln.plant_id IS DISTINCT FROM NEW.plant_id THEN
        PERFORM execution_fail('La línea no pertenece a la planta.', 'exe_linecfg_line');
    END IF;
    IF NEW.cycle_equipment_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM assets_equipment WHERE id = NEW.cycle_equipment_id AND line_id = NEW.line_id
    ) THEN
        PERFORM execution_fail('El equipo principal debe ser de la misma línea.',
                               'exe_linecfg_equipment');
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER exe_linecfg_guard
    BEFORE INSERT OR UPDATE ON execution_lineexecutionconfig
    FOR EACH ROW EXECUTE FUNCTION execution_linecfg_guard();

CREATE OR REPLACE FUNCTION execution_route_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    rows record;
BEGIN
    FOR rows IN
        SELECT r.plant_id, r.line_id FROM (
            SELECT OLD.plant_id, OLD.line_id WHERE TG_OP IN ('UPDATE', 'DELETE')
            UNION ALL
            SELECT NEW.plant_id, NEW.line_id WHERE TG_OP IN ('INSERT', 'UPDATE')
        ) AS r(plant_id, line_id)
    LOOP
        IF EXISTS (
            SELECT 1 FROM execution_productionrun run
             WHERE run.status IN ('running', 'paused')
               AND (
                    (rows.line_id IS NOT NULL AND run.line_id = rows.line_id)
                 OR (rows.line_id IS NULL AND run.plant_id = rows.plant_id
                     AND NOT EXISTS (
                         SELECT 1 FROM orders_executionroute own
                          WHERE own.line_id = run.line_id
                            AND own.id IS DISTINCT FROM COALESCE(NEW.id, OLD.id)))
               )
        ) THEN
            PERFORM execution_fail('La línea tiene una ejecución abierta.', 'exe_route_active_run');
        END IF;
    END LOOP;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER exe_route_guard
    BEFORE INSERT OR UPDATE OR DELETE ON orders_executionroute
    FOR EACH ROW EXECUTE FUNCTION execution_route_guard();
"""

GUARDS_REVERSE = """
DROP TRIGGER IF EXISTS exe_route_guard ON orders_executionroute;
DROP FUNCTION IF EXISTS execution_route_guard();
DROP TRIGGER IF EXISTS exe_linecfg_guard ON execution_lineexecutionconfig;
DROP FUNCTION IF EXISTS execution_linecfg_guard();
DROP TRIGGER IF EXISTS exe_op_guard ON execution_runoperatorassignment;
DROP FUNCTION IF EXISTS execution_operator_guard();
DROP TRIGGER IF EXISTS exe_pause_guard ON execution_runpause;
DROP FUNCTION IF EXISTS execution_pause_guard();
DROP TRIGGER IF EXISTS exe_event_insert ON execution_executionevent;
DROP FUNCTION IF EXISTS execution_event_insert();
DROP TRIGGER IF EXISTS exe_decl_insert ON execution_productiondeclaration;
DROP FUNCTION IF EXISTS execution_declaration_insert();
DROP FUNCTION IF EXISTS execution_open_run(uuid);
DROP TRIGGER IF EXISTS exe_event_insert_only ON execution_executionevent;
DROP TRIGGER IF EXISTS exe_decl_insert_only ON execution_productiondeclaration;
DROP FUNCTION IF EXISTS execution_insert_only();
DROP TRIGGER IF EXISTS exe_batch_guard ON execution_batch;
DROP FUNCTION IF EXISTS execution_batch_guard();
DROP TRIGGER IF EXISTS exe_run_guard ON execution_productionrun;
DROP FUNCTION IF EXISTS execution_run_guard();
DROP FUNCTION IF EXISTS execution_fail(text, text);
"""


class Migration(migrations.Migration):
    dependencies = [("execution", "0001_initial")]

    operations = [
        migrations.RunSQL(FORWARD_KEYS, REVERSE_KEYS),
        migrations.RunSQL(GUARDS, GUARDS_REVERSE),
    ]
