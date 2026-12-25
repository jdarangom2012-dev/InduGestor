"""Integridad de paros y calendario en PostgreSQL (además de los servicios).

1. FK compuestas: causa padre, causa de pausa, planta, ejecución, causa, evento corregido, estado
   automático y calendario de la misma empresa.
2. Disparadores:
   - causa: no se elimina; su empresa, su padre y su código no cambian. El nivel lo calcula la
     base (padre + 1, máximo 3) y el padre es de la misma empresa.
   - estado automático: solo inserción, salvo cerrar un estado abierto una vez. La línea es de la
     planta y el equipo, de la línea. Al insertarlo se marca ``conflict`` si se solapa con otro de
     la misma fuente y equipo (o línea): se marca, no se rechaza.
   - paro: no se elimina. Su origen y su inicio no cambian; la causa solo pasa de vacía a puesta
     (clasificar) y el fin, de vacío a puesto (terminar). ``superseded_by`` se pone una vez y
     congela el evento. Dos paros manuales vigentes de la misma línea no se solapan.
   - pausa de ejecución (Sprint 07): al pausar se crea el paro de la línea con la causa enlazada
     (o sin clasificar) y al reanudar se cierra. Las pausas que ya existían se copian una vez.
   - calendario: su empresa y planta no cambian y la versión solo sube. Descansos y excepciones
     son de solo inserción, salvo retirarlos una vez; su turno es de la planta del calendario.
"""

from django.db import migrations

COMPOSITE = [
    ("downtimereason", "dtm_reason_parent_fk", "parent_id, company_id", "downtime_downtimereason"),
    (
        "pausereasonlink",
        "dtm_link_exec_fk",
        "execution_reason_id, company_id",
        "execution_executionreason",
    ),
    ("pausereasonlink", "dtm_link_reason_fk", "reason_id, company_id", "downtime_downtimereason"),
    ("equipmentstateevent", "dtm_state_plant_fk", "plant_id, company_id", "organization_plant"),
    ("downtimeevent", "dtm_event_plant_fk", "plant_id, company_id", "organization_plant"),
    ("downtimeevent", "dtm_event_run_fk", "run_id, company_id", "execution_productionrun"),
    ("downtimeevent", "dtm_event_reason_fk", "reason_id, company_id", "downtime_downtimereason"),
    ("downtimeevent", "dtm_event_corrects_fk", "corrects_id, company_id", "downtime_downtimeevent"),
    (
        "downtimeevent",
        "dtm_event_superseded_fk",
        "superseded_by_id, company_id",
        "downtime_downtimeevent",
    ),
    (
        "downtimeevent",
        "dtm_event_state_fk",
        "state_event_id, company_id",
        "downtime_equipmentstateevent",
    ),
    ("productioncalendar", "dtm_cal_plant_fk", "plant_id, company_id", "organization_plant"),
    ("shiftbreak", "dtm_break_cal_fk", "calendar_id, company_id", "downtime_productioncalendar"),
    (
        "calendarexception",
        "dtm_exc_cal_fk",
        "calendar_id, company_id",
        "downtime_productioncalendar",
    ),
]

FORWARD_KEYS = "\n".join(
    f"ALTER TABLE downtime_{table} ADD CONSTRAINT {name} "
    f"FOREIGN KEY ({columns}) REFERENCES {target} (id, {columns.split(', ')[1]});"
    for table, name, columns, target in COMPOSITE
)
REVERSE_KEYS = "\n".join(
    f"ALTER TABLE downtime_{table} DROP CONSTRAINT {name};"
    for table, name, _columns, _target in reversed(COMPOSITE)
)

