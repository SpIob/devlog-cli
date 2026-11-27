"""SQLite storage backend for devlog.

Opt-in via DEVLOG_BACKEND=sqlite. Provides:
- Concurrent access safety (WAL mode, no clobbering between processes)
- Scales beyond 100k entries (JSON backend degrades there)
- ACID transactions
"""

from __future__ import annotations

import contextlib
import dataclasses
import json
import sqlite3
import sys
from collections.abc import Iterator
from pathlib import Path

from devlog.models import Entry, _coerce_tags
from devlog.storage._base import (
    CorruptedStorageError,
    StorageError,
    ensure_storage_dir,
    get_backups_dir,
    get_sqlite_path,
    pre_write_backup_destination,
    register_backend,
)

# ---------------------------------------------------------------------------
# Connection & schema
# ---------------------------------------------------------------------------

SCHEMA_VERSION = 1


def _get_connection() -> sqlite3.Connection:
    """Get a SQLite connection with sensible defaults."""
    path = get_sqlite_path()
    ensure_storage_dir()
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    # Pragmas for safety and performance
    conn.execute("PRAGMA journal_mode=WAL")  # Better concurrency
    conn.execute("PRAGMA synchronous=NORMAL")  # Safe + fast
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")  # Wait up to 5s for locks
    return conn


def _init_schema(conn: sqlite3.Connection) -> None:
    """Create tables and indexes if they don't exist."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS schema_version (
            version INTEGER PRIMARY KEY
        );

        CREATE TABLE IF NOT EXISTS entries (
            id TEXT PRIMARY KEY,
            message TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT,
            tags TEXT NOT NULL DEFAULT '[]'
        );

        CREATE INDEX IF NOT EXISTS idx_entries_created_at
        ON entries(created_at DESC);

        CREATE INDEX IF NOT EXISTS idx_entries_updated_at
        ON entries(updated_at DESC);
    """
    )

    # Ensure schema version is set
    cursor = conn.execute("SELECT version FROM schema_version")
    row = cursor.fetchone()
    if row is None:
        conn.execute("INSERT INTO schema_version (version) VALUES (?)", (SCHEMA_VERSION,))
    elif row[0] < SCHEMA_VERSION:
        # Future: run migrations here
        conn.execute("UPDATE schema_version SET version = ?", (SCHEMA_VERSION,))

    conn.commit()


