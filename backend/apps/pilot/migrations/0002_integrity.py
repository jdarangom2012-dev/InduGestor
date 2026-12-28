"""Integridad del piloto en PostgreSQL (además de los servicios).

- Resultado, evento de incidencia y acta de aceptación: solo inserción.
- Ronda: solo cambia su estado, de «en curso» a «aceptada», y no se borra.
- Incidencia: no se borra; no cambian ronda, número, título, descripción ni autor.
- Problema conocido: no se borra.
- Resultado, incidencia y acta solo sobre una ronda en curso; un resultado y su incidencia son
  de la misma ronda.
- Un go exige el resumen sin incidencias S1/S2 abiertas ni escenarios fallidos, bloqueados o
  pendientes (la API lo calcula; aquí se comprueba el resumen guardado).
"""

from django.db import migrations

FORWARD = r"""
CREATE OR REPLACE FUNCTION pilot_fail(message text, name text) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '%', message USING ERRCODE = 'check_violation', CONSTRAINT = name;
END;
$$;

CREATE OR REPLACE FUNCTION pilot_immutable_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM pilot_fail(TG_ARGV[0], TG_ARGV[1]);
    RETURN NULL;
END;
$$;
CREATE TRIGGER pilot_result_guard BEFORE UPDATE OR DELETE ON pilot_pilotresult
FOR EACH ROW EXECUTE FUNCTION pilot_immutable_guard(
    'Un resultado del piloto no se modifica: registra uno nuevo.', 'pilot_result_immutable');
CREATE TRIGGER pilot_event_guard BEFORE UPDATE OR DELETE ON pilot_incidentevent
FOR EACH ROW EXECUTE FUNCTION pilot_immutable_guard(
    'La línea de tiempo de una incidencia es de solo inserción.', 'pilot_event_immutable');
CREATE TRIGGER pilot_acceptance_guard BEFORE UPDATE OR DELETE ON pilot_acceptancerecord
FOR EACH ROW EXECUTE FUNCTION pilot_immutable_guard(
    'El acta de aceptación es inmutable.', 'pilot_acceptance_immutable');
CREATE TRIGGER pilot_known_delete_guard BEFORE DELETE ON pilot_knownissue
FOR EACH ROW EXECUTE FUNCTION pilot_immutable_guard(
    'Un problema conocido no se borra: márcalo como corregido.', 'pilot_known_immutable');

CREATE OR REPLACE FUNCTION pilot_run_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        PERFORM pilot_fail('Una ronda de piloto no se borra.', 'pilot_run_immutable');
    END IF;
    IF (to_jsonb(NEW) - 'status') <> (to_jsonb(OLD) - 'status')
       OR (NEW.status <> OLD.status AND NOT (OLD.status = 'open' AND NEW.status = 'accepted')) THEN
        PERFORM pilot_fail('De una ronda solo cambia su estado, de «en curso» a «aceptada».',
                           'pilot_run_immutable');
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER pilot_run_guard BEFORE UPDATE OR DELETE ON pilot_pilotrun
FOR EACH ROW EXECUTE FUNCTION pilot_run_guard();

CREATE OR REPLACE FUNCTION pilot_incident_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    fixed text[] := ARRAY['run_id', 'number', 'title', 'description', 'opened_by_id', 'opened_at'];
    k text;
BEGIN
    IF TG_OP = 'DELETE' THEN
        PERFORM pilot_fail('Una incidencia no se borra.', 'pilot_incident_immutable');
    END IF;
    FOREACH k IN ARRAY fixed LOOP
        IF to_jsonb(NEW) -> k IS DISTINCT FROM to_jsonb(OLD) -> k THEN
            PERFORM pilot_fail('Ronda, número, título, descripción y autor de una incidencia no cambian.',
                               'pilot_incident_immutable');
        END IF;
    END LOOP;
    RETURN NEW;
END;
$$;
CREATE TRIGGER pilot_incident_guard BEFORE UPDATE OR DELETE ON pilot_incident
FOR EACH ROW EXECUTE FUNCTION pilot_incident_guard();

CREATE OR REPLACE FUNCTION pilot_open_run_check() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pilot_pilotrun r WHERE r.id = NEW.run_id AND r.status = 'open') THEN
        PERFORM pilot_fail('La ronda ya fue aceptada: no admite más registros.', 'pilot_run_closed');
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER pilot_result_open_run BEFORE INSERT ON pilot_pilotresult
FOR EACH ROW EXECUTE FUNCTION pilot_open_run_check();
CREATE TRIGGER pilot_incident_open_run BEFORE INSERT ON pilot_incident
FOR EACH ROW EXECUTE FUNCTION pilot_open_run_check();
CREATE TRIGGER pilot_acceptance_open_run BEFORE INSERT ON pilot_acceptancerecord
FOR EACH ROW EXECUTE FUNCTION pilot_open_run_check();

CREATE OR REPLACE FUNCTION pilot_result_incident_check() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.incident_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM pilot_incident i WHERE i.id = NEW.incident_id AND i.run_id = NEW.run_id
    ) THEN
        PERFORM pilot_fail('La incidencia es de otra ronda.', 'pilot_result_incident_run');
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER pilot_result_incident_check BEFORE INSERT ON pilot_pilotresult
FOR EACH ROW EXECUTE FUNCTION pilot_result_incident_check();

CREATE OR REPLACE FUNCTION pilot_go_check() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    s jsonb := NEW.summary;
BEGIN
    IF NEW.decision = 'go' AND (
        COALESCE((s ->> 'blocking_incidents')::int, 1) > 0
        OR COALESCE((s ->> 'failed')::int, 1) > 0
        OR COALESCE((s ->> 'blocked')::int, 1) > 0
        OR COALESCE((s ->> 'pending')::int, 1) > 0
    ) THEN
        PERFORM pilot_fail('Un go exige todos los escenarios aprobados y ninguna incidencia S1 o S2 abierta.',
                           'pilot_go_requirements');
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER pilot_go_check BEFORE INSERT ON pilot_acceptancerecord
FOR EACH ROW EXECUTE FUNCTION pilot_go_check();
"""

