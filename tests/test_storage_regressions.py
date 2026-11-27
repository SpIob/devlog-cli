"""Storage-layer regression tests (JSON/SQLite backend parity + contract).

Covers bugs found in review that the main backend tests did not:

* a corrupt *row* inside an otherwise-valid store must surface as the
  clean corrupt-storage contract (panel + exit 2), never a raw TypeError;
* a hand-edited string ``tags`` value must load as one tag, not its
  individual characters (which poisoned the tag index);
* on SQLite, a pre-write snapshot failure must be best-effort exactly
  like on JSON — never abort the journal write with a raw OSError;
* on Windows, a reader must not block other readers (the byte-range
  "shared" lock was actually exclusive), and a concurrent reader must
  not make the writer's atomic replace fail permanently.
"""

from __future__ import annotations

import json
import os
import sys

import pytest

from devlog import storage
from devlog.cli import main
from devlog.models import Entry
from devlog.storage import CorruptedStorageError
from tests.conftest import active_backend

UTC_NOW = "2026-01-15T10:30:00Z"


def _entry(entry_id: str, message: str, **kwargs) -> Entry:
    return Entry(id=entry_id, message=message, created_at=UTC_NOW, **kwargs)


# ---------------------------------------------------------------------------
# Corrupt rows -> clean contract (JSON backend: raw file shapes)
# ---------------------------------------------------------------------------


@pytest.mark.skipif(active_backend() != "json", reason="plants a raw entries.json")
def test_corrupt_row_raises_clean_corruption_error(data_dir):
    """A non-dict row inside a valid JSON store is corruption — it must
    raise CorruptedStorageError, not a raw TypeError.

    Regression: only a bad ROOT was checked; a row like "a plain string
    row" escaped Entry.from_dict as TypeError and crashed every read
    command with a traceback (exit 1).
    """
    (data_dir / "entries.json").write_text(
        json.dumps({"entries": ["a plain string row"]}), encoding="utf-8"
    )
    with pytest.raises(CorruptedStorageError):
        storage.load_entries()


@pytest.mark.skipif(active_backend() != "json", reason="plants a raw entries.json")
def test_corrupt_row_cli_panel_not_traceback(runner, data_dir):
    (data_dir / "entries.json").write_text(
        json.dumps({"entries": ["a plain string row"]}), encoding="utf-8"
    )
    result = runner.invoke(main, ["list"])
    assert result.exit_code == 2
    assert "Traceback" not in result.output


@pytest.mark.skipif(active_backend() != "json", reason="plants a raw entries.json")
def test_corrupt_row_missing_identity_field_is_clean(data_dir):
    """A row missing id/message/created_at is corrupt the same way."""
    (data_dir / "entries.json").write_text(
        json.dumps({"entries": [{"id": "x", "message": "no created_at"}]}), encoding="utf-8"
    )
    with pytest.raises(CorruptedStorageError):
        storage.load_entries()


@pytest.mark.skipif(active_backend() != "json", reason="plants a raw entries.json")
def test_corrupt_row_with_non_string_message_is_clean(data_dir):
    """A non-string identity field cannot be repaired (repair drops such
    rows), so the load path reports corruption instead of storing a
    value that crashes `search` on .lower()."""
    (data_dir / "entries.json").write_text(
        json.dumps(
            {"entries": [{"id": "x", "message": 42, "created_at": UTC_NOW}]}, ensure_ascii=False
        ),
        encoding="utf-8",
    )
    with pytest.raises(CorruptedStorageError):
        storage.load_entries()


# ---------------------------------------------------------------------------
# Malformed tags values must not poison the tag index
# ---------------------------------------------------------------------------


def test_string_tags_value_loads_as_one_tag(data_dir, runner):
    """A stored `"tags": "solo"` loads as ["solo"] — not the characters
    s/o/l/o that `devlog tags` used to report.

    Regression: Entry.from_dict stored the raw value; every command
    iterating entry.tags then saw characters.
    """
    # Bypass the CLI write path (which validates) the way a hand-edited
    # store would: insert via the storage API.
    storage.add_entry(_entry("11111111-2222-3333-4444-555555555555", "m", tags="solo"))
    entries = storage.load_entries()
    assert entries[0].tags == ["solo"]
    result = runner.invoke(main, ["tags"])
    assert result.exit_code == 0, result.output
    assert "solo" in result.output


def test_null_tags_value_loads_as_no_tags(data_dir):
    storage.add_entry(_entry("11111111-2222-3333-4444-666666666666", "m", tags=None))
    entries = storage.load_entries()
    assert entries[0].tags == []


# ---------------------------------------------------------------------------
# SQLite: pre-write snapshot failure is best-effort (parity with JSON)
# ---------------------------------------------------------------------------


@pytest.mark.skipif(active_backend() != "sqlite", reason="SQLite snapshot path")
def test_sqlite_snapshot_failure_does_not_block_write(runner, data_dir):
    """Regression: with `backups/` unwritable, the FIRST add succeeded
    (empty table → no snapshot) but the SECOND crashed with a raw
    FileExistsError from _snapshot_rows and lost the entry — while the
    identical state worked on the JSON backend."""
    (data_dir / "backups").write_text("not a directory", encoding="utf-8")

    result = runner.invoke(main, ["add", "one", "-q"])
    assert result.exit_code == 0, result.output
    result = runner.invoke(main, ["add", "two", "-q"])
    assert result.exit_code == 0, result.output

    messages = [e.message for e in storage.load_entries()]
    assert messages == ["one", "two"]