def _row_to_entry(row: sqlite3.Row) -> Entry:
    """Convert a SQLite row to an Entry.

    A hand-edited ``tags`` column is coerced like the JSON backend's
    ``Entry.from_dict`` (a bare string becomes a one-tag list, never its
    individual characters) so the tag index cannot be poisoned by a
    malformed row.
    """
    tags = _coerce_tags(json.loads(row["tags"])) if row["tags"] else []
    return Entry(
        id=row["id"],
        message=row["message"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        tags=tags,
    )


# ---------------------------------------------------------------------------
# Error translation
# ---------------------------------------------------------------------------

# Message fragments that indicate the database file itself is broken
# (wrong file type, corrupted pages) rather than a transient failure.
# Matching on message keeps runtime problems like "database is locked"
# out of the corruption path.
_CORRUPTION_MARKERS = ("not a database", "malformed")


def _translate_sqlite_error(path: Path, exc: sqlite3.Error) -> StorageError:
    """Map a raw sqlite3 error onto the storage exception contract.

    A corrupt database file ("file is not a database", "database disk
    image is malformed") becomes ``CorruptedStorageError`` so
    ``doctor``/``repair``/``list`` render the same actionable message
    the JSON backend raises; every other sqlite failure becomes a
    plain ``StorageError`` (handled message, exit 2 — never a
    traceback).
    """
    if any(marker in str(exc).lower() for marker in _CORRUPTION_MARKERS):
        return CorruptedStorageError(path)
    return StorageError(f"Error: SQLite storage error at {path}: {exc}")


@contextlib.contextmanager
def _backend_connection() -> Iterator[sqlite3.Connection]:
    """Yield a connection with sqlite3 errors translated at the boundary.

    Connect + pragmas, the request itself, and the close all happen
    inside the guarded region, so a corrupt database file surfaces as
    ``CorruptedStorageError``/``StorageError`` from every CRUD entry
    point instead of leaking a raw ``sqlite3.DatabaseError``.
    """
    path = get_sqlite_path()
    try:
        conn = _get_connection()
    except sqlite3.Error as exc:
        raise _translate_sqlite_error(path, exc) from exc
    try:
        yield conn
    except sqlite3.Error as exc:
        raise _translate_sqlite_error(path, exc) from exc
    except json.JSONDecodeError as exc:
        # A hand-edited tags column holds non-JSON bytes; the store is
        # unusable in the same sense as a corrupt JSON file.
        raise CorruptedStorageError(path) from exc
    finally:
        try:
            conn.close()
        except sqlite3.Error:
            pass


# ---------------------------------------------------------------------------
# Public API (called via devlog.storage facade)
# ---------------------------------------------------------------------------


def get_store_path() -> Path:
    """Return the path to the SQLite database file."""
    return get_sqlite_path()


def corrupt_issue(exc: Exception) -> dict:
    """Describe an unreadable SQLite store for ``doctor``'s report.

    Unlike the JSON backend, a database can fail for reasons that are
    not corruption (a lock timeout, a bad file type), so the driver's
    own message is kept — it is what tells the user which failure they
    are looking at. A genuine corruption already arrives as a complete
    actionable sentence, so it is reported verbatim instead of being
    prefixed with a second diagnosis.
    """
    if isinstance(exc, CorruptedStorageError):
        message = str(exc).removeprefix("Error: ")
    else:
        message = f"SQLite database is unreadable: {str(exc).removeprefix('Error: ')}"
    return {"kind": "corrupt_db", "message": message, "entry_id": None}


def load_entries() -> list[Entry]:
    """Load all entries from SQLite in insertion order (rowid)."""
    with _backend_connection() as conn:
        _init_schema(conn)
        # ORDER BY rowid gives insertion order, matching JSON backend behavior
        cursor = conn.execute(
            "SELECT id, message, created_at, updated_at, tags FROM entries ORDER BY rowid"
        )
        return [_row_to_entry(row) for row in cursor.fetchall()]


def save_entries(entries: list[Entry]) -> None:
    """Persist all entries to SQLite atomically (single transaction)."""
    with _backend_connection() as conn:
        _init_schema(conn)
        with conn:
            # Single-step undo support: snapshot the pre-write rows into
            # backups/ (same convention as the JSON backend). Skip when
            # the table is empty (nothing to roll back to). Best-effort:
            # a snapshot failure must never block a write.
            row = conn.execute("SELECT COUNT(*) FROM entries").fetchone()
            if row[0] > 0:
                _snapshot_rows(conn)
            # Delete all and re-insert (simple, correct, fast enough for 100k+)
            conn.execute("DELETE FROM entries")
            for e in entries:
                conn.execute(
                    "INSERT INTO entries (id, message, created_at, updated_at, tags) VALUES (?, ?, ?, ?, ?)",
                    (
                        e.id,
                        e.message,
                        e.created_at,
                        e.updated_at,
                        json.dumps(e.tags, ensure_ascii=False),
                    ),
                )


def _snapshot_rows(conn: sqlite3.Connection) -> None:
    """Write the current rows to a pre-write backup in ``backups/``.

    Mirror of the JSON backend's pre-write copy in ``storage.save_entries``:
    same directory, same filename convention. Pure SELECT + file write, so
    it must run inside the caller's transaction to read consistent state.

    Best-effort, exactly like the JSON backend's copy: a snapshot
    failure must never block a write. Before the guard, a filesystem
    error under ``backups/`` (e.g. a stray *file* named ``backups``)
    escaped as a raw OSError that aborted the journal write itself and
    crashed the CLI with a traceback — while the identical state stayed
    writable on the JSON backend.
    """
    try:
        rows = conn.execute(
            "SELECT id, message, created_at, updated_at, tags FROM entries"
        ).fetchall()
        payload = {
            "entries": [
                {
                    "id": r["id"],
                    "message": r["message"],
                    "created_at": r["created_at"],
                    "updated_at": r["updated_at"],
                    "tags": json.loads(r["tags"]) if r["tags"] else [],
                }
                for r in rows
            ]
        }
        backups_dir = get_backups_dir()
        backups_dir.mkdir(parents=True, exist_ok=True)
        dest = pre_write_backup_destination()
        dest.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    except (OSError, json.JSONDecodeError):
        return


def add_entry(new_entry: Entry) -> None:
    """Append a single entry to SQLite."""
    with _backend_connection() as conn:
        _init_schema(conn)
        with conn:
            row = conn.execute("SELECT COUNT(*) FROM entries").fetchone()
            if row[0] > 0:
                _snapshot_rows(conn)
            conn.execute(
                "INSERT INTO entries (id, message, created_at, updated_at, tags) VALUES (?, ?, ?, ?, ?)",
                (
                    new_entry.id,
                    new_entry.message,
                    new_entry.created_at,
                    new_entry.updated_at,
                    json.dumps(new_entry.tags, ensure_ascii=False),
                ),
            )


def update_entry(updated: Entry) -> bool:
    """Replace an entry in SQLite by id.

    Only creates a pre-write snapshot if the entry actually exists.
    """
    with _backend_connection() as conn:
        _init_schema(conn)
        with conn:
            # Check if the target entry exists BEFORE snapshotting
            cursor = conn.execute("SELECT 1 FROM entries WHERE id=?", (updated.id,))
            if cursor.fetchone() is None:
                return False
            row = conn.execute("SELECT COUNT(*) FROM entries").fetchone()
            if row[0] > 0:
                _snapshot_rows(conn)
            cursor = conn.execute(
                "UPDATE entries SET message=?, created_at=?, updated_at=?, tags=? WHERE id=?",
                (
                    updated.message,
                    updated.created_at,
                    updated.updated_at,
                    json.dumps(updated.tags, ensure_ascii=False),
                    updated.id,
                ),
            )
            return cursor.rowcount > 0


def delete_entry(entry_id: str) -> bool:
    """Remove an entry from SQLite by id.

    Only creates a pre-write snapshot if the entry actually exists.
    """
    with _backend_connection() as conn:
        _init_schema(conn)
        with conn:
            # Check if the target entry exists BEFORE snapshotting
            cursor = conn.execute("SELECT 1 FROM entries WHERE id=?", (entry_id,))
            if cursor.fetchone() is None:
                return False
            row = conn.execute("SELECT COUNT(*) FROM entries").fetchone()
            if row[0] > 0:
                _snapshot_rows(conn)
            cursor = conn.execute("DELETE FROM entries WHERE id=?", (entry_id,))
            return cursor.rowcount > 0


def read_raw_entries() -> tuple[dict, bool]:
    """Return all entries from SQLite as a JSON-compatible payload.

    SQLite rows are committed atomically, so there is no partial-write
    state to recover from — the recovered flag is always False.

    Raises:
        FileNotFoundError: when the database does not exist yet. The
            check happens *before* opening a connection so callers can
            distinguish "no journal yet" from an empty one without
            creating the database as a side effect.
    """
    path = get_sqlite_path()
    if not path.exists():
        raise FileNotFoundError(path)
    entries = load_entries()
    return {"entries": [dataclasses.asdict(e) for e in entries]}, False


# Register this backend
register_backend("sqlite", sys.modules[__name__])
