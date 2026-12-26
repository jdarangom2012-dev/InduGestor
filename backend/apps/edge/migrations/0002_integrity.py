"""Integridad de la sincronización edge en PostgreSQL (además de los servicios).

1. FK compuestas: token, cursor, evento y conflicto son de la planta de su nodo.
2. Disparadores:
   - evento: solo inserción; la retención puede borrarlo.
   - conflicto: solo se resuelve una vez (estado, motivo, fecha y persona); el contenido recibido
     no cambia. ``existing_event`` solo pasa a NULL (retención del evento).
   - token: hash, prefijo, nodo y creación no cambian; revocar es definitivo.
   - cursor: el acuse nunca retrocede.
"""

from django.db import migrations

COMPOSITE = [
    ("edgenodetoken", "edge_token_node_plant_fk"),
    ("edgesynccursor", "edge_cursor_node_plant_fk"),
    ("edgeevent", "edge_event_node_plant_fk"),
    ("edgeconflict", "edge_conflict_node_plant_fk"),
]

FORWARD_KEYS = "\n".join(
    f"ALTER TABLE edge_{table} ADD CONSTRAINT {name} FOREIGN KEY (node_id, plant_id) "
    "REFERENCES assets_edgenodedefinition (id, plant_id);"
    for table, name in COMPOSITE
)
REVERSE_KEYS = "\n".join(
    f"ALTER TABLE edge_{table} DROP CONSTRAINT {name};" for table, name in reversed(COMPOSITE)
)

GUARDS = r"""
CREATE OR REPLACE FUNCTION edge_fail(message text, name text) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '%', message USING ERRCODE = 'check_violation', CONSTRAINT = name;
END;
$$;

CREATE OR REPLACE FUNCTION edge_event_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM edge_fail('Un evento edge recibido no se modifica.', 'edge_event_immutable');
    RETURN NULL;
END;
$$;
CREATE TRIGGER edge_event_guard BEFORE UPDATE ON edge_edgeevent
FOR EACH ROW EXECUTE FUNCTION edge_event_guard();

CREATE OR REPLACE FUNCTION edge_conflict_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    fixed text[] := ARRAY['status', 'reason', 'resolved_at', 'resolved_by_id',
                          'existing_event_id'];
BEGIN
    IF (to_jsonb(NEW) - fixed) <> (to_jsonb(OLD) - fixed) THEN
        PERFORM edge_fail('El contenido de un conflicto no cambia.', 'edge_conflict_immutable');
    END IF;
    IF NEW.existing_event_id IS DISTINCT FROM OLD.existing_event_id
       AND NEW.existing_event_id IS NOT NULL THEN
        PERFORM edge_fail('El evento guardado de un conflicto no cambia.',
                          'edge_conflict_immutable');
    END IF;
    IF OLD.status <> 'open' AND (NEW.status <> OLD.status OR NEW.reason <> OLD.reason
       OR NEW.resolved_at IS DISTINCT FROM OLD.resolved_at) THEN
        PERFORM edge_fail('Un conflicto resuelto no cambia.', 'edge_conflict_resolved');
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER edge_conflict_guard BEFORE UPDATE ON edge_edgeconflict
FOR EACH ROW EXECUTE FUNCTION edge_conflict_guard();

CREATE OR REPLACE FUNCTION edge_token_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    mutable text[] := ARRAY['revoked_at', 'revoked_by_id', 'last_used_at', 'created_by_id'];
BEGIN
    IF TG_OP = 'DELETE' THEN
        PERFORM edge_fail('Un token de nodo no se elimina: se revoca.', 'edge_token_immutable');
    END IF;
    IF (to_jsonb(NEW) - mutable) <> (to_jsonb(OLD) - mutable) THEN
        PERFORM edge_fail('Un token de nodo no cambia: genera otro.', 'edge_token_immutable');
    END IF;
    IF OLD.revoked_at IS NOT NULL AND NEW.revoked_at IS DISTINCT FROM OLD.revoked_at THEN
        PERFORM edge_fail('Revocar un token es definitivo.', 'edge_token_revoked');
    END IF;
    IF NEW.created_by_id IS DISTINCT FROM OLD.created_by_id AND NEW.created_by_id IS NOT NULL THEN
        PERFORM edge_fail('El autor de un token no cambia.', 'edge_token_immutable');
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER edge_token_guard BEFORE UPDATE OR DELETE ON edge_edgenodetoken
FOR EACH ROW EXECUTE FUNCTION edge_token_guard();

CREATE OR REPLACE FUNCTION edge_cursor_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.acked_sequence < OLD.acked_sequence THEN
        PERFORM edge_fail('El acuse de un nodo no retrocede.', 'edge_cursor_monotonic');
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER edge_cursor_guard BEFORE UPDATE ON edge_edgesynccursor
FOR EACH ROW EXECUTE FUNCTION edge_cursor_guard();
"""

REVERSE_GUARDS = """
DROP TRIGGER edge_cursor_guard ON edge_edgesynccursor;
DROP FUNCTION edge_cursor_guard();
DROP TRIGGER edge_token_guard ON edge_edgenodetoken;
DROP FUNCTION edge_token_guard();
DROP TRIGGER edge_conflict_guard ON edge_edgeconflict;
DROP FUNCTION edge_conflict_guard();
DROP TRIGGER edge_event_guard ON edge_edgeevent;
DROP FUNCTION edge_event_guard();
DROP FUNCTION edge_fail(text, text);
"""


class Migration(migrations.Migration):
    dependencies = [("edge", "0001_initial")]

    operations = [
        migrations.RunSQL(FORWARD_KEYS, REVERSE_KEYS),
        migrations.RunSQL(GUARDS, REVERSE_GUARDS),
    ]