REVERSE = """
DROP TRIGGER IF EXISTS pilot_go_check ON pilot_acceptancerecord;
DROP TRIGGER IF EXISTS pilot_result_incident_check ON pilot_pilotresult;
DROP TRIGGER IF EXISTS pilot_acceptance_open_run ON pilot_acceptancerecord;
DROP TRIGGER IF EXISTS pilot_incident_open_run ON pilot_incident;
DROP TRIGGER IF EXISTS pilot_result_open_run ON pilot_pilotresult;
DROP TRIGGER IF EXISTS pilot_incident_guard ON pilot_incident;
DROP TRIGGER IF EXISTS pilot_run_guard ON pilot_pilotrun;
DROP TRIGGER IF EXISTS pilot_known_delete_guard ON pilot_knownissue;
DROP TRIGGER IF EXISTS pilot_acceptance_guard ON pilot_acceptancerecord;
DROP TRIGGER IF EXISTS pilot_event_guard ON pilot_incidentevent;
DROP TRIGGER IF EXISTS pilot_result_guard ON pilot_pilotresult;
DROP FUNCTION IF EXISTS pilot_go_check();
DROP FUNCTION IF EXISTS pilot_result_incident_check();
DROP FUNCTION IF EXISTS pilot_open_run_check();
DROP FUNCTION IF EXISTS pilot_incident_guard();
DROP FUNCTION IF EXISTS pilot_run_guard();
DROP FUNCTION IF EXISTS pilot_immutable_guard();
DROP FUNCTION IF EXISTS pilot_fail(text, text);
"""


class Migration(migrations.Migration):
    dependencies = [("pilot", "0001_initial")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