GUARDS = r"""
CREATE OR REPLACE FUNCTION downtime_fail(message text, name text) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '%', message USING ERRCODE = 'check_violation', CONSTRAINT = name;
END;
$$;

CREATE OR REPLACE FUNCTION downtime_line_in_plant(line uuid, plant uuid, equipment uuid)
RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM organization_productionline WHERE id = line AND plant_id = plant)
    THEN
        PERFORM downtime_fail('La línea no es de la planta.', 'dtm_line_plant');
    END IF;
    IF equipment IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM assets_equipment WHERE id = equipment AND line_id = line
    ) THEN
        PERFORM downtime_fail('El equipo no es de la línea.', 'dtm_equipment_line');
    END IF;
END;
$$;

CREATE OR REPLACE FUNCTION downtime_reason_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    parent_level integer;
BEGIN
    IF TG_OP = 'DELETE' THEN
        PERFORM downtime_fail('Una causa de paro no se elimina: desactívala.',
                              'dtm_reason_immutable');
    END IF;
    IF TG_OP = 'UPDATE' AND ROW(NEW.company_id, NEW.parent_id, lower(NEW.code))
       IS DISTINCT FROM ROW(OLD.company_id, OLD.parent_id, lower(OLD.code)) THEN
        PERFORM downtime_fail('La empresa, la causa padre y el código no cambian.',
                              'dtm_reason_immutable');
    END IF;
    IF NEW.parent_id IS NULL THEN
        NEW.level := 1;
    ELSE
        SELECT level INTO parent_level FROM downtime_downtimereason WHERE id = NEW.parent_id;
        IF parent_level >= 3 THEN
            PERFORM downtime_fail('El catálogo tiene como máximo 3 niveles.', 'dtm_reason_depth');
        END IF;
        NEW.level := parent_level + 1;
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION downtime_state_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        PERFORM downtime_fail('Un estado de equipo es histórico: no se elimina.',
                              'dtm_state_immutable');
    END IF;
    IF TG_OP = 'UPDATE' THEN
        IF OLD.ended_at IS NOT NULL OR NEW.ended_at IS NULL
           OR ROW(NEW.company_id, NEW.plant_id, NEW.line_id, NEW.equipment_id, NEW.state,
                  NEW.source, NEW.external_id, NEW.started_at, NEW.confidence, NEW.conflict,
                  NEW.received_at)
              IS DISTINCT FROM
              ROW(OLD.company_id, OLD.plant_id, OLD.line_id, OLD.equipment_id, OLD.state,
                  OLD.source, OLD.external_id, OLD.started_at, OLD.confidence, OLD.conflict,
                  OLD.received_at) THEN
            PERFORM downtime_fail('Un estado de equipo solo se cierra una vez.',
                                  'dtm_state_immutable');
        END IF;
        RETURN NEW;
    END IF;
    PERFORM downtime_line_in_plant(NEW.line_id, NEW.plant_id, NEW.equipment_id);
    PERFORM 1 FROM organization_productionline WHERE id = NEW.line_id FOR UPDATE;
    NEW.conflict := EXISTS (
        SELECT 1 FROM downtime_equipmentstateevent s
         WHERE s.line_id = NEW.line_id AND s.source = NEW.source
           AND s.equipment_id IS NOT DISTINCT FROM NEW.equipment_id
           AND tstzrange(s.started_at, s.ended_at, '[)')
               && tstzrange(NEW.started_at, NEW.ended_at, '[)')
    );
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION downtime_event_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        PERFORM downtime_fail('Un paro no se elimina: corrígelo.', 'dtm_event_immutable');
    END IF;
    IF TG_OP = 'UPDATE' THEN
        IF OLD.superseded_by_id IS NOT NULL THEN
            PERFORM downtime_fail('Un paro corregido no cambia.', 'dtm_event_immutable');
        END IF;
        IF ROW(NEW.company_id, NEW.plant_id, NEW.line_id, NEW.equipment_id, NEW.run_id,
               NEW.pause_id, NEW.state_event_id, NEW.source, NEW.started_at, NEW.corrects_id,
               NEW.correction_reason, NEW.created_by_id, NEW.created_at)
           IS DISTINCT FROM
           ROW(OLD.company_id, OLD.plant_id, OLD.line_id, OLD.equipment_id, OLD.run_id,
               OLD.pause_id, OLD.state_event_id, OLD.source, OLD.started_at, OLD.corrects_id,
               OLD.correction_reason, OLD.created_by_id, OLD.created_at) THEN
            PERFORM downtime_fail('El origen y el inicio de un paro no cambian.',
                                  'dtm_event_immutable');
        END IF;
        IF OLD.reason_id IS NOT NULL AND NEW.reason_id IS DISTINCT FROM OLD.reason_id THEN
            PERFORM downtime_fail('Un paro clasificado se corrige, no se reclasifica.',
                                  'dtm_event_classified');
        END IF;
        IF OLD.ended_at IS NOT NULL AND NEW.ended_at IS DISTINCT FROM OLD.ended_at THEN
            PERFORM downtime_fail('El fin de un paro se corrige, no se reescribe.',
                                  'dtm_event_ended');
        END IF;
    ELSE
        PERFORM downtime_line_in_plant(NEW.line_id, NEW.plant_id, NEW.equipment_id);
        IF NEW.run_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM execution_productionrun WHERE id = NEW.run_id AND line_id = NEW.line_id
        ) THEN
            PERFORM downtime_fail('La ejecución no es de la línea.', 'dtm_event_run_line');
        END IF;
    END IF;
    IF NEW.source = 'manual' AND NEW.superseded_by_id IS NULL THEN
        PERFORM 1 FROM organization_productionline WHERE id = NEW.line_id FOR UPDATE;
        IF EXISTS (
            SELECT 1 FROM downtime_downtimeevent e
             WHERE e.line_id = NEW.line_id AND e.source = 'manual' AND e.id <> NEW.id
               AND e.superseded_by_id IS NULL
               AND (NEW.corrects_id IS NULL OR e.id <> NEW.corrects_id)
               AND tstzrange(e.started_at, e.ended_at, '[)')
                   && tstzrange(NEW.started_at, NEW.ended_at, '[)')
        ) THEN
            PERFORM downtime_fail('Ya hay un paro manual de la línea en ese intervalo.',
                                  'dtm_event_overlap');
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION downtime_from_pause() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        INSERT INTO downtime_downtimeevent (
            id, company_id, plant_id, line_id, run_id, pause_id, source, reason_id,
            started_at, ended_at, comment, correction_reason, created_by_id, created_at
        )
        SELECT gen_random_uuid(), r.company_id, r.plant_id, r.line_id, r.id, NEW.id,
               'run_pause', l.reason_id, NEW.started_at, NEW.ended_at, NEW.comment, '',
               NEW.started_by_id, now()
          FROM execution_productionrun r
          LEFT JOIN downtime_pausereasonlink l ON l.execution_reason_id = NEW.reason_id
         WHERE r.id = NEW.run_id;
    ELSIF NEW.ended_at IS NOT NULL AND OLD.ended_at IS NULL THEN
        UPDATE downtime_downtimeevent SET ended_at = NEW.ended_at
         WHERE pause_id = NEW.id AND ended_at IS NULL AND superseded_by_id IS NULL;
    END IF;
    RETURN NULL;
END;
$$;

CREATE OR REPLACE FUNCTION downtime_calendar_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        PERFORM downtime_fail('Un calendario no se elimina.', 'dtm_cal_immutable');
    END IF;
    IF ROW(NEW.company_id, NEW.plant_id) IS DISTINCT FROM ROW(OLD.company_id, OLD.plant_id)
       OR NEW.version < OLD.version THEN
        PERFORM downtime_fail('La planta del calendario no cambia y su versión solo sube.',
                              'dtm_cal_immutable');
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION downtime_calendar_row_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    old_row jsonb;
    new_row jsonb;
BEGIN
    IF TG_OP = 'DELETE' THEN
        PERFORM downtime_fail('Una fila del calendario no se elimina: se retira.',
                              'dtm_cal_row_immutable');
    END IF;
    IF TG_OP = 'UPDATE' THEN
        old_row := to_jsonb(OLD) - 'removed_in';
        new_row := to_jsonb(NEW) - 'removed_in';
        IF old_row <> new_row OR OLD.removed_in IS NOT NULL OR NEW.removed_in IS NULL THEN
            PERFORM downtime_fail('Una fila del calendario solo se retira una vez.',
                                  'dtm_cal_row_immutable');
        END IF;
        RETURN NEW;
    END IF;
    IF NEW.shift_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM organization_shift s
          JOIN downtime_productioncalendar c ON c.plant_id = s.plant_id
         WHERE s.id = NEW.shift_id AND c.id = NEW.calendar_id
    ) THEN
        PERFORM downtime_fail('El turno no es de la planta del calendario.', 'dtm_cal_shift');
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER downtime_reason_guard
    BEFORE INSERT OR UPDATE OR DELETE ON downtime_downtimereason
    FOR EACH ROW EXECUTE FUNCTION downtime_reason_guard();
CREATE TRIGGER downtime_state_guard
    BEFORE INSERT OR UPDATE OR DELETE ON downtime_equipmentstateevent
    FOR EACH ROW EXECUTE FUNCTION downtime_state_guard();
CREATE TRIGGER downtime_event_guard
    BEFORE INSERT OR UPDATE OR DELETE ON downtime_downtimeevent
    FOR EACH ROW EXECUTE FUNCTION downtime_event_guard();
CREATE TRIGGER downtime_from_pause
    AFTER INSERT OR UPDATE OF ended_at ON execution_runpause
    FOR EACH ROW EXECUTE FUNCTION downtime_from_pause();
CREATE TRIGGER downtime_calendar_guard
    BEFORE UPDATE OR DELETE ON downtime_productioncalendar
    FOR EACH ROW EXECUTE FUNCTION downtime_calendar_guard();
CREATE TRIGGER downtime_break_guard
    BEFORE INSERT OR UPDATE OR DELETE ON downtime_shiftbreak
    FOR EACH ROW EXECUTE FUNCTION downtime_calendar_row_guard();
CREATE TRIGGER downtime_exception_guard
    BEFORE INSERT OR UPDATE OR DELETE ON downtime_calendarexception
    FOR EACH ROW EXECUTE FUNCTION downtime_calendar_row_guard();

-- Pausas que ya existían: un paro por pausa, con la causa enlazada si la hay (no hay enlaces aún).
INSERT INTO downtime_downtimeevent (
    id, company_id, plant_id, line_id, run_id, pause_id, source, reason_id,
    started_at, ended_at, comment, correction_reason, created_by_id, created_at
)
SELECT gen_random_uuid(), r.company_id, r.plant_id, r.line_id, r.id, p.id, 'run_pause', NULL,
       p.started_at, p.ended_at, p.comment, '',
       p.started_by_id, now()
  FROM execution_runpause p
  JOIN execution_productionrun r ON r.id = p.run_id;
"""

