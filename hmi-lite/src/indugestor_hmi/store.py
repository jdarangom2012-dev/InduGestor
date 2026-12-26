"""Base local SQLite del nodo (ADR-0006). Un único proceso es dueño del archivo."""

from __future__ import annotations

import json
import math
import sqlite3
import threading
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 5
ROLE_CHECK = "role IN ('engineering', 'supervisor', 'operator', 'viewer')"
DRIVER_CHECK = "driver IN ('simulator', 'modbus_tcp', 'opcua')"

# Índices y disparador de muestras: se crean después de migrar, porque una base anterior a la
# v3 no tiene la columna tag_key.
SAMPLE_DDL = """
CREATE INDEX IF NOT EXISTS sample_tag_key ON tag_sample (tag_key, source_ts);
CREATE INDEX IF NOT EXISTS sample_received ON tag_sample (received_ts);
CREATE TRIGGER IF NOT EXISTS sample_no_update BEFORE UPDATE ON tag_sample
BEGIN SELECT RAISE(ABORT, 'tag_sample es de solo inserción'); END;
"""

ALARM_EVENT_FIELDS = (
    "rule_id",
    "rule_code",
    "tag_code",
    "kind",
    "state_after",
    "severity",
    "message",
    "value",
    "actor",
    "comment",
    "at",
)
ALARM_EVENT_INSERT = (
    "INSERT INTO alarm_event (rule_id, rule_code, tag_code, kind, state_after, severity, message, "
    "value, actor, comment, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)

SAMPLE_COLUMNS = (
    "id, tag_id, tag_key, tag_code, value, quality, reason, source_ts, received_ts, sequence"
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL);

CREATE TABLE IF NOT EXISTS edge_node (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    public_id TEXT NOT NULL UNIQUE,
    installation_id TEXT NOT NULL,
    name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
    version TEXT NOT NULL,
    created_at TEXT NOT NULL,
    started_at TEXT,
    start_count INTEGER NOT NULL DEFAULT 0 CHECK (start_count >= 0)
);

CREATE TABLE IF NOT EXISTS simulator_scenario (
    id TEXT PRIMARY KEY,
    code TEXT NOT NULL CHECK (length(code) BETWEEN 1 AND 64),
    name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
    seed INTEGER NOT NULL,
    epoch TEXT NOT NULL,
    faults TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(faults) AND json_type(faults) = 'array'),
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS scenario_code ON simulator_scenario (lower(code));

CREATE TABLE IF NOT EXISTS device (
    id TEXT PRIMARY KEY,
    code TEXT NOT NULL CHECK (length(code) BETWEEN 1 AND 64),
    name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
    driver TEXT NOT NULL CHECK (driver IN ('simulator', 'modbus_tcp', 'opcua')),
    endpoint_profile TEXT NOT NULL DEFAULT '{}'
        CHECK (json_valid(endpoint_profile) AND json_type(endpoint_profile) = 'object'),
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS device_code ON device (lower(code));

CREATE TABLE IF NOT EXISTS tag (
    id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL REFERENCES device (id) ON DELETE RESTRICT,
    code TEXT NOT NULL CHECK (length(code) BETWEEN 1 AND 64),
    name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
    address TEXT NOT NULL CHECK (length(address) BETWEEN 1 AND 200),
    data_type TEXT NOT NULL CHECK (data_type IN ('bool', 'int', 'float', 'string')),
    access TEXT NOT NULL DEFAULT 'read_only' CHECK (access IN ('read_only', 'read_write')),
    scale TEXT NOT NULL DEFAULT '1',
    offset TEXT NOT NULL DEFAULT '0',
    unit TEXT CHECK (unit IS NULL OR length(unit) <= 20),
    poll_interval_ms INTEGER NOT NULL CHECK (poll_interval_ms BETWEEN 100 AND 3600000),
    deadband TEXT NOT NULL DEFAULT '0',
    min_value TEXT,
    max_value TEXT,
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK (CAST(scale AS REAL) <> 0),
    CHECK (CAST(deadband AS REAL) >= 0),
    CHECK (min_value IS NULL OR max_value IS NULL OR CAST(min_value AS REAL) < CAST(max_value AS REAL))
);
CREATE UNIQUE INDEX IF NOT EXISTS tag_code ON tag (lower(code));
CREATE INDEX IF NOT EXISTS tag_device ON tag (device_id);

-- Clave entera por tag para el índice de muestras (nunca se reutiliza, aunque se borre el tag).
CREATE TABLE IF NOT EXISTS sample_key (
    key INTEGER PRIMARY KEY AUTOINCREMENT,
    tag_id TEXT NOT NULL UNIQUE
);

-- Muestras: solo inserción y purga por retención. Guardan el código del tag por si se borra.
CREATE TABLE IF NOT EXISTS tag_sample (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tag_id TEXT NOT NULL,
    tag_key INTEGER NOT NULL,
    tag_code TEXT NOT NULL,
    value TEXT,
    quality TEXT NOT NULL CHECK (quality IN ('good', 'uncertain', 'bad', 'stale')),
    reason TEXT,
    source_ts TEXT NOT NULL,
    received_ts TEXT NOT NULL,
    sequence INTEGER NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    idempotency_id TEXT NOT NULL UNIQUE,
    type TEXT NOT NULL,
    payload TEXT NOT NULL CHECK (json_valid(payload)),
    state TEXT NOT NULL DEFAULT 'pending' CHECK (state IN ('pending', 'sent', 'failed')),
    retries INTEGER NOT NULL DEFAULT 0 CHECK (retries >= 0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    delivered_at TEXT,
    last_error TEXT
);
CREATE INDEX IF NOT EXISTS outbox_state ON outbox (state, id);
-- Solo se purgan eventos ya entregados al MES (retención del Sprint 14).
CREATE TRIGGER IF NOT EXISTS outbox_no_delete BEFORE DELETE ON outbox
WHEN OLD.state <> 'sent'
BEGIN SELECT RAISE(ABORT, 'la cola local no se borra'); END;
CREATE TRIGGER IF NOT EXISTS outbox_delivered_final BEFORE UPDATE ON outbox
WHEN OLD.state = 'sent' AND NEW.state <> 'sent'
BEGIN SELECT RAISE(ABORT, 'un evento entregado no vuelve a la cola'); END;
CREATE TRIGGER IF NOT EXISTS outbox_immutable BEFORE UPDATE ON outbox
WHEN NEW.idempotency_id <> OLD.idempotency_id OR NEW.type <> OLD.type
    OR NEW.payload <> OLD.payload OR NEW.created_at <> OLD.created_at
BEGIN SELECT RAISE(ABORT, 'el evento de la cola no cambia'); END;

-- Pantallas HMI: una fila por pantalla y versiones numeradas con el layout en JSON.
CREATE TABLE IF NOT EXISTS hmi_screen (
    id TEXT PRIMARY KEY,
    code TEXT NOT NULL CHECK (length(code) BETWEEN 1 AND 64),
    name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
    description TEXT CHECK (description IS NULL OR length(description) <= 500),
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS screen_code ON hmi_screen (lower(code));

CREATE TABLE IF NOT EXISTS hmi_screen_version (
    id TEXT PRIMARY KEY,
    screen_id TEXT NOT NULL REFERENCES hmi_screen (id) ON DELETE CASCADE,
    number INTEGER NOT NULL CHECK (number >= 1),
    state TEXT NOT NULL CHECK (state IN ('draft', 'published', 'retired')),
    layout TEXT NOT NULL CHECK (json_valid(layout) AND json_type(layout) = 'object'),
    based_on INTEGER,
    created_at TEXT NOT NULL,
    created_by TEXT NOT NULL,
    published_at TEXT,
    published_by TEXT,
    retired_at TEXT,
    UNIQUE (screen_id, number),
    CHECK (state = 'draft' OR (published_at IS NOT NULL AND published_by IS NOT NULL))
);
-- A lo sumo un borrador y una versión publicada por pantalla.
CREATE UNIQUE INDEX IF NOT EXISTS screen_one_draft
    ON hmi_screen_version (screen_id) WHERE state = 'draft';
CREATE UNIQUE INDEX IF NOT EXISTS screen_one_published
    ON hmi_screen_version (screen_id) WHERE state = 'published';
-- Publicada y retirada son inmutables: solo se permite publicada -> retirada.
CREATE TRIGGER IF NOT EXISTS screen_version_immutable BEFORE UPDATE ON hmi_screen_version
WHEN OLD.state <> 'draft' AND (
    NEW.layout <> OLD.layout OR NEW.number <> OLD.number OR NEW.screen_id <> OLD.screen_id
    OR NEW.published_at IS NOT OLD.published_at OR NEW.published_by IS NOT OLD.published_by
    OR OLD.state = 'retired' OR NEW.state <> 'retired')
BEGIN SELECT RAISE(ABORT, 'una versión publicada o retirada no cambia'); END;
CREATE TRIGGER IF NOT EXISTS screen_version_no_delete BEFORE DELETE ON hmi_screen_version
WHEN OLD.state <> 'draft'
    AND EXISTS (SELECT 1 FROM hmi_screen WHERE id = OLD.screen_id)
BEGIN SELECT RAISE(ABORT, 'una versión publicada o retirada no se borra'); END;

-- Reglas de alarma sobre un tag del nodo.
CREATE TABLE IF NOT EXISTS alarm_rule (
    id TEXT PRIMARY KEY,
    code TEXT NOT NULL CHECK (length(code) BETWEEN 1 AND 64),
    tag_id TEXT NOT NULL REFERENCES tag (id) ON DELETE RESTRICT,
    kind TEXT NOT NULL CHECK (kind IN ('high', 'low', 'digital')),
    threshold TEXT NOT NULL,
    hysteresis TEXT NOT NULL DEFAULT '0',
    delay_s INTEGER NOT NULL DEFAULT 0 CHECK (delay_s BETWEEN 0 AND 3600),
    severity TEXT NOT NULL CHECK (severity IN ('critical', 'high', 'medium', 'low')),
    message TEXT NOT NULL CHECK (length(message) BETWEEN 1 AND 200),
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK (CAST(hysteresis AS REAL) >= 0),
    CHECK (kind <> 'digital' OR threshold IN ('true', 'false')),
    CHECK (kind <> 'digital' OR hysteresis = '0')
);
CREATE UNIQUE INDEX IF NOT EXISTS alarm_rule_code ON alarm_rule (lower(code));
CREATE INDEX IF NOT EXISTS alarm_rule_tag ON alarm_rule (tag_id);

-- Eventos de alarma: solo inserción; se purgan por retención (90 días).
CREATE TABLE IF NOT EXISTS alarm_event (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rule_id TEXT NOT NULL,
    rule_code TEXT NOT NULL,
    tag_code TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('activated', 'acknowledged', 'returned', 'disabled')),
    state_after TEXT NOT NULL
        CHECK (state_after IN ('active_unack', 'active_ack', 'returned_unack', 'normal')),
    severity TEXT NOT NULL CHECK (severity IN ('critical', 'high', 'medium', 'low')),
    message TEXT NOT NULL,
    value TEXT,
    actor TEXT,
    comment TEXT CHECK (comment IS NULL OR length(comment) <= 500),
    at TEXT NOT NULL,
    CHECK (kind <> 'acknowledged' OR (actor IS NOT NULL AND length(comment) >= 3))
);
CREATE INDEX IF NOT EXISTS alarm_event_rule ON alarm_event (rule_id, id);
CREATE INDEX IF NOT EXISTS alarm_event_at ON alarm_event (at);
CREATE TRIGGER IF NOT EXISTS alarm_event_no_update BEFORE UPDATE ON alarm_event
BEGIN SELECT RAISE(ABORT, 'los eventos de alarma son de solo inserción'); END;

-- Sprint 14: políticas de escritura por tag, versionadas como las pantallas.
CREATE TABLE IF NOT EXISTS write_policy (
    id TEXT PRIMARY KEY,
    tag_id TEXT NOT NULL,
    tag_code TEXT NOT NULL,
    number INTEGER NOT NULL CHECK (number >= 1),
    state TEXT NOT NULL CHECK (state IN ('draft', 'published', 'retired')),
    allowed_roles TEXT NOT NULL CHECK (json_valid(allowed_roles) AND json_type(allowed_roles) = 'array'),
    min_value TEXT,
    max_value TEXT,
    allowed_values TEXT CHECK (allowed_values IS NULL OR (json_valid(allowed_values)
        AND json_type(allowed_values) = 'array')),
    risk TEXT NOT NULL CHECK (risk IN ('low', 'medium', 'high')),
    cooldown_s INTEGER NOT NULL DEFAULT 0 CHECK (cooldown_s BETWEEN 0 AND 3600),
    verify_tag_id TEXT,
    verify_timeout_s INTEGER NOT NULL DEFAULT 5 CHECK (verify_timeout_s BETWEEN 1 AND 60),
    tolerance TEXT NOT NULL DEFAULT '0',
    note TEXT CHECK (note IS NULL OR length(note) <= 200),
    created_at TEXT NOT NULL,
    created_by TEXT NOT NULL,
    published_at TEXT,
    published_by TEXT,
    retired_at TEXT,
    UNIQUE (tag_id, number),
    CHECK (state = 'draft' OR (published_at IS NOT NULL AND published_by IS NOT NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS policy_one_draft ON write_policy (tag_id) WHERE state = 'draft';
CREATE UNIQUE INDEX IF NOT EXISTS policy_one_published
    ON write_policy (tag_id) WHERE state = 'published';
CREATE TRIGGER IF NOT EXISTS policy_immutable BEFORE UPDATE ON write_policy
WHEN OLD.state <> 'draft' AND NOT (
    OLD.state = 'published' AND NEW.state = 'retired'
    AND NEW.allowed_roles = OLD.allowed_roles AND NEW.min_value IS OLD.min_value
    AND NEW.max_value IS OLD.max_value AND NEW.allowed_values IS OLD.allowed_values
    AND NEW.risk = OLD.risk AND NEW.cooldown_s = OLD.cooldown_s
    AND NEW.verify_tag_id IS OLD.verify_tag_id AND NEW.verify_timeout_s = OLD.verify_timeout_s
    AND NEW.tolerance = OLD.tolerance AND NEW.number = OLD.number AND NEW.tag_id = OLD.tag_id
)
BEGIN SELECT RAISE(ABORT, 'una política publicada no cambia'); END;
CREATE TRIGGER IF NOT EXISTS policy_no_delete BEFORE DELETE ON write_policy
WHEN OLD.state <> 'draft'
BEGIN SELECT RAISE(ABORT, 'una política publicada no se borra'); END;
-- Un tag con política vigente o en borrador (propia o como verificación) no se borra.
CREATE TRIGGER IF NOT EXISTS tag_policy_guard BEFORE DELETE ON tag
WHEN EXISTS (SELECT 1 FROM write_policy WHERE state IN ('draft', 'published')
    AND (tag_id = OLD.id OR verify_tag_id = OLD.id))
BEGIN SELECT RAISE(ABORT, 'el tag tiene una política de escritura'); END;

-- Comandos: uno por solicitud; el identificador del navegador evita duplicados.
CREATE TABLE IF NOT EXISTS command (
    id TEXT PRIMARY KEY,
    idempotency_id TEXT NOT NULL UNIQUE,
    tag_id TEXT NOT NULL,
    tag_code TEXT NOT NULL,
    policy_id TEXT NOT NULL REFERENCES write_policy (id),
    policy_number INTEGER NOT NULL,
    risk TEXT NOT NULL CHECK (risk IN ('low', 'medium', 'high')),
    value TEXT NOT NULL CHECK (json_valid(value)),
    unit TEXT,
    status TEXT NOT NULL CHECK (status IN ('pending_approval', 'queued', 'sent', 'verified',
        'rejected', 'mismatch', 'unknown', 'denied', 'expired')),
    reason TEXT,
    requested_by TEXT NOT NULL,
    requested_role TEXT NOT NULL,
    requested_at TEXT NOT NULL,
    expires_at TEXT,
    approved_by TEXT,
    approved_at TEXT,
    sent_at TEXT,
    finished_at TEXT,
    read_back TEXT,
    correlation_id TEXT NOT NULL,
    CHECK (approved_by IS NULL OR approved_by <> requested_by)
);
CREATE UNIQUE INDEX IF NOT EXISTS command_one_in_flight ON command (tag_id)
    WHERE status IN ('pending_approval', 'queued', 'sent');
CREATE INDEX IF NOT EXISTS command_requested ON command (requested_at);
CREATE TRIGGER IF NOT EXISTS command_final BEFORE UPDATE ON command
WHEN OLD.status IN ('verified', 'rejected', 'mismatch', 'unknown', 'denied', 'expired')
    OR NEW.idempotency_id <> OLD.idempotency_id OR NEW.value <> OLD.value
    OR NEW.tag_id <> OLD.tag_id OR NEW.requested_by <> OLD.requested_by
    OR NEW.policy_id <> OLD.policy_id
BEGIN SELECT RAISE(ABORT, 'un comando terminado no cambia'); END;
CREATE TRIGGER IF NOT EXISTS command_no_delete BEFORE DELETE ON command
BEGIN SELECT RAISE(ABORT, 'los comandos no se borran'); END;

-- Estado del envío al MES: una sola fila.
CREATE TABLE IF NOT EXISTS sync_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    acked_sequence INTEGER NOT NULL DEFAULT 0,
    last_attempt_at TEXT,
    last_success_at TEXT,
    last_error TEXT,
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    next_attempt_at TEXT
);

CREATE TABLE IF NOT EXISTS local_user (
    id TEXT PRIMARY KEY,
    username TEXT NOT NULL CHECK (length(username) BETWEEN 3 AND 64),
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('engineering', 'supervisor', 'operator', 'viewer')),
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS user_username ON local_user (lower(username));

CREATE TABLE IF NOT EXISTS session (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES local_user (id) ON DELETE CASCADE,
    csrf_token TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    actor TEXT NOT NULL,
    source TEXT,
    action TEXT NOT NULL,
    entity TEXT NOT NULL,
    entity_id TEXT,
    before TEXT CHECK (before IS NULL OR json_valid(before)),
    after TEXT CHECK (after IS NULL OR json_valid(after)),
    result TEXT NOT NULL CHECK (result IN ('ok', 'denied', 'error')),
    reason TEXT,
    correlation_id TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS audit_at ON audit_log (at);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'la auditoría es de solo inserción'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT, 'la auditoría es de solo inserción'); END;
"""


_last_iso: tuple[datetime | None, str] = (None, "")


def iso(moment: datetime) -> str:
    """Hora UTC de ancho fijo: el orden del texto es el orden del tiempo.

    Un lote de lecturas comparte la misma marca de tiempo: se reutiliza el último texto.
    """
    global _last_iso
    last, text = _last_iso
    if moment is last:
        return text
    text = moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    _last_iso = (moment, text)
    return text


def json_scalar(value: object) -> str:
    """JSON de un valor de tag; los escalares van por el camino rápido."""
    if value is True:
        return "true"
    if value is False:
        return "false"
    if type(value) is int:
        return str(value)
    if type(value) is float and math.isfinite(value):
        return repr(value)
    return json.dumps(value)


def parse_iso(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=UTC)


def new_id() -> str:
    return str(uuid.uuid4())


class Conflict(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class Store:
    def __init__(self, path: Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.execute("PRAGMA foreign_keys=ON")
        self._db.execute("PRAGMA busy_timeout=5000")
        # 32 MB de caché: el índice de muestras de miles de tags cabe en memoria y guardar no
        # se encarece a medida que crece la tabla.
        self._db.execute("PRAGMA cache_size=-32768")
        self._db.executescript(SCHEMA)
        with self.tx() as db:
            if db.execute("SELECT count(*) FROM schema_version").fetchone()[0] == 0:
                db.execute("INSERT INTO schema_version VALUES (?)", (SCHEMA_VERSION,))
        self._migrate()
        self._db.executescript(SAMPLE_DDL)
        with self.tx() as db:
            db.execute("INSERT OR IGNORE INTO sync_state (id) VALUES (1)")
        self._sample_keys: dict[str, int] = {
            row[0]: row[1] for row in self._db.execute("SELECT tag_id, key FROM sample_key")
        }

    def _migrate(self) -> None:
        """Lleva una base de una versión anterior a la actual, en una transacción por paso."""
        version = self.scalar("SELECT max(version) FROM schema_version")
        if version == 1:
            # v2: la tabla device admite los drivers Modbus TCP y OPC UA. SQLite no cambia un
            # CHECK en sitio, así que se reconstruye la tabla conservando filas e índices.
            sql = self.scalar("SELECT sql FROM sqlite_master WHERE name = 'device'")
            new_sql = sql.replace("driver IN ('simulator')", DRIVER_CHECK).replace(
                "CREATE TABLE device", "CREATE TABLE device_v2", 1
            )
            with self._lock:
                self._db.execute("PRAGMA foreign_keys=OFF")
                try:
                    with self.tx() as db:
                        db.execute(new_sql)
                        db.execute("INSERT INTO device_v2 SELECT * FROM device")
                        db.execute("DROP TABLE device")
                        db.execute("ALTER TABLE device_v2 RENAME TO device")
                        db.execute(
                            "CREATE UNIQUE INDEX IF NOT EXISTS device_code ON device (lower(code))"
                        )
                        if db.execute("PRAGMA foreign_key_check").fetchall():
                            raise RuntimeError("La migración dejó referencias rotas.")
                        db.execute("UPDATE schema_version SET version = 2")
                finally:
                    self._db.execute("PRAGMA foreign_keys=ON")
            version = 2
        if version == 2:
            # v3: las muestras se indexan por una clave entera del tag en lugar del UUID en
            # texto. La tabla se reconstruye porque es de solo inserción (no admite UPDATE).
            sql = self.scalar("SELECT sql FROM sqlite_master WHERE name = 'tag_sample'")
            new_sql = sql.replace(
                "tag_id TEXT NOT NULL,", "tag_id TEXT NOT NULL,\n    tag_key INTEGER NOT NULL,", 1
            ).replace("CREATE TABLE tag_sample", "CREATE TABLE tag_sample_v3", 1)
            with self.tx() as db:
                db.execute(
                    "INSERT OR IGNORE INTO sample_key (tag_id) "
                    "SELECT tag_id FROM tag_sample GROUP BY tag_id ORDER BY min(id)"
                )
                db.execute(new_sql)
                db.execute(
                    f"INSERT INTO tag_sample_v3 ({SAMPLE_COLUMNS}) "
                    "SELECT s.id, s.tag_id, k.key, s.tag_code, s.value, s.quality, s.reason, "
                    "s.source_ts, s.received_ts, s.sequence "
                    "FROM tag_sample s JOIN sample_key k ON k.tag_id = s.tag_id"
                )
                db.execute("DROP TABLE tag_sample")
                db.execute("ALTER TABLE tag_sample_v3 RENAME TO tag_sample")
                db.execute("UPDATE schema_version SET version = 3")
            version = 3
        if version == 3:
            # v4: rol local Supervisor (Sprint 13). Las tablas de pantallas y alarmas son nuevas
            # y ya las creó el esquema; solo hay que reconstruir local_user por su CHECK.
            sql = self.scalar("SELECT sql FROM sqlite_master WHERE name = 'local_user'")
            new_sql = sql.replace("role IN ('engineering', 'viewer')", ROLE_CHECK).replace(
                "CREATE TABLE local_user", "CREATE TABLE local_user_v4", 1
            )
            with self._lock:
                self._db.execute("PRAGMA foreign_keys=OFF")
                try:
                    with self.tx() as db:
                        db.execute(new_sql)
                        db.execute("INSERT INTO local_user_v4 SELECT * FROM local_user")
                        db.execute("DROP TABLE local_user")
                        db.execute("ALTER TABLE local_user_v4 RENAME TO local_user")
                        db.execute(
                            "CREATE UNIQUE INDEX IF NOT EXISTS user_username "
                            "ON local_user (lower(username))"
                        )
                        if db.execute("PRAGMA foreign_key_check").fetchall():
                            raise RuntimeError("La migración dejó referencias rotas.")
                        db.execute("UPDATE schema_version SET version = 4")
                finally:
                    self._db.execute("PRAGMA foreign_keys=ON")
            version = 4
        if version == 4:
            # v5: rol Operador, columnas de entrega en la cola local (Sprint 14). Las tablas de
            # políticas, comandos y estado de envío ya las creó el esquema.
            sql = self.scalar("SELECT sql FROM sqlite_master WHERE name = 'local_user'")
            new_sql = sql.replace(
                "role IN ('engineering', 'supervisor', 'viewer')", ROLE_CHECK
            ).replace("CREATE TABLE local_user", "CREATE TABLE local_user_v5", 1)
            columns = {row[1] for row in self._db.execute("PRAGMA table_info(outbox)")}
            with self._lock:
                self._db.execute("PRAGMA foreign_keys=OFF")
                try:
                    with self.tx() as db:
                        # Una base v3 ya recibió el CHECK con Operador al pasar por la v4.
                        if "'operator'" not in sql:
                            db.execute(new_sql)
                            db.execute("INSERT INTO local_user_v5 SELECT * FROM local_user")
                            db.execute("DROP TABLE local_user")
                            db.execute("ALTER TABLE local_user_v5 RENAME TO local_user")
                            db.execute(
                                "CREATE UNIQUE INDEX IF NOT EXISTS user_username "
                                "ON local_user (lower(username))"
                            )
                        for column in ("delivered_at", "last_error"):
                            if column not in columns:
                                db.execute(f"ALTER TABLE outbox ADD COLUMN {column} TEXT")
                        db.execute("DROP TRIGGER IF EXISTS outbox_no_delete")
                        db.execute(
                            "CREATE TRIGGER outbox_no_delete BEFORE DELETE ON outbox "
                            "WHEN OLD.state <> 'sent' "
                            "BEGIN SELECT RAISE(ABORT, 'la cola local no se borra'); END"
                        )
                        if db.execute("PRAGMA foreign_key_check").fetchall():
                            raise RuntimeError("La migración dejó referencias rotas.")
                        db.execute("UPDATE schema_version SET version = 5")
                finally:
                    self._db.execute("PRAGMA foreign_keys=ON")

    def close(self) -> None:
        with self._lock:
            self._db.close()

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield self._db
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            else:
                self._db.execute("COMMIT")

    def query(self, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(row) for row in self._db.execute(sql, params).fetchall()]

    def one(self, sql: str, params: Sequence[Any] = ()) -> dict[str, Any] | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def scalar(self, sql: str, params: Sequence[Any] = ()) -> Any:
        with self._lock:
            row = self._db.execute(sql, params).fetchone()
        return row[0] if row else None

    # Nodo -----------------------------------------------------------------------------------

    def ensure_node(self, version: str, now: datetime) -> dict[str, Any]:
        with self.tx() as db:
            row = db.execute("SELECT * FROM edge_node WHERE id = 1").fetchone()
            if row is None:
                db.execute(
                    "INSERT INTO edge_node (id, public_id, installation_id, name, version, "
                    "created_at) VALUES (1, ?, ?, ?, ?, ?)",
                    (new_id(), new_id(), "Nodo HMI Lite", version, iso(now)),
                )
            db.execute(
                "UPDATE edge_node SET version = ?, started_at = ?, start_count = start_count + 1 "
                "WHERE id = 1",
                (version, iso(now)),
            )
        return self.one("SELECT * FROM edge_node WHERE id = 1") or {}

    # Configuración -----------------------------------------------------------------------------

    def load_config(self) -> tuple[list[dict], list[dict], list[dict]]:
        devices = self.query("SELECT * FROM device ORDER BY code")
        tags = self.query("SELECT * FROM tag ORDER BY code")
        scenarios = self.query("SELECT * FROM simulator_scenario ORDER BY code")
        for device in devices:
            device["endpoint_profile"] = json.loads(device["endpoint_profile"])
        for scenario in scenarios:
            scenario["faults"] = json.loads(scenario["faults"])
        return devices, tags, scenarios

    # Muestras y cola ---------------------------------------------------------------------------

    def max_sequence(self) -> int:
        return int(self.scalar("SELECT coalesce(max(sequence), 0) FROM tag_sample") or 0)

    def write_batch(
        self, samples: list[tuple], events: list[tuple], alarm_events: list[tuple] = ()
    ) -> None:
        """Escribe muestras, eventos y eventos de alarma de un ciclo en una sola transacción."""
        if not samples and not events and not alarm_events:
            return
        with self.tx() as db:
            if samples:
                keys = self._sample_keys
                for sample in samples:
                    if sample[0] not in keys:
                        db.execute(
                            "INSERT OR IGNORE INTO sample_key (tag_id) VALUES (?)", (sample[0],)
                        )
                        keys[sample[0]] = db.execute(
                            "SELECT key FROM sample_key WHERE tag_id = ?", (sample[0],)
                        ).fetchone()[0]
                db.executemany(
                    "INSERT INTO tag_sample (tag_id, tag_key, tag_code, value, quality, reason, "
                    "source_ts, received_ts, sequence) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [(s[0], keys[s[0]], *s[1:]) for s in samples],
                )
            if events:
                db.executemany(
                    "INSERT OR IGNORE INTO outbox (idempotency_id, type, payload, created_at, "
                    "updated_at) VALUES (?, ?, ?, ?, ?)",
                    events,
                )
            if alarm_events:
                self.insert_alarm_events(db, alarm_events)

    def last_samples(self) -> list[dict[str, Any]]:
        return self.query(
            "SELECT * FROM tag_sample WHERE id IN (SELECT max(id) FROM tag_sample GROUP BY tag_key)"
        )

    def load_alarms(self) -> tuple[list[dict], dict[str, dict]]:
        """Reglas y, por regla, su último evento (para restaurar el estado al arrancar)."""
        rules = self.query("SELECT * FROM alarm_rule")
        last = self.query(
            "SELECT e.rule_id, e.state_after, e.at FROM alarm_event e "
            "JOIN (SELECT rule_id, max(id) AS id FROM alarm_event GROUP BY rule_id) m "
            "ON m.id = e.id"
        )
        return rules, {row["rule_id"]: row for row in last}

    def purge_alarm_events(self, before: datetime) -> int:
        with self.tx() as db:
            return db.execute("DELETE FROM alarm_event WHERE at < ?", (iso(before),)).rowcount

    def purge_samples(self, before: datetime) -> int:
        with self.tx() as db:
            return db.execute(
                "DELETE FROM tag_sample WHERE received_ts < ?", (iso(before),)
            ).rowcount

    def insert_alarm_events(self, db: sqlite3.Connection, rows: Sequence[tuple]) -> None:
        """Guarda eventos de alarma y deja cada uno en la cola local para el MES (Sprint 14)."""
        db.executemany(ALARM_EVENT_INSERT, rows)
        db.executemany(
            "INSERT INTO outbox (idempotency_id, type, payload, created_at, updated_at) "
            "VALUES (?, 'alarm.event', ?, ?, ?)",
            [
                (
                    new_id(),
                    json.dumps(dict(zip(ALARM_EVENT_FIELDS, row, strict=True)), ensure_ascii=False),
                    row[-1],
                    row[-1],
                )
                for row in rows
            ],
        )

    def add_event(self, db: sqlite3.Connection, type_: str, payload: dict, now: datetime) -> None:
        db.execute(
            "INSERT INTO outbox (idempotency_id, type, payload, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (new_id(), type_, json.dumps(payload, ensure_ascii=False), iso(now), iso(now)),
        )

    # Auditoría ---------------------------------------------------------------------------------

    def audit(
        self,
        *,
        at: datetime,
        actor: str,
        source: str | None,
        action: str,
        entity: str,
        entity_id: str | None,
        result: str,
        correlation_id: str,
        before: dict | None = None,
        after: dict | None = None,
        reason: str | None = None,
        db: sqlite3.Connection | None = None,
    ) -> None:
        row = (
            iso(at),
            actor,
            source,
            action,
            entity,
            entity_id,
            json.dumps(before, ensure_ascii=False, default=str) if before is not None else None,
            json.dumps(after, ensure_ascii=False, default=str) if after is not None else None,
            result,
            reason,
            correlation_id,
        )
        sql = (
            "INSERT INTO audit_log (at, actor, source, action, entity, entity_id, before, after, "
            "result, reason, correlation_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        )
        if db is not None:
            db.execute(sql, row)
        else:
            with self.tx() as conn:
                conn.execute(sql, row)
