"""Tests for the shared date-range parser and filter (`--since` / `--until`)."""

import datetime

import pytest

from devlog._dates import _filter_by_date, _parse_date_bound
from devlog.cli import main
from devlog.models import Entry

# ---------------------------------------------------------------------------
# Local helpers for unit tests (testing _filter_by_date directly)
# ---------------------------------------------------------------------------


def _mk_entry(eid, when_iso):
    return Entry(id=eid, message=f"msg-{eid[:4]}", tags=[], created_at=when_iso)


def _utc_iso(year, month, day, hour=12, minute=0, second=0):
    """Local helper for unit tests - takes date parts, not datetime object."""
    return datetime.datetime(
        year, month, day, hour, minute, second, tzinfo=datetime.timezone.utc
    ).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# Parser tests
# ---------------------------------------------------------------------------


def test_parse_date_only():
    dt = _parse_date_bound("2025-01-15")
    assert dt == datetime.datetime(2025, 1, 15, tzinfo=datetime.timezone.utc)


def test_parse_date_only_upper_inclusive():
    dt = _parse_date_bound("2025-01-15", is_upper=True)
    assert dt == datetime.datetime(2025, 1, 15, 23, 59, 59, tzinfo=datetime.timezone.utc)


def test_parse_iso_z():
    dt = _parse_date_bound("2025-01-15T10:30:00Z")
    assert dt == datetime.datetime(2025, 1, 15, 10, 30, 0, tzinfo=datetime.timezone.utc)


def test_parse_iso_with_offset_normalised_to_utc():
    dt = _parse_date_bound("2025-01-15T10:30:00+05:00")
    # 10:30 +05:00 == 05:30 UTC
    assert dt == datetime.datetime(2025, 1, 15, 5, 30, 0, tzinfo=datetime.timezone.utc)


def test_parse_space_separator():
    dt = _parse_date_bound("2025-01-15 10:30")
    assert dt == datetime.datetime(2025, 1, 15, 10, 30, 0, tzinfo=datetime.timezone.utc)


def test_parse_today():
    dt = _parse_date_bound("today")
    now_utc = datetime.datetime.now(tz=datetime.timezone.utc)
    assert dt.date() == now_utc.date()
    assert dt.hour == 0


def test_parse_yesterday():
    dt = _parse_date_bound("yesterday")
    now_utc = datetime.datetime.now(tz=datetime.timezone.utc)
    assert dt.date() == (now_utc - datetime.timedelta(days=1)).date()


def test_parse_relative_days():
    dt = _parse_date_bound("7d")
    now_utc = datetime.datetime.now(tz=datetime.timezone.utc)
    assert dt.date() == (now_utc - datetime.timedelta(days=7)).date()


def test_parse_relative_weeks():
    dt = _parse_date_bound("2w")
    now_utc = datetime.datetime.now(tz=datetime.timezone.utc)
    assert dt.date() == (now_utc - datetime.timedelta(weeks=2)).date()


def test_parse_empty_string_errors():
    with pytest.raises(Exception) as exc_info:
        _parse_date_bound("")
    assert "empty" in str(exc_info.value).lower() or "invalid" in str(exc_info.value).lower()


def test_parse_garbage_errors():
    with pytest.raises(Exception) as exc_info:
        _parse_date_bound("not-a-date")
    assert "Invalid date" in str(exc_info.value)


def test_parse_partial_date_errors():
    with pytest.raises(Exception) as exc_info:
        _parse_date_bound("2025-01")
    assert "Invalid date" in str(exc_info.value)


# ---------------------------------------------------------------------------
# Filter tests
# ---------------------------------------------------------------------------


def _mk_entry(eid, when_iso):
    return Entry(id=eid, message=f"msg-{eid[:4]}", tags=[], created_at=when_iso)


def test_filter_no_bounds_returns_all():
    entries = [
        _mk_entry("11111111-1111-1111-1111-111111111111", _utc_iso(2024, 1, 1)),
        _mk_entry("22222222-2222-2222-2222-222222222222", _utc_iso(2025, 6, 1)),
    ]
    out = _filter_by_date(entries, None, None)
    assert out == entries


def test_filter_since_only():
    entries = [
        _mk_entry("11111111-1111-1111-1111-111111111111", _utc_iso(2024, 1, 1)),
        _mk_entry("22222222-2222-2222-2222-222222222222", _utc_iso(2025, 6, 1)),
    ]
    since = _parse_date_bound("2025-01-01")
    out = _filter_by_date(entries, since, None)
    assert len(out) == 1
    assert out[0].id.startswith("22222222")