DROP_GUARDS = r"""
DROP TRIGGER IF EXISTS downtime_exception_guard ON downtime_calendarexception;
DROP TRIGGER IF EXISTS downtime_break_guard ON downtime_shiftbreak;
DROP TRIGGER IF EXISTS downtime_calendar_guard ON downtime_productioncalendar;
DROP TRIGGER IF EXISTS downtime_from_pause ON execution_runpause;
DROP TRIGGER IF EXISTS downtime_event_guard ON downtime_downtimeevent;
DROP TRIGGER IF EXISTS downtime_state_guard ON downtime_equipmentstateevent;
DROP TRIGGER IF EXISTS downtime_reason_guard ON downtime_downtimereason;
DROP FUNCTION IF EXISTS downtime_calendar_row_guard();
DROP FUNCTION IF EXISTS downtime_calendar_guard();
DROP FUNCTION IF EXISTS downtime_from_pause();
DROP FUNCTION IF EXISTS downtime_event_guard();
DROP FUNCTION IF EXISTS downtime_state_guard();
DROP FUNCTION IF EXISTS downtime_reason_guard();
DROP FUNCTION IF EXISTS downtime_line_in_plant(uuid, uuid, uuid);
DROP FUNCTION IF EXISTS downtime_fail(text, text);
DELETE FROM downtime_downtimeevent;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("downtime", "0001_initial"),
        ("execution", "0002_integrity"),
    ]

    operations = [
        migrations.RunSQL(FORWARD_KEYS, REVERSE_KEYS),
        migrations.RunSQL(GUARDS, DROP_GUARDS),
    ]
