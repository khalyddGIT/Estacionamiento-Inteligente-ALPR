"""Persistencia SQLite (stdlib) con migraciones versionadas y sesión por operación."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from app.config import settings
from app.security import hash_password

_init_lock = threading.Lock()
_initialized_for: str | None = None

_MIGRATION_1 = """
CREATE TABLE users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'operator')),
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE auth_sessions (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
CREATE INDEX idx_auth_sessions_user ON auth_sessions(user_id);

CREATE TABLE app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE cameras (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    rtsp_url TEXT NOT NULL,
    direction TEXT NOT NULL DEFAULT 'both' CHECK (direction IN ('entry', 'exit', 'both')),
    enabled INTEGER NOT NULL DEFAULT 1,
    fps REAL NOT NULL DEFAULT 1.0,
    min_confidence REAL NOT NULL DEFAULT 0.35,
    motion_threshold REAL NOT NULL DEFAULT 0.015,
    status TEXT NOT NULL DEFAULT 'offline',
    last_seen_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE access_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    camera_id INTEGER REFERENCES cameras(id) ON DELETE SET NULL,
    plate TEXT NOT NULL,
    raw_ocr TEXT,
    confidence REAL,
    direction TEXT NOT NULL CHECK (direction IN ('entry', 'exit')),
    source TEXT NOT NULL CHECK (source IN ('auto', 'manual', 'webcam')),
    evidence_path TEXT,
    notes TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_access_events_plate_time ON access_events(plate, created_at);
CREATE INDEX idx_access_events_camera_time ON access_events(camera_id, created_at);

CREATE TABLE parking_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plate TEXT NOT NULL,
    entry_time TEXT NOT NULL,
    exit_time TEXT,
    status TEXT NOT NULL CHECK (status IN ('open', 'closed')),
    entry_event_id INTEGER REFERENCES access_events(id) ON DELETE SET NULL,
    exit_event_id INTEGER REFERENCES access_events(id) ON DELETE SET NULL,
    tariff_cents_per_hour INTEGER NOT NULL,
    tolerance_minutes INTEGER NOT NULL DEFAULT 0,
    duration_minutes INTEGER,
    amount_cents INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX idx_parking_sessions_status ON parking_sessions(status);
CREATE INDEX idx_parking_sessions_plate ON parking_sessions(plate);
CREATE INDEX idx_parking_sessions_entry ON parking_sessions(entry_time);
CREATE INDEX idx_parking_sessions_exit ON parking_sessions(exit_time);

CREATE TABLE payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL REFERENCES parking_sessions(id) ON DELETE CASCADE,
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    method TEXT NOT NULL CHECK (method IN ('efectivo', 'yape', 'plin', 'tarjeta', 'otro')),
    reference TEXT,
    created_at TEXT NOT NULL,
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE INDEX idx_payments_session ON payments(session_id);
CREATE INDEX idx_payments_created ON payments(created_at);

CREATE TABLE history_entries (
    id TEXT PRIMARY KEY,
    timestamp TEXT NOT NULL,
    source_type TEXT NOT NULL,
    filename TEXT NOT NULL,
    plates_json TEXT NOT NULL,
    valid_count INTEGER NOT NULL DEFAULT 0,
    processing_ms REAL NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_history_created ON history_entries(created_at);
"""

MIGRATIONS: list[tuple[int, str, str]] = [
    (1, "initial_parking_schema", _MIGRATION_1),
]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def data_dir() -> Path:
    return Path(settings.data_dir).expanduser().resolve()


def evidence_dir() -> Path:
    path = data_dir() / "evidence"
    path.mkdir(parents=True, exist_ok=True)
    return path


def db_file() -> Path:
    return data_dir() / "alpr.sqlite3"


def _connect_raw() -> sqlite3.Connection:
    path = db_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def _seed_defaults(conn: sqlite3.Connection) -> None:
    now = _utc_now_iso()
    defaults = {
        "site_name": "Estacionamiento",
        "capacity": str(settings.default_capacity),
        "hourly_rate_cents": str(settings.default_hourly_rate_cents),
        "tolerance_minutes": str(settings.default_tolerance_minutes),
        "currency": "PEN",
        "evidence_retention_days": str(settings.default_evidence_retention_days),
        "manual_occupancy_offset": "0",
    }
    for key, value in defaults.items():
        conn.execute(
            "INSERT OR IGNORE INTO app_settings(key, value) VALUES (?, ?)", (key, value)
        )

    existing = conn.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]
    if existing == 0:
        seed_users = [
            (settings.admin_username, hash_password(settings.admin_password), "admin"),
            (
                settings.operator_username,
                hash_password(settings.operator_password),
                "operator",
            ),
        ]
        for username, password_hash, role in seed_users:
            conn.execute(
                "INSERT OR IGNORE INTO users(username, password_hash, role, active, created_at) "
                "VALUES (?, ?, ?, 1, ?)",
                (username, password_hash, role, now),
            )


def init_db() -> None:
    """Crea el archivo SQLite, aplica migraciones pendientes y siembra datos iniciales."""
    global _initialized_for
    target = data_dir()
    target.mkdir(parents=True, exist_ok=True)
    key = str(db_file())
    if _initialized_for == key and db_file().exists():
        return
    with _init_lock:
        if _initialized_for == key and db_file().exists():
            return
        conn = _connect_raw()
        try:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)"
            )
            applied = {
                row["version"]
                for row in conn.execute("SELECT version FROM schema_migrations").fetchall()
            }
            for version, name, sql in MIGRATIONS:
                if version in applied:
                    continue
                conn.executescript(sql)
                conn.execute(
                    "INSERT INTO schema_migrations(version, name, applied_at) VALUES (?, ?, ?)",
                    (version, name, _utc_now_iso()),
                )
            _seed_defaults(conn)
            conn.commit()
        finally:
            conn.close()
        _initialized_for = key


@contextmanager
def db_session() -> Iterator[sqlite3.Connection]:
    """Sesión transaccional: commit al salir, rollback ante error y cierre garantizado."""
    init_db()
    conn = _connect_raw()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def reset_init_cache() -> None:
    """Solo para pruebas: fuerza a revalidar la inicialización en el siguiente acceso."""
    global _initialized_for
    _initialized_for = None