@pytest.mark.skipif(active_backend() != "json", reason="JSON parity reference")
def test_json_snapshot_failure_does_not_block_write(runner, data_dir):
    """The JSON backend already swallows snapshot failures (documented
    best-effort) — kept as the parity reference for the SQLite test."""
    (data_dir / "backups").write_text("not a directory", encoding="utf-8")
    result = runner.invoke(main, ["add", "one", "-q"])
    assert result.exit_code == 0, result.output
    result = runner.invoke(main, ["add", "two", "-q"])
    assert result.exit_code == 0, result.output
    assert [e.message for e in storage.load_entries()] == ["one", "two"]


# ---------------------------------------------------------------------------
# Windows file-lock semantics
# ---------------------------------------------------------------------------


@pytest.mark.skipif(sys.platform != "win32", reason="Windows byte-range lock semantics")
def test_windows_read_path_takes_no_byte_range_lock(monkeypatch, data_dir):
    """Regression: msvcrt LK_NBRLCK is an EXCLUSIVE lock, so the JSON
    read path's "shared" lock made two concurrent `devlog list` runs
    fail with a spurious permissions error. Reads now take no lock on
    Windows (the store's read lock never guarded anything real — the
    writer locks a different file, and cross-process write
    serialization lives in the <store>.lock sidecar), so two readers
    coexist exactly like on POSIX."""
    import devlog.storage._base as base

    calls: list[int] = []
    real_locking = base.msvcrt.locking

    def spy_locking(fd, mode, nbytes):
        calls.append(mode)
        return real_locking(fd, mode, nbytes)

    monkeypatch.setattr(base.msvcrt, "locking", spy_locking)

    storage.add_entry(_entry("11111111-2222-3333-4444-777777777777", "seed"))
    calls.clear()  # ignore the write path's exclusive tmp-file lock

    # A pure read must not lock or unlock anything.
    entries = storage.load_entries()
    assert [e.message for e in entries] == ["seed"]
    assert calls == []


@pytest.mark.skipif(active_backend() != "json", reason="JSON replace path")
def test_save_retries_replace_while_reader_holds_file(monkeypatch, data_dir):
    """Regression (Windows): os.replace over a file another process has
    OPEN raises PermissionError (no FILE_SHARE_DELETE), so `add` racing
    any reader aborted with a bogus permissions error and LOST the
    entry. The writer now retries the replace for a bounded window.
    """
    import devlog.storage._json as json_backend

    storage.add_entry(_entry("11111111-2222-3333-4444-888888888888", "seed"))

    real_replace = os.replace
    attempts = {"n": 0}

    def flaky_replace(src, dst):
        attempts["n"] += 1
        if attempts["n"] <= 3:
            raise PermissionError(13, "The process cannot access the file")
        return real_replace(src, dst)

    monkeypatch.setattr(json_backend.os, "replace", flaky_replace)
    storage.save_entries([_entry("11111111-2222-3333-4444-999999999999", "after")])

    assert attempts["n"] == 4  # 3 transient failures + the successful try
    assert [e.message for e in storage.load_entries()] == ["after"]


@pytest.mark.skipif(active_backend() != "json", reason="JSON replace path")
def test_save_reports_clean_error_after_retry_exhaustion(monkeypatch, data_dir):
    """When the replace keeps failing, the caller still gets the clean
    StoragePermissionError (panel + exit 2), never a raw OSError."""
    import devlog.storage._json as json_backend
    from devlog.storage import StoragePermissionError

    storage.add_entry(_entry("11111111-2222-3333-4444-aaaaaaaaaaaa", "seed"))

    def always_busy(src, dst):
        raise PermissionError(13, "The process cannot access the file")

    monkeypatch.setattr(json_backend.os, "replace", always_busy)
    with pytest.raises(StoragePermissionError):
        storage.save_entries([_entry("11111111-2222-3333-4444-bbbbbbbbbbbb", "x")])


# ---------------------------------------------------------------------------
# Undo snapshot with corrupt rows -> clean contract
# ---------------------------------------------------------------------------


@pytest.mark.skipif(active_backend() != "json", reason="plants a raw snapshot file")
def test_undo_corrupt_snapshot_is_clean(runner, data_dir):
    """A pre-write snapshot whose rows are garbage must render the
    corrupt-storage panel, not a raw TypeError from Entry.from_dict."""
    result = runner.invoke(main, ["add", "first", "-q"])
    assert result.exit_code == 0, result.output
    # The first-ever write has no previous state to snapshot; the second
    # one snapshots the 1-entry store.
    result = runner.invoke(main, ["add", "second", "-q"])
    assert result.exit_code == 0, result.output

    backups_dir = data_dir / "backups"
    snapshots = list(backups_dir.glob("entries-*.pre.json"))
    assert snapshots
    snapshots[0].write_text(json.dumps({"entries": ["corrupt"]}), encoding="utf-8")

    result = runner.invoke(main, ["undo", "-y"])
    assert result.exit_code == 2
    assert "Traceback" not in result.output