def test_filter_until_only_inclusive():
    entries = [
        _mk_entry("11111111-1111-1111-1111-111111111111", _utc_iso(2024, 1, 1)),
        _mk_entry("22222222-2222-2222-2222-222222222222", _utc_iso(2025, 6, 1)),
        _mk_entry("33333333-3333-3333-3333-333333333333", _utc_iso(2025, 12, 31)),
    ]
    until = _parse_date_bound("2025-06-01", is_upper=True)
    out = _filter_by_date(entries, None, until)
    ids = {e.id for e in out}
    # 2025-06-01 is included (upper bound is end-of-day).
    assert "22222222-2222-2222-2222-222222222222" in ids
    # 2025-12-31 is after the upper bound.
    assert "33333333-3333-3333-3333-333333333333" not in ids
    # 2024-01-01 is before the upper bound — only an issue if a `since` were also set.
    assert "11111111-1111-1111-1111-111111111111" in ids


def test_filter_window_both_bounds():
    entries = [
        _mk_entry("11111111-1111-1111-1111-111111111111", _utc_iso(2024, 12, 31)),
        _mk_entry("22222222-2222-2222-2222-222222222222", _utc_iso(2025, 3, 15)),
        _mk_entry("33333333-3333-3333-3333-333333333333", _utc_iso(2025, 6, 1)),
    ]
    since = _parse_date_bound("2025-01-01")
    until = _parse_date_bound("2025-06-01", is_upper=True)
    out = _filter_by_date(entries, since, until)
    assert len(out) == 2
    assert {e.id for e in out} == {
        "22222222-2222-2222-2222-222222222222",
        "33333333-3333-3333-3333-333333333333",
    }


def test_filter_drops_unparseable_timestamps():
    entries = [
        _mk_entry("11111111-1111-1111-1111-111111111111", _utc_iso(2025, 3, 1)),
        Entry(id="bad", message="bad", tags=[], created_at="not-a-date"),
    ]
    out = _filter_by_date(entries, _parse_date_bound("2025-01-01"), None)
    assert len(out) == 1
    assert out[0].id.startswith("11111111")


# ---------------------------------------------------------------------------
# CLI integration: --since / --until on `list`
# ---------------------------------------------------------------------------


def test_list_since_filter(runner, data_dir, seed_entry, utc_iso):
    from datetime import datetime, timezone

    seed_entry(
        "aaaaaaaa-1111-1111-1111-111111111111",
        "old",
        utc_iso(datetime(2024, 1, 1, 12, 0, 0, tzinfo=timezone.utc)),
    )
    seed_entry(
        "bbbbbbbb-2222-2222-2222-222222222222",
        "new",
        utc_iso(datetime(2025, 6, 1, 12, 0, 0, tzinfo=timezone.utc)),
    )
    result = runner.invoke(main, ["list", "--since", "2025-01-01"])
    assert result.exit_code == 0
    assert "new" in result.output
    assert "old" not in result.output


def test_list_until_filter(runner, data_dir, seed_entry, utc_iso):
    from datetime import datetime, timezone

    seed_entry(
        "aaaaaaaa-1111-1111-1111-111111111111",
        "old",
        utc_iso(datetime(2024, 1, 1, 12, 0, 0, tzinfo=timezone.utc)),
    )
    seed_entry(
        "bbbbbbbb-2222-2222-2222-222222222222",
        "new",
        utc_iso(datetime(2025, 6, 1, 12, 0, 0, tzinfo=timezone.utc)),
    )
    result = runner.invoke(main, ["list", "--until", "2024-12-31"])
    assert result.exit_code == 0
    assert "old" in result.output
    assert "new" not in result.output


def test_list_window(runner, data_dir, seed_entry, utc_iso):
    from datetime import datetime, timezone

    seed_entry(
        "aaaaaaaa-1111-1111-1111-111111111111",
        "before",
        utc_iso(datetime(2024, 1, 1, 12, 0, 0, tzinfo=timezone.utc)),
    )
    seed_entry(
        "bbbbbbbb-2222-2222-2222-222222222222",
        "inside",
        utc_iso(datetime(2025, 6, 1, 12, 0, 0, tzinfo=timezone.utc)),
    )
    seed_entry(
        "cccccccc-3333-3333-3333-333333333333",
        "after",
        utc_iso(datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)),
    )
    result = runner.invoke(
        main,
        ["list", "--since", "2025-01-01", "--until", "2025-12-31"],
    )
    assert result.exit_code == 0
    assert "inside" in result.output
    assert "before" not in result.output
    assert "after" not in result.output


def test_list_invalid_since(runner, data_dir):
    result = runner.invoke(main, ["list", "--since", "garbage"])
    assert result.exit_code != 0
    assert "Invalid date" in result.output


def test_list_natural_today(runner, data_dir, seed_entry, utc_iso):
    from datetime import datetime, timezone

    today_iso = utc_iso(datetime.now(tz=timezone.utc))
    seed_entry("aaaaaaaa-1111-1111-1111-111111111111", "today msg", today_iso)
    result = runner.invoke(main, ["list", "--since", "today"])
    assert result.exit_code == 0
    assert "today msg" in result.output


