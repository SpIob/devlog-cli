"""Tests for the `devlog view` command group (saved filter views)."""

from __future__ import annotations

import json

from devlog import storage
from devlog._time import utc_now_iso
from devlog.cli import main
from devlog.models import Entry

# ---------------------------------------------------------------------------
# Description metadata (regressions)
# ---------------------------------------------------------------------------


def test_view_list_and_show_display_description(runner, data_dir):
    """Regression: `view save --description` stored the description but
    ``list_views`` dropped the key when re-reading, so the Description
    column always showed a placeholder and `view show -q` omitted it.
    """
    result = runner.invoke(main, ["view", "save", "bugs", "-t", "work", "-d", "All work entries"])
    assert result.exit_code == 0, result.output

    result = runner.invoke(main, ["view", "list"])
    assert result.exit_code == 0, result.output
    assert "All work entries" in result.output

    result = runner.invoke(main, ["view", "show", "bugs"])
    assert result.exit_code == 0, result.output
    assert "All work entries" in result.output

    result = runner.invoke(main, ["view", "show", "bugs", "-q"])
    assert result.exit_code == 0, result.output
    obj = json.loads(result.output)
    assert obj["description"] == "All work entries"


def test_description_only_view_is_listed_and_runnable(runner, data_dir):
    """Regression: a view saved with only --description printed 'Saved
    view' but then vanished — list_views dropped it and `view run`
    answered 'View not found' immediately after a successful save."""
    result = runner.invoke(main, ["view", "save", "notes", "-d", "just notes"])
    assert result.exit_code == 0, result.output

    result = runner.invoke(main, ["view", "list"])
    assert result.exit_code == 0, result.output
    assert "notes" in result.output

    result = runner.invoke(main, ["view", "run", "notes"])
    assert result.exit_code == 0, result.output


def test_empty_view_save_is_rejected(runner, data_dir):
    """A view with no filters and no description could never be listed
    or run — reject the save instead of printing a success lie."""
    result = runner.invoke(main, ["view", "save", "void"])
    assert result.exit_code == 1
    assert "Cannot save an empty view" in result.output


# ---------------------------------------------------------------------------
# Limit validation (regression)
# ---------------------------------------------------------------------------


def test_view_save_rejects_non_positive_limit(runner, data_dir):
    """`view save -n 0` used to store a limit that silently meant
    'unlimited'; every other command rejects non-positive limits."""
    result = runner.invoke(main, ["view", "save", "v0", "-n", "0"])
    assert result.exit_code == 1
    assert "positive integer" in result.output
    # And nothing was saved
    result = runner.invoke(main, ["view", "show", "v0"])
    assert result.exit_code == 1


def test_view_run_rejects_non_positive_limit_override(runner, data_dir):
    """Regression: `view run <name> -n 0` / `-n -5` silently showed ALL
    matching entries instead of failing like `list -n 0` does."""
    storage.add_entry(
        Entry(
            id="11111111-aaaa-bbbb-cccc-000000000001",
            message="only",
            tags=[],
            created_at=utc_now_iso(),
        )
    )
    result = runner.invoke(main, ["view", "save", "v", "-t", "nope-tag"])
    assert result.exit_code == 0, result.output

    for bad in ("0", "-5"):
        result = runner.invoke(main, ["view", "run", "v", "-n", bad])
        assert result.exit_code == 1, result.output
        assert "positive integer" in result.output


# ---------------------------------------------------------------------------
# Saved sort (regression)
# ---------------------------------------------------------------------------


def test_view_run_honors_saved_sort_updated_at(runner, data_dir):
    """Regression: `view save --sort updated_at` was accepted and stored
    but `view run` never read it — results always sorted by created_at
    descending."""
    # a: created first, edited last → newest updated_at
    storage.add_entry(
        Entry(
            id="aaaaaaaa-1111-2222-3333-444444444444",
            message="edited entry",
            tags=[],
            created_at="2025-01-01T00:00:00Z",
            updated_at="2025-06-01T00:00:00Z",
        )
    )
    storage.add_entry(
        Entry(
            id="bbbbbbbb-1111-2222-3333-444444444444",
            message="middle entry",
            tags=[],
            created_at="2025-02-01T00:00:00Z",
        )
    )
    storage.add_entry(
        Entry(
            id="cccccccc-1111-2222-3333-444444444444",
            message="newest created",
            tags=[],
            created_at="2025-03-01T00:00:00Z",
        )
    )

    result = runner.invoke(
        main, ["view", "save", "recent-edits", "--sort", "updated_at", "-n", "10"]
    )
    assert result.exit_code == 0, result.output

    result = runner.invoke(main, ["view", "run", "recent-edits", "-q"])
    assert result.exit_code == 0, result.output
    ids = [json.loads(line)["id"] for line in result.output.splitlines() if line.strip()]
    # created_at sorting (the old buggy behavior) would have put c first.
    assert ids[0] == "aaaaaaaa-1111-2222-3333-444444444444"
