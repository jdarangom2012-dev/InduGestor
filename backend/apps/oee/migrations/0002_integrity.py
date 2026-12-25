"""Integridad del OEE en PostgreSQL (además de los servicios).

1. FK compuestas: planta y producto de la misma empresa.
2. Disparadores:
   - velocidad ideal: la línea es de la planta; no se elimina y solo se cierra una vez (poner
     ``effective_to``); cambiarla es crear otra.
   - snapshot: solo inserción. La línea (si la hay) es de la planta; reemplaza a lo sumo a un
     snapshot del mismo alcance, granularidad y periodo.
"""

from django.db import migrations

COMPOSITE = [
    ("idealrate", "oee_rate_plant_fk", "plant_id, company_id", "organization_plant"),
    ("idealrate", "oee_rate_product_fk", "product_id, company_id", "catalog_product"),
    ("oeesnapshot", "oee_snap_plant_fk", "plant_id, company_id", "organization_plant"),
]

FORWARD_KEYS = "\n".join(
    f"ALTER TABLE oee_{table} ADD CONSTRAINT {name} "
    f"FOREIGN KEY ({columns}) REFERENCES {target} (id, {columns.split(', ')[1]});"
    for table, name, columns, target in COMPOSITE
)
REVERSE_KEYS = "\n".join(
    f"ALTER TABLE oee_{table} DROP CONSTRAINT {name};"
    for table, name, _columns, _target in reversed(COMPOSITE)
)

GUARDS = r"""
CREATE OR REPLACE FUNCTION oee_fail(message text, name text) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '%', message USING ERRCODE = 'check_violation', CONSTRAINT = name;
END;
$$;

CREATE OR REPLACE FUNCTION oee_rate_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        PERFORM oee_fail('Una velocidad ideal no se elimina.', 'oee_rate_immutable');
    END IF;
    IF TG_OP = 'UPDATE' THEN
        IF OLD.effective_to IS NOT NULL OR NEW.effective_to IS NULL
           OR (to_jsonb(NEW) - 'effective_to') <> (to_jsonb(OLD) - 'effective_to') THEN
            PERFORM oee_fail('Una velocidad ideal no cambia: crea la siguiente.',
                             'oee_rate_immutable');
        END IF;
        RETURN NEW;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM organization_productionline
                    WHERE id = NEW.line_id AND plant_id = NEW.plant_id) THEN
        PERFORM oee_fail('La línea no es de la planta.', 'oee_rate_line');
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION oee_snapshot_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP <> 'INSERT' THEN
        PERFORM oee_fail('Un snapshot OEE es histórico: no se modifica ni se elimina.',
                         'oee_snap_immutable');
    END IF;
    IF NEW.line_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM organization_productionline WHERE id = NEW.line_id AND plant_id = NEW.plant_id
    ) THEN
        PERFORM oee_fail('La línea no es de la planta.', 'oee_snap_line');
    END IF;
    IF NEW.supersedes_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM oee_oeesnapshot s
         WHERE s.id = NEW.supersedes_id AND s.plant_id = NEW.plant_id
           AND s.line_id IS NOT DISTINCT FROM NEW.line_id AND s.scope = NEW.scope
           AND s.granularity = NEW.granularity AND s.period_key = NEW.period_key
    ) THEN
        PERFORM oee_fail('Solo se reemplaza un snapshot del mismo alcance y periodo.',
                         'oee_snap_supersedes');
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER oee_rate_guard
    BEFORE INSERT OR UPDATE OR DELETE ON oee_idealrate
    FOR EACH ROW EXECUTE FUNCTION oee_rate_guard();
CREATE TRIGGER oee_snapshot_guard
    BEFORE INSERT OR UPDATE OR DELETE ON oee_oeesnapshot
    FOR EACH ROW EXECUTE FUNCTION oee_snapshot_guard();
"""

DROP_GUARDS = r"""
DROP TRIGGER IF EXISTS oee_snapshot_guard ON oee_oeesnapshot;
DROP TRIGGER IF EXISTS oee_rate_guard ON oee_idealrate;
DROP FUNCTION IF EXISTS oee_snapshot_guard();
DROP FUNCTION IF EXISTS oee_rate_guard();
DROP FUNCTION IF EXISTS oee_fail(text, text);
"""


class Migration(migrations.Migration):
    dependencies = [("oee", "0001_initial")]

    operations = [
        migrations.RunSQL(FORWARD_KEYS, REVERSE_KEYS),
        migrations.RunSQL(GUARDS, DROP_GUARDS),
    ]
