"""Integridad de las integraciones en PostgreSQL (además de los servicios).

1. Secuencia ``integrations_message_seq`` para el cursor de salida.
2. FK compuestas: llave, mapeo, mensaje, intento, dead-letter, suscripción y archivo son de la
   empresa de su integración; el mensaje con planta, de una planta de esa empresa.
3. Disparadores:
   - mapeo: definición, tipo, versión e integración no cambian; publicado o retirado no vuelve
     atrás (``draft → published → retired``) y solo se borra un borrador.
   - mensaje: identidad (integración, dirección, tipo, sistema, identificador, claves, contenido,
     correlación, secuencia) inmutable; un estado final no cambia, salvo ``delivered`` o
     ``available`` → ``confirmed`` (conciliación).
   - intento y firma usada: solo inserción (la retención los borra en cascada).
   - dead-letter: se resuelve una sola vez.
   - llave: hash, prefijo, integración y creación no cambian; revocar es definitivo; no se borra.
"""

from django.db import migrations

COMPOSITE = [
    ("integrationkey", "integration_id", "int_key_integration_fk"),
    ("mappingprofile", "integration_id", "int_map_integration_fk"),
    ("integrationmessage", "integration_id", "int_msg_integration_fk"),
    ("webhooksubscription", "integration_id", "int_sub_integration_fk"),
    ("integrationfile", "integration_id", "int_file_integration_fk"),
]

FORWARD_KEYS = (
    "\n".join(
        f"ALTER TABLE integrations_{table} ADD CONSTRAINT {name} FOREIGN KEY ({column}, company_id) "
        "REFERENCES integrations_integrationdefinition (id, company_id);"
        for table, column, name in COMPOSITE
    )
    + """
ALTER TABLE integrations_integrationmessage ADD CONSTRAINT int_msg_plant_fk
    FOREIGN KEY (plant_id, company_id) REFERENCES organization_plant (id, company_id);
ALTER TABLE integrations_integrationdefinition ADD CONSTRAINT int_def_plant_fk
    FOREIGN KEY (plant_id, company_id) REFERENCES organization_plant (id, company_id);
ALTER TABLE integrations_deliveryattempt ADD CONSTRAINT int_att_message_fk
    FOREIGN KEY (message_id, company_id) REFERENCES integrations_integrationmessage (id, company_id)
    ON DELETE CASCADE;
ALTER TABLE integrations_deadletter ADD CONSTRAINT int_dl_message_fk
    FOREIGN KEY (message_id, company_id) REFERENCES integrations_integrationmessage (id, company_id)
    ON DELETE CASCADE;
ALTER TABLE integrations_integrationmessage ADD CONSTRAINT int_msg_mapping_fk
    FOREIGN KEY (mapping_id, company_id) REFERENCES integrations_mappingprofile (id, company_id);
"""
)
REVERSE_KEYS = """
ALTER TABLE integrations_integrationmessage DROP CONSTRAINT int_msg_mapping_fk;
ALTER TABLE integrations_deadletter DROP CONSTRAINT int_dl_message_fk;
ALTER TABLE integrations_deliveryattempt DROP CONSTRAINT int_att_message_fk;
ALTER TABLE integrations_integrationdefinition DROP CONSTRAINT int_def_plant_fk;
ALTER TABLE integrations_integrationmessage DROP CONSTRAINT int_msg_plant_fk;
""" + "\n".join(
    f"ALTER TABLE integrations_{table} DROP CONSTRAINT {name};"
    for table, _column, name in reversed(COMPOSITE)
)

