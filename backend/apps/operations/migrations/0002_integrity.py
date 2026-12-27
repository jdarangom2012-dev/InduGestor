"""Integridad de la operación del sistema en PostgreSQL (además de los servicios).

- Acción de mantenimiento: solo inserción (ni se modifica ni se borra).
- Instantánea de salud: no se modifica (la retención de 30 días la borra).
- Notificación: solo cambian su lectura (una vez) y su envío por correo.
"""

from django.db import migrations

FORWARD = r"""
CREATE OR REPLACE FUNCTION ops_fail(message text, name text) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '%', message USING ERRCODE = 'check_violation', CONSTRAINT = name;
END;
$$;

CREATE OR REPLACE FUNCTION ops_maintenance_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM ops_fail('El registro de mantenimiento es inmutable.', 'ops_maint_immutable');
    RETURN NULL;
END;
$$;
CREATE TRIGGER ops_maintenance_guard BEFORE UPDATE OR DELETE ON operations_maintenanceaction
FOR EACH ROW EXECUTE FUNCTION ops_maintenance_guard();

CREATE OR REPLACE FUNCTION ops_snapshot_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM ops_fail('Una instantánea de salud no se modifica.', 'ops_health_immutable');
    RETURN NULL;
END;
$$;
CREATE TRIGGER ops_snapshot_guard BEFORE UPDATE ON operations_systemhealthsnapshot
FOR EACH ROW EXECUTE FUNCTION ops_snapshot_guard();

CREATE OR REPLACE FUNCTION ops_notification_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    mutable text[] := ARRAY['read_at', 'email_status', 'emailed_at'];
BEGIN
    IF (to_jsonb(NEW) - mutable) <> (to_jsonb(OLD) - mutable)
       OR (OLD.read_at IS NOT NULL AND NEW.read_at IS DISTINCT FROM OLD.read_at) THEN
        PERFORM ops_fail('De una notificación solo cambia su lectura o su correo.',
                         'ops_notif_immutable');
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER ops_notification_guard BEFORE UPDATE ON operations_notification
FOR EACH ROW EXECUTE FUNCTION ops_notification_guard();
"""

REVERSE = """
DROP TRIGGER IF EXISTS ops_notification_guard ON operations_notification;
DROP TRIGGER IF EXISTS ops_snapshot_guard ON operations_systemhealthsnapshot;
DROP TRIGGER IF EXISTS ops_maintenance_guard ON operations_maintenanceaction;
DROP FUNCTION IF EXISTS ops_notification_guard();
DROP FUNCTION IF EXISTS ops_snapshot_guard();
DROP FUNCTION IF EXISTS ops_maintenance_guard();
DROP FUNCTION IF EXISTS ops_fail(text, text);
"""


class Migration(migrations.Migration):
    dependencies = [("operations", "0001_initial")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
