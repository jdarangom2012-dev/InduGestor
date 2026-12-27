"""Integridad de los reportes en PostgreSQL (además de los servicios).

1. FK compuesta: la planta de un trabajo es de su empresa.
2. Disparadores:
   - definición: inmutable salvo retirarla (``is_active`` verdadero → falso); no se borra.
   - trabajo: identidad (empresa, planta, solicitante, definición, formato, parámetros,
     correlación, creación) inmutable; transiciones ``queued → running | cancelled``,
     ``running → succeeded | failed``, ``succeeded → expired``; sin cambio de estado solo se
     cuentan descargas de un trabajo listo; no se borra.
"""

from django.db import migrations

FORWARD = r"""
ALTER TABLE reports_reportjob ADD CONSTRAINT rep_job_plant_fk
    FOREIGN KEY (plant_id, company_id) REFERENCES organization_plant (id, company_id);

CREATE OR REPLACE FUNCTION rep_fail(message text, name text) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '%', message USING ERRCODE = 'check_violation', CONSTRAINT = name;
END;
$$;

CREATE OR REPLACE FUNCTION rep_definition_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        PERFORM rep_fail('Una definición de reporte no se borra.', 'rep_def_immutable');
    END IF;
    IF (to_jsonb(NEW) - 'is_active') <> (to_jsonb(OLD) - 'is_active')
       OR (NEW.is_active AND NOT OLD.is_active) THEN
        PERFORM rep_fail('Una definición de reporte es inmutable: publica otra versión.',
                         'rep_def_immutable');
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER rep_definition_guard BEFORE UPDATE OR DELETE ON reports_reportdefinition
FOR EACH ROW EXECUTE FUNCTION rep_definition_guard();

CREATE OR REPLACE FUNCTION rep_job_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    outcome text[] := ARRAY['status', 'row_count', 'output_id', 'output_name', 'output_size',
                            'output_sha256', 'error_code', 'error_message', 'started_at',
                            'finished_at', 'expires_at'];
    counters text[] := ARRAY['downloads', 'last_download_at'];
BEGIN
    IF TG_OP = 'DELETE' THEN
        PERFORM rep_fail('Un trabajo de reporte no se borra.', 'rep_job_immutable');
    END IF;
    IF (to_jsonb(NEW) - outcome - counters) <> (to_jsonb(OLD) - outcome - counters) THEN
        PERFORM rep_fail('La identidad de un trabajo de reporte no cambia.', 'rep_job_immutable');
    END IF;
    IF NEW.status = OLD.status THEN
        IF (to_jsonb(NEW) - counters) <> (to_jsonb(OLD) - counters)
           OR (NEW.status <> 'succeeded'
               AND (to_jsonb(NEW) <> to_jsonb(OLD)))
           OR NEW.downloads < OLD.downloads THEN
            PERFORM rep_fail('Solo se cuentan descargas de un reporte listo.',
                             'rep_job_transition');
        END IF;
        RETURN NEW;
    END IF;
    IF NOT ((OLD.status = 'queued' AND NEW.status IN ('running', 'cancelled'))
            OR (OLD.status = 'running' AND NEW.status IN ('succeeded', 'failed'))
            OR (OLD.status = 'succeeded' AND NEW.status = 'expired')) THEN
        PERFORM rep_fail('Transición de estado no permitida para el reporte.',
                         'rep_job_transition');
    END IF;
    IF NEW.status = 'expired'
       AND (to_jsonb(NEW) - 'status') <> (to_jsonb(OLD) - 'status') THEN
        PERFORM rep_fail('Vencer un reporte solo cambia su estado.', 'rep_job_transition');
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER rep_job_guard BEFORE UPDATE OR DELETE ON reports_reportjob
FOR EACH ROW EXECUTE FUNCTION rep_job_guard();
"""

REVERSE = """
DROP TRIGGER IF EXISTS rep_job_guard ON reports_reportjob;
DROP TRIGGER IF EXISTS rep_definition_guard ON reports_reportdefinition;
DROP FUNCTION IF EXISTS rep_job_guard();
DROP FUNCTION IF EXISTS rep_definition_guard();
DROP FUNCTION IF EXISTS rep_fail(text, text);
ALTER TABLE reports_reportjob DROP CONSTRAINT rep_job_plant_fk;
"""


class Migration(migrations.Migration):
    dependencies = [("reports", "0001_initial")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