GUARDS = r"""
CREATE SEQUENCE IF NOT EXISTS integrations_message_seq;

CREATE OR REPLACE FUNCTION int_fail(message text, name text) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '%', message USING ERRCODE = 'check_violation', CONSTRAINT = name;
END;
$$;

CREATE OR REPLACE FUNCTION int_mapping_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    mutable text[] := ARRAY['status', 'published_at', 'published_by_id', 'retired_at',
                            'definition', 'change_summary', 'created_by_id'];
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.status <> 'draft' THEN
            PERFORM int_fail('Solo se borra un mapeo en borrador.', 'int_map_immutable');
        END IF;
        RETURN OLD;
    END IF;
    IF (to_jsonb(NEW) - mutable) <> (to_jsonb(OLD) - mutable) THEN
        PERFORM int_fail('La identidad de un mapeo no cambia.', 'int_map_immutable');
    END IF;
    IF OLD.status <> 'draft' AND (NEW.definition IS DISTINCT FROM OLD.definition
       OR NEW.change_summary IS DISTINCT FROM OLD.change_summary) THEN
        PERFORM int_fail('Un mapeo publicado no se edita: crea otra versión.', 'int_map_immutable');
    END IF;
    IF NOT (NEW.status = OLD.status
            OR (OLD.status = 'draft' AND NEW.status = 'published')
            OR (OLD.status = 'published' AND NEW.status = 'retired')) THEN
        PERFORM int_fail('Transición de mapeo no permitida.', 'int_map_transition');
    END IF;
    IF OLD.status <> 'draft' AND (NEW.published_at IS DISTINCT FROM OLD.published_at
       OR NEW.published_by_id IS DISTINCT FROM OLD.published_by_id) THEN
        PERFORM int_fail('La publicación de un mapeo no cambia.', 'int_map_immutable');
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER int_mapping_guard BEFORE UPDATE OR DELETE ON integrations_mappingprofile
FOR EACH ROW EXECUTE FUNCTION int_mapping_guard();

CREATE OR REPLACE FUNCTION int_message_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    fixed text[] := ARRAY['id', 'seq', 'company_id', 'integration_id', 'direction',
                          'message_type', 'source', 'system', 'external_id', 'idempotency_key',
                          'revision', 'payload_sha256', 'correlation_id', 'received_at',
                          'duplicate_of_id'];
    name text;
BEGIN
    FOREACH name IN ARRAY fixed LOOP
        IF to_jsonb(NEW) -> name IS DISTINCT FROM to_jsonb(OLD) -> name THEN
            PERFORM int_fail('La identidad de un mensaje no cambia.', 'int_msg_immutable');
        END IF;
    END LOOP;
    IF NEW.payload_ref_id IS DISTINCT FROM OLD.payload_ref_id AND NEW.payload_ref_id IS NOT NULL THEN
        PERFORM int_fail('El contenido de un mensaje no cambia.', 'int_msg_immutable');
    END IF;
    IF OLD.status IN ('processed', 'conflict', 'confirmed', 'cancelled')
       AND to_jsonb(NEW) - 'payload_ref_id' <> to_jsonb(OLD) - 'payload_ref_id' THEN
        PERFORM int_fail('Un mensaje terminado no cambia.', 'int_msg_final');
    END IF;
    IF OLD.status = 'delivered' AND NEW.status <> OLD.status AND NEW.status <> 'confirmed' THEN
        PERFORM int_fail('Un mensaje entregado solo pasa a confirmado.', 'int_msg_final');
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER int_message_guard BEFORE UPDATE ON integrations_integrationmessage
FOR EACH ROW EXECUTE FUNCTION int_message_guard();

CREATE OR REPLACE FUNCTION int_append_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM int_fail('Registro de solo inserción.', TG_ARGV[0]);
    RETURN NULL;
END;
$$;
CREATE TRIGGER int_attempt_guard BEFORE UPDATE ON integrations_deliveryattempt
FOR EACH ROW EXECUTE FUNCTION int_append_only('int_att_immutable');
CREATE TRIGGER int_nonce_guard BEFORE UPDATE ON integrations_replaynonce
FOR EACH ROW EXECUTE FUNCTION int_append_only('int_nonce_immutable');

CREATE OR REPLACE FUNCTION int_dead_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    mutable text[] := ARRAY['resolution', 'resolved_at', 'resolved_by_id', 'resolution_reason'];
BEGIN
    IF (to_jsonb(NEW) - mutable) <> (to_jsonb(OLD) - mutable) THEN
        PERFORM int_fail('Un dead-letter no cambia.', 'int_dl_immutable');
    END IF;
    IF OLD.resolved_at IS NOT NULL THEN
        PERFORM int_fail('Un dead-letter resuelto no cambia.', 'int_dl_resolved');
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER int_dead_guard BEFORE UPDATE ON integrations_deadletter
FOR EACH ROW EXECUTE FUNCTION int_dead_guard();

CREATE OR REPLACE FUNCTION int_key_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    mutable text[] := ARRAY['revoked_at', 'revoked_by_id', 'last_used_at', 'created_by_id'];
BEGIN
    IF TG_OP = 'DELETE' THEN
        PERFORM int_fail('Una llave de integración no se elimina: se revoca.', 'int_key_immutable');
    END IF;
    IF (to_jsonb(NEW) - mutable) <> (to_jsonb(OLD) - mutable) THEN
        PERFORM int_fail('Una llave de integración no cambia.', 'int_key_immutable');
    END IF;
    IF OLD.revoked_at IS NOT NULL AND NEW.revoked_at IS DISTINCT FROM OLD.revoked_at THEN
        PERFORM int_fail('Revocar una llave es definitivo.', 'int_key_revoked');
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER int_key_guard BEFORE UPDATE OR DELETE ON integrations_integrationkey
FOR EACH ROW EXECUTE FUNCTION int_key_guard();
"""

REVERSE_GUARDS = """
DROP TRIGGER IF EXISTS int_key_guard ON integrations_integrationkey;
DROP TRIGGER IF EXISTS int_dead_guard ON integrations_deadletter;
DROP TRIGGER IF EXISTS int_nonce_guard ON integrations_replaynonce;
DROP TRIGGER IF EXISTS int_attempt_guard ON integrations_deliveryattempt;
DROP TRIGGER IF EXISTS int_message_guard ON integrations_integrationmessage;
DROP TRIGGER IF EXISTS int_mapping_guard ON integrations_mappingprofile;
DROP FUNCTION IF EXISTS int_key_guard();
DROP FUNCTION IF EXISTS int_dead_guard();
DROP FUNCTION IF EXISTS int_append_only();
DROP FUNCTION IF EXISTS int_message_guard();
DROP FUNCTION IF EXISTS int_mapping_guard();
DROP FUNCTION IF EXISTS int_fail(text, text);
DROP SEQUENCE IF EXISTS integrations_message_seq;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("integrations", "0001_initial"),
        ("organization", "0006_line_area_key"),
    ]

    operations = [
        migrations.RunSQL(FORWARD_KEYS, REVERSE_KEYS),
        migrations.RunSQL(GUARDS, REVERSE_GUARDS),
    ]
