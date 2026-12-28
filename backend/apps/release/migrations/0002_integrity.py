"""Integridad de liberación y respaldos en PostgreSQL (además de los servicios).

- Manifiesto y prueba de restauración: solo inserción.
- Respaldo: no se borra; solo cambia ``pruned_at`` una vez (cuando la retención borra el archivo).
- Una prueba de restauración «verificada» exige un respaldo completado.
"""

from django.db import migrations

FORWARD = r"""
CREATE OR REPLACE FUNCTION rel_fail(message text, name text) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '%', message USING ERRCODE = 'check_violation', CONSTRAINT = name;
END;
$$;

CREATE OR REPLACE FUNCTION rel_immutable_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM rel_fail(TG_ARGV[0], TG_ARGV[1]);
    RETURN NULL;
END;
$$;
CREATE TRIGGER rel_manifest_guard BEFORE UPDATE OR DELETE ON release_releasemanifest
FOR EACH ROW EXECUTE FUNCTION rel_immutable_guard(
    'El manifiesto de liberación es inmutable.', 'rel_manifest_immutable');
CREATE TRIGGER rel_restore_guard BEFORE UPDATE OR DELETE ON release_restoretest
FOR EACH ROW EXECUTE FUNCTION rel_immutable_guard(
    'La prueba de restauración es inmutable.', 'rel_restore_immutable');

CREATE OR REPLACE FUNCTION rel_backup_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        PERFORM rel_fail('Un respaldo registrado no se borra.', 'rel_backup_immutable');
    END IF;
    IF (to_jsonb(NEW) - 'pruned_at') <> (to_jsonb(OLD) - 'pruned_at')
       OR OLD.pruned_at IS NOT NULL THEN
        PERFORM rel_fail('De un respaldo solo se registra el retiro del archivo, una vez.',
                         'rel_backup_immutable');
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER rel_backup_guard BEFORE UPDATE OR DELETE ON release_backuprecord
FOR EACH ROW EXECUTE FUNCTION rel_backup_guard();

CREATE OR REPLACE FUNCTION rel_restore_backup_check() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.status = 'passed' AND NOT EXISTS (
        SELECT 1 FROM release_backuprecord b WHERE b.id = NEW.backup_id AND b.status = 'succeeded'
    ) THEN
        PERFORM rel_fail('Solo un respaldo completado puede quedar verificado.',
                         'rel_restore_backup_ok');
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER rel_restore_backup_check BEFORE INSERT ON release_restoretest
FOR EACH ROW EXECUTE FUNCTION rel_restore_backup_check();
"""

REVERSE = """
DROP TRIGGER IF EXISTS rel_restore_backup_check ON release_restoretest;
DROP TRIGGER IF EXISTS rel_backup_guard ON release_backuprecord;
DROP TRIGGER IF EXISTS rel_restore_guard ON release_restoretest;
DROP TRIGGER IF EXISTS rel_manifest_guard ON release_releasemanifest;
DROP FUNCTION IF EXISTS rel_restore_backup_check();
DROP FUNCTION IF EXISTS rel_backup_guard();
DROP FUNCTION IF EXISTS rel_immutable_guard();
DROP FUNCTION IF EXISTS rel_fail(text, text);
"""


class Migration(migrations.Migration):
    dependencies = [("release", "0001_initial")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