def test_list_relative_days(runner, data_dir, seed_entry, utc_iso):
    from datetime import datetime, timedelta, timezone

    # Seed an entry 30 days ago — should NOT match a 7d filter
    old = utc_iso(datetime.now(tz=timezone.utc) - timedelta(days=30))
    recent = utc_iso(datetime.now(tz=timezone.utc))
    seed_entry("aaaaaaaa-1111-1111-1111-111111111111", "old30", old)
    seed_entry("bbbbbbbb-2222-2222-2222-222222222222", "recent", recent)
    result = runner.invoke(main, ["list", "--since", "7d"])
    assert result.exit_code == 0
    assert "recent" in result.output
    assert "old30" not in result.output


# ---------------------------------------------------------------------------
# Tier 1: Nh/Nm support in --since/--until
# ---------------------------------------------------------------------------


def test_parse_relative_hours():
    dt = _parse_date_bound("4h")
    now_utc = datetime.datetime.now(tz=datetime.timezone.utc)
    # Should be roughly 4 hours ago
    diff = now_utc - dt
    assert datetime.timedelta(hours=3, minutes=55) <= diff <= datetime.timedelta(hours=4, minutes=5)


def test_parse_relative_minutes():
    dt = _parse_date_bound("30m")
    now_utc = datetime.datetime.now(tz=datetime.timezone.utc)
    diff = now_utc - dt
    assert datetime.timedelta(minutes=25) <= diff <= datetime.timedelta(minutes=35)


def test_list_relative_hours(runner, data_dir, seed_entry, utc_iso):
    from datetime import datetime, timedelta, timezone

    # Entry from 5 hours ago (should NOT match 2h)
    old = utc_iso(datetime.now(tz=timezone.utc) - timedelta(hours=5))
    # Entry from 1 hour ago (should match 2h)
    recent = utc_iso(datetime.now(tz=timezone.utc) - timedelta(hours=1))
    seed_entry("aaaaaaaa-1111-1111-1111-111111111111", "old5h", old)
    seed_entry("bbbbbbbb-2222-2222-2222-222222222222", "recent1h", recent)
    result = runner.invoke(main, ["list", "--since", "2h"])
    assert result.exit_code == 0
    assert "recent1h" in result.output
    assert "old5h" not in result.output


def test_list_relative_minutes(runner, data_dir, seed_entry, utc_iso):
    from datetime import datetime, timedelta, timezone

    # Entry from 45 minutes ago (should NOT match 15m)
    old = utc_iso(datetime.now(tz=timezone.utc) - timedelta(minutes=45))
    # Entry from 5 minutes ago (should match 15m)
    recent = utc_iso(datetime.now(tz=timezone.utc) - timedelta(minutes=5))
    seed_entry("aaaaaaaa-1111-1111-1111-111111111111", "old45m", old)
    seed_entry("bbbbbbbb-2222-2222-2222-222222222222", "recent5m", recent)
    result = runner.invoke(main, ["list", "--since", "15m"])
    assert result.exit_code == 0
    assert "recent5m" in result.output
    assert "old45m" not in result.output


def test_since_4h_until_1h_window(runner, data_dir, seed_entry, utc_iso):
    from datetime import datetime, timedelta, timezone

    # Entry from 5 hours ago (outside window)
    e1 = utc_iso(datetime.now(tz=timezone.utc) - timedelta(hours=5))
    # Entry from 3 hours ago (inside 4h..1h window)
    e2 = utc_iso(datetime.now(tz=timezone.utc) - timedelta(hours=3))
    # Entry from 30 minutes ago (outside window, too recent)
    e3 = utc_iso(datetime.now(tz=timezone.utc) - timedelta(minutes=30))
    seed_entry("11111111-1111-1111-1111-111111111111", "too-old", e1)
    seed_entry("22222222-2222-2222-2222-222222222222", "inside", e2)
    seed_entry("33333333-3333-3333-3333-333333333333", "too-recent", e3)
    result = runner.invoke(main, ["list", "--since", "4h", "--until", "1h"])
    assert result.exit_code == 0
    assert "inside" in result.output
    assert "too-old" not in result.output
    assert "too-recent" not in result.output


# ---------------------------------------------------------------------------
# CLI integration: --since / --until on `search`
# ---------------------------------------------------------------------------


