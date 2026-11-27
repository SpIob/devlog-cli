"""Tests for the `devlog import` command."""

import json

from devlog import storage
from devlog.cli import main

# ---------------------------------------------------------------------------
# import
# ---------------------------------------------------------------------------


def test_import_json(runner, data_dir, tmp_path):
    # Create a valid JSON import file
    import_file = tmp_path / "import.json"
    import_file.write_text(
        json.dumps(
            {
                "entries": [
                    {
                        "id": "a1111111-1111-1111-1111-111111111111",
                        "message": "imported one",
                        "tags": ["backend"],
                        "created_at": "2025-01-01T12:00:00Z",
                    },
                    {
                        "id": "a2222222-2222-2222-2222-222222222222",
                        "message": "imported two",
                        "tags": ["frontend"],
                        "created_at": "2025-01-02T12:00:00Z",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    result = runner.invoke(main, ["import", str(import_file)])
    assert result.exit_code == 0
    assert "Imported 2 entries" in result.output
    entries = storage.load_entries()
    assert len(entries) == 2
    assert {e.message for e in entries} == {"imported one", "imported two"}


def test_import_markdown(runner, data_dir, tmp_path):
    import_file = tmp_path / "import.md"
    import_file.write_text(
        "## 2025-01-01 12:00 UTC — a1111111\n\n"
        "imported one\n\n"
        "**Tags:** backend\n\n"
        "---\n"
        "## 2025-01-02 12:00 UTC — a2222222\n\n"
        "imported two\n\n"
        "**Tags:** frontend\n\n"
        "---\n",
        encoding="utf-8",
    )
    result = runner.invoke(main, ["import", str(import_file)])
    assert result.exit_code == 0
    assert "Imported 2 entries" in result.output
    entries = storage.load_entries()
    assert len(entries) == 2


def test_import_idempotent(runner, data_dir, tmp_path, seed_entry):
    # Pre-seed one entry
    seed_entry("existing-1111-1111-1111-111111111111", "existing", tags=["old"])
    import_file = tmp_path / "import.json"
    import_file.write_text(
        json.dumps(
            {
                "entries": [
                    {
                        "id": "existing-1111-1111-1111-111111111111",
                        "message": "existing",
                        "tags": ["old"],
                        "created_at": "2025-01-01T12:00:00Z",
                    },
                    {
                        "id": "new-22222222-2222-2222-2222-222222222222",
                        "message": "imported",
                        "tags": ["new"],
                        "created_at": "2025-01-02T12:00:00Z",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    result = runner.invoke(main, ["import", str(import_file)])
    assert result.exit_code == 0
    assert "Imported 1 entry" in result.output
    assert "skip 1 duplicate" in result.output


def test_import_dry_run(runner, data_dir, tmp_path):
    import_file = tmp_path / "import.json"
    import_file.write_text(
        json.dumps(
            {
                "entries": [
                    {
                        "id": "a1111111-1111-1111-1111-111111111111",
                        "message": "would import",
                        "tags": ["backend"],
                        "created_at": "2025-01-01T12:00:00Z",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    result = runner.invoke(main, ["import", str(import_file), "--dry-run"])
    assert result.exit_code == 0
    assert "DRY RUN" in result.output
    assert "would import 1 entry" in result.output
    entries = storage.load_entries()
    assert len(entries) == 0


def test_import_dry_run_with_quiet_is_silent(runner, data_dir, tmp_path):
    import_file = tmp_path / "import.json"
    import_file.write_text(
        json.dumps(
            {
                "entries": [
                    {
                        "id": "a1111111-1111-1111-1111-111111111111",
                        "message": "would import",
                        "tags": ["backend"],
                        "created_at": "2025-01-01T12:00:00Z",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    result = runner.invoke(main, ["import", str(import_file), "--dry-run", "--quiet"])
    assert result.exit_code == 0
    assert result.output.strip() == ""


def test_import_malformed_json(runner, data_dir, tmp_path):
    import_file = tmp_path / "bad.json"
    import_file.write_text("{not valid json", encoding="utf-8")
    result = runner.invoke(main, ["import", str(import_file)])
    assert result.exit_code != 0
    assert "Invalid JSON" in result.output


def test_import_auto_detect_format(runner, data_dir, tmp_path):
    # .json extension → json
    import_file = tmp_path / "import.json"
    import_file.write_text(
        json.dumps(
            {
                "entries": [
                    {"id": "x", "message": "json", "tags": [], "created_at": "2025-01-01T00:00:00Z"}
                ]
            }
        ),
        encoding="utf-8",
    )
    result = runner.invoke(main, ["import", str(import_file), "--format", "auto", "--quiet"])
    assert result.exit_code == 0

    # .md extension → markdown
    import_file = tmp_path / "import.md"
    import_file.write_text(
        "## 2025-01-01 00:00 UTC — x\n\nmsg\n\n**Tags:** t\n\n---\n", encoding="utf-8"
    )
    result = runner.invoke(main, ["import", str(import_file), "--format", "auto", "--quiet"])
    assert result.exit_code == 0


def test_import_sniffs_format_for_extensionless_file(runner, data_dir, tmp_path):
    import_file = tmp_path / "import"
    import_file.write_text(
        json.dumps(
            {
                "entries": [
                    {"id": "x", "message": "json", "tags": [], "created_at": "2025-01-01T00:00:00Z"}
                ]
            }
        ),
        encoding="utf-8",
    )
    result = runner.invoke(main, ["import", str(import_file), "--format", "auto", "--quiet"])
    assert result.exit_code == 0

    import_file = tmp_path / "import"
    import_file.write_text(
        "## 2025-01-01 00:00 UTC — x\n\nmsg\n\n**Tags:** t\n\n---\n", encoding="utf-8"
    )
    result = runner.invoke(main, ["import", str(import_file), "--format", "auto", "--quiet"])
    assert result.exit_code == 0


def test_import_preserves_stable_ids(runner, data_dir, tmp_path):
    """Import should preserve IDs from the source file when present."""
    import_file = tmp_path / "import.json"
    stable_id = "stable-id-1234-5678-9012-123456789012"
    import_file.write_text(
        json.dumps(
            {
                "entries": [
                    {
                        "id": stable_id,
                        "message": "with stable id",
                        "tags": ["backend"],
                        "created_at": "2025-01-01T12:00:00Z",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    result = runner.invoke(main, ["import", str(import_file), "--quiet"])
    assert result.exit_code == 0
    entries = storage.load_entries()
    assert entries[0].id == stable_id


# ---------------------------------------------------------------------------
# Malformed external payloads (regressions)
# ---------------------------------------------------------------------------


def test_import_json_coerces_malformed_tags(runner, data_dir, tmp_path):
    """`tags: null` / bare-string tags must not store poisoned rows.

    Regression: `Entry(**item)` stored the raw values; afterwards
    `devlog tags` / `devlog stats` crashed on the null, and a string
    tags value was reported as single-character tags.
    """
    import_file = tmp_path / "tags.json"
    import_file.write_text(
        json.dumps(
            {
                "entries": [
                    {
                        "id": "dddddddd-1111-2222-3333-444444444444",
                        "message": "null tags",
                        "tags": None,
                        "created_at": "2025-01-04T00:00:00Z",
                    },
                    {
                        "id": "eeeeeeee-1111-2222-3333-444444444444",
                        "message": "string tags",
                        "tags": "solo",
                        "created_at": "2025-01-05T00:00:00Z",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    result = runner.invoke(main, ["import", str(import_file), "-q"])
    assert result.exit_code == 0, result.output
    entries = {e.message: e for e in storage.load_entries()}
    assert entries["null tags"].tags == []
    assert entries["string tags"].tags == ["solo"]
    # The tag index must be usable and free of single-character ghosts.
    result = runner.invoke(main, ["tags"])
    assert result.exit_code == 0, result.output
    assert "solo" in result.output
    for ch in "abcd":
        assert f"\n{ch} " not in result.output


def test_import_json_rejects_unparseable_created_at(runner, data_dir, tmp_path):
    """A row whose created_at cannot be parsed is counted unreadable
    instead of stored (it would poison date bucketing downstream)."""
    import_file = tmp_path / "badts.json"
    import_file.write_text(
        json.dumps(
            {
                "entries": [
                    {
                        "id": "ffffffff-1111-2222-3333-444444444444",
                        "message": "good row",
                        "created_at": "2025-01-06T00:00:00Z",
                    },
                    {
                        "id": "aaaaaaaa-9999-2222-3333-444444444444",
                        "message": "bad timestamp",
                        "created_at": "not-a-date",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    result = runner.invoke(main, ["import", str(import_file)])
    assert result.exit_code == 0, result.output
    assert "Ignored 1 unreadable row" in result.output
    assert [e.message for e in storage.load_entries()] == ["good row"]


def test_import_holds_write_lock_during_read_modify_write(runner, data_dir, tmp_path, monkeypatch):
    """The import write path must hold the cross-process write lock from
    its load through its save (facade invariant). Without it, a
    concurrent `add` completing inside the parse window is silently
    overwritten by the stale full replace.
    """
    from devlog import storage as storage_module
    from devlog.storage._base import _HELD_LOCKS

    # Backend-aware: the sidecar is <store>.lock (entries.json.lock on
    # the JSON backend, entries.db.lock on SQLite).
    store = storage_module.get_store_path()
    lock_key = str(store.parent / (store.name + ".lock"))
    seen: dict = {}
    orig_load = storage_module.load_entries

    def spy_load():
        seen["held"] = lock_key in _HELD_LOCKS
        return orig_load()

    monkeypatch.setattr(storage_module, "load_entries", spy_load)

    import_file = tmp_path / "in.json"
    import_file.write_text(
        json.dumps(
            {
                "entries": [
                    {
                        "id": "cccccccc-1111-2222-3333-444444444444",
                        "message": "locky",
                        "created_at": "2025-01-03T00:00:00Z",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    result = runner.invoke(main, ["import", str(import_file), "-q"])
    assert result.exit_code == 0, result.output
    assert seen.get("held") is True


# ---------------------------------------------------------------------------
# Markdown round-trip with tricky message content (regression)
# ---------------------------------------------------------------------------


def test_markdown_roundtrip_preserves_tricky_messages(runner, data_dir, tmp_path, monkeypatch):
    """export → import must preserve messages containing `---` or
    `**Tags:**` lines, plus full-precision timestamps.

    Regression: the parser cut each block at the first `---` and read
    the first `**Tags:**` line, so such messages were silently
    truncated, retagged, and degraded to minute precision.
    """
    from click.testing import CliRunner

    from devlog.models import Entry

    storage.add_entry(
        Entry(
            id="aaaaaaaa-1111-2222-3333-444444444444",
            message="line one\n---\nline three",
            tags=["keep2"],
            created_at="2025-06-10T10:22:33Z",
        )
    )
    storage.add_entry(
        Entry(
            id="bbbbbbbb-1111-2222-3333-444444444444",
            message="before\n**Tags:** fake, injected\nafter",
            tags=["keep3"],
            created_at="2025-06-11T10:22:34Z",
        )
    )
    out = tmp_path / "exp.md"
    result = runner.invoke(main, ["export", "-o", str(out), "-q"])
    assert result.exit_code == 0, result.output

    fresh = tmp_path / "fresh"
    fresh.mkdir()
    monkeypatch.setenv("DEVLOG_DATA_DIR", str(fresh))
    fresh_runner = CliRunner()
    result = fresh_runner.invoke(main, ["import", str(out), "-q"])
    assert result.exit_code == 0, result.output

    by_message = {e.message: e for e in storage.load_entries()}
    e1 = by_message["line one\n---\nline three"]
    assert e1.tags == ["keep2"]
    assert e1.created_at == "2025-06-10T10:22:33Z"
    e2 = by_message["before\n**Tags:** fake, injected\nafter"]
    assert e2.tags == ["keep3"]
    assert e2.created_at == "2025-06-11T10:22:34Z"
