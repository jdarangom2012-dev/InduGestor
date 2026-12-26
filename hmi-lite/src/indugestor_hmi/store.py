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

SCHEMA_VERSION = 3
DRIVER_CHECK = "driver IN ('simulator', 'modbus_tcp', 'opcua')"

# Índices y disparador de muestras: se crean después de migrar, porque una base anterior a la
# v3 no tiene la columna tag_key.
SAMPLE_DDL = """
CREATE INDEX IF NOT EXISTS sample_tag_key ON tag_sample (tag_key, source_ts);
CREATE INDEX IF NOT EXISTS sample_received ON tag_sample (received_ts);
CREATE TRIGGER IF NOT EXISTS sample_no_update BEFORE UPDATE ON tag_sample
BEGIN SELECT RAISE(ABORT, 'tag_sample es de solo inserción'); END;
"""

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
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS outbox_state ON outbox (state, id);
CREATE TRIGGER IF NOT EXISTS outbox_no_delete BEFORE DELETE ON outbox
BEGIN SELECT RAISE(ABORT, 'la cola local no se borra'); END;
CREATE TRIGGER IF NOT EXISTS outbox_immutable BEFORE UPDATE ON outbox
WHEN NEW.idempotency_id <> OLD.idempotency_id OR NEW.type <> OLD.type
    OR NEW.payload <> OLD.payload OR NEW.created_at <> OLD.created_at
BEGIN SELECT RAISE(ABORT, 'el evento de la cola no cambia'); END;

CREATE TABLE IF NOT EXISTS local_user (
    id TEXT PRIMARY KEY,
    username TEXT NOT NULL CHECK (length(username) BETWEEN 3 AND 64),
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('engineering', 'viewer')),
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
        # 64 MB de caché: el índice de muestras de miles de tags cabe en memoria y guardar no
        # se encarece a medida que crece la tabla.
        self._db.execute("PRAGMA cache_size=-65536")
        self._db.executescript(SCHEMA)
        with self.tx() as db:
            if db.execute("SELECT count(*) FROM schema_version").fetchone()[0] == 0:
                db.execute("INSERT INTO schema_version VALUES (?)", (SCHEMA_VERSION,))
        self._migrate()
        self._db.executescript(SAMPLE_DDL)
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

    def write_batch(self, samples: list[tuple], events: list[tuple]) -> None:
        """Escribe muestras y eventos de un ciclo en una sola transacción."""
        if not samples and not events:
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

    def last_samples(self) -> list[dict[str, Any]]:
        return self.query(
            "SELECT * FROM tag_sample WHERE id IN (SELECT max(id) FROM tag_sample GROUP BY tag_key)"
        )

    def purge_samples(self, before: datetime) -> int:
        with self.tx() as db:
            return db.execute(
                "DELETE FROM tag_sample WHERE received_ts < ?", (iso(before),)
            ).rowcount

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