def test_search_since(runner, data_dir, seed_entry, utc_iso):
    from datetime import datetime, timezone

    seed_entry(
        "aaaaaaaa-1111-1111-1111-111111111111",
        "auth pass",
        utc_iso(datetime(2024, 1, 1, 12, 0, 0, tzinfo=timezone.utc)),
    )
    seed_entry(
        "bbbbbbbb-2222-2222-2222-222222222222",
        "auth fail",
        utc_iso(datetime(2025, 6, 1, 12, 0, 0, tzinfo=timezone.utc)),
    )
    result = runner.invoke(main, ["search", "auth", "--since", "2025-01-01"])
    assert result.exit_code == 0
    assert "auth fail" in result.output
    assert "auth pass" not in result.output


# ---------------------------------------------------------------------------
# CLI integration: --since / --until on `export`
# ---------------------------------------------------------------------------


def test_export_since(tmp_path, data_dir, seed_entry, utc_iso, runner):
    from datetime import datetime, timezone

    seed_entry(
        "aaaaaaaa-1111-1111-1111-111111111111",
        "old export",
        utc_iso(datetime(2024, 1, 1, 12, 0, 0, tzinfo=timezone.utc)),
    )
    seed_entry(
        "bbbbbbbb-2222-2222-2222-222222222222",
        "new export",
        utc_iso(datetime(2025, 6, 1, 12, 0, 0, tzinfo=timezone.utc)),
    )
    out_path = tmp_path / "out.md"
    result = runner.invoke(
        main,
        ["export", "--output", str(out_path), "--since", "2025-01-01", "--quiet"],
    )
    assert result.exit_code == 0
    body = out_path.read_text(encoding="utf-8")
    assert "new export" in body
    assert "old export" not in body


# ---------------------------------------------------------------------------
# Regressions: --preset honours DEVLOG_TZ; `on` rejects impossible dates
# ---------------------------------------------------------------------------


def test_filter_pipeline_preset_resolves_local_tz(monkeypatch):
    """``filter_pipeline`` must pass the caller's DEVLOG_TZ zone into
    ``resolve_preset`` — preset boundaries are LOCAL days, the same
    convention as --since/--until.

    Regression: resolve_preset was called without tz, so every --preset
    computed UTC day bounds and `list --preset today` silently
    disagreed with `list --since today` for non-UTC users.
    """
    from devlog import _dates
    from devlog import _filter as filter_mod

    monkeypatch.setenv("DEVLOG_TZ", "Asia/Tokyo")
    captured: dict = {}
    orig = _dates.resolve_preset

    def spy(preset, **kwargs):
        captured["tz"] = kwargs.get("tz")
        return orig(preset, **kwargs)

    monkeypatch.setattr(_dates, "resolve_preset", spy)
    filter_mod.filter_pipeline([], preset="today")
    assert captured["tz"] is not None
    assert str(captured["tz"]) == "Asia/Tokyo"


def test_list_preset_today_matches_since_today_when_local_differs_from_utc(
    runner, data_dir, monkeypatch
):
    """End-to-end: in a zone whose local date currently differs from the
    UTC date, `list --preset today` must return the same rows as
    `list --since today`."""
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo

    from click.testing import CliRunner

    from devlog import storage
    from devlog.models import Entry

    now = datetime.now(timezone.utc)
    # (zone, local hour) pairs whose 0X:00 local lands on a UTC date
    # that differs from the run-time UTC date, whenever the zone's
    # local date differs from UTC at all.
    for name, local_hour in (("Etc/GMT+12", 3), ("Pacific/Kiritimati", 23)):
        z = ZoneInfo(name)
        if now.astimezone(z).date() != now.date():
            zone, hour = name, local_hour
            break
    else:
        raise AssertionError("no candidate zone differs from UTC right now")

    tzinfo = ZoneInfo(zone)
    local_today = datetime.now(tz=tzinfo).date()
    target_local = datetime(
        local_today.year, local_today.month, local_today.day, hour, 0, tzinfo=tzinfo
    )
    created_at = target_local.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    storage.add_entry(
        Entry(
            id="eeeeeeee-1111-2222-3333-444444444444",
            message="edge entry",
            tags=[],
            created_at=created_at,
        )
    )

    monkeypatch.setenv("DEVLOG_TZ", zone)
    zrunner = CliRunner(env={"DEVLOG_DATA_DIR": str(data_dir), "DEVLOG_TZ": zone})
    preset = zrunner.invoke(main, ["list", "--preset", "today", "-q"])
    assert preset.exit_code == 0, preset.output
    since = zrunner.invoke(main, ["list", "--since", "today", "-q"])
    assert since.exit_code == 0, since.output
    assert preset.output == since.output
    assert "edge entry" in preset.output


def test_on_rejects_impossible_calendar_date(runner):
    """Regression: `devlog on 2026-02-30` leaked a raw ValueError
    traceback (exit 1) instead of the clean error + exit 2 that
    `on notadate` and `week --day 2026-02-30` produce."""
    result = runner.invoke(main, ["on", "2026-02-30"])
    assert result.exit_code == 2
    assert "Traceback" not in result.output
    assert "Invalid date" in result.output
