"""Tests for the `devlog --interactive` REPL."""

from datetime import datetime, timedelta, timezone

from click.testing import CliRunner

from devlog import storage
from devlog.cli import main

# ---------------------------------------------------------------------------
# interactive REPL
# ---------------------------------------------------------------------------


def test_interactive_no_tty_errors(runner, tmp_path):
    """Without a TTY, --interactive should error out cleanly."""
    result = runner.invoke(main, ["--interactive"])
    assert result.exit_code == 1
    assert "Interactive mode requires a TTY" in result.output


def test_interactive_quit_via_stdin(monkeypatch, tmp_path):
    """When stdin is a TTY (mocked), 'q' should exit cleanly."""
    monkeypatch.setenv("DEVLOG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DEVLOG_INTERACTIVE_FORCE", "1")  # bypass TTY check for tests

    from rich import prompt as _rp

    monkeypatch.setattr(_rp.Prompt, "ask", lambda *a, **kw: "q")

    result = CliRunner().invoke(main, ["--interactive"])
    assert result.exit_code == 0


def test_interactive_help(monkeypatch, tmp_path):
    """'help' at the prompt should list the available commands."""
    monkeypatch.setenv("DEVLOG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DEVLOG_INTERACTIVE_FORCE", "1")

    from rich import prompt as _rp

    responses = iter(["help", "q"])
    monkeypatch.setattr(_rp.Prompt, "ask", lambda *a, **kw: next(responses))

    result = CliRunner().invoke(main, ["--interactive"])
    assert result.exit_code == 0
    # Help shows the available commands (either explicit "Available commands" or
    # the command listing itself)
    assert "Available commands" in result.output or "add" in result.output
    # Every command group + its sub-commands should be discoverable.
    for cmd in [
        "add",
        "show",
        "edit",
        "delete",
        "list",
        "search",
        "today",
        "yesterday",
        "week",
        "tail",
        "tags",
        "tag",
        "merge-tag",
        "stats",
        "calendar",
        "rename-tag",
        "import",
        "completions",
        "export",
        "repair",
        "backup",
        "restore",
        "doctor",
        "theme",
    ]:
        assert cmd in result.output, f"REPL help missing command: {cmd}"


def test_interactive_env_var(monkeypatch, tmp_path):
    """DEVLOG_INTERACTIVE=1 enables interactive mode (still requires TTY unless FORCE)."""
    monkeypatch.setenv("DEVLOG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DEVLOG_INTERACTIVE", "1")
    # No FORCE → still hit the TTY check (which CliRunner's stdin fails).

    result = CliRunner().invoke(main, [])
    assert result.exit_code == 1
    assert "Interactive mode requires a TTY" in result.output


def test_interactive_add_dispatches_to_cli(data_dir, monkeypatch):
    """The REPL must invoke sub-commands through Click's CliRunner.

    Regression: CliRunner(mix_stderr=False) was removed in Click 8.2+;
    every REPL sub-command used to crash with a TypeError.
    """
    monkeypatch.setenv("DEVLOG_INTERACTIVE_FORCE", "1")

    from rich import prompt as _rp

    # Quoted message so shlex doesn't split it across argv tokens.
    responses = iter(['add "hello from repl" -t repltest', "q"])
    monkeypatch.setattr(_rp.Prompt, "ask", lambda *a, **kw: next(responses))

    # No `env=` here so the inner CliRunner() inside the REPL inherits
    # DEVLOG_DATA_DIR from monkeypatch-set os.environ.
    result = CliRunner().invoke(main, ["--interactive"])
    assert result.exit_code == 0
    # No TypeError leak
    assert "TypeError" not in result.output
    assert "mix_stderr" not in result.output
    # Sub-command actually ran
    entries = storage.load_entries()
    assert len(entries) == 1
    assert entries[0].message == "hello from repl"
    assert entries[0].tags == ["repltest"]


def test_interactive_failed_command_prints_error_panel(monkeypatch, tmp_path):
    """A failing sub-command must surface an error panel so the user
    can distinguish it from successful output at a glance.

    Regression: previously, a typo like ``lis`` would dump the Click
    usage block with no visual cue that it was a failure, making the
    REPL confusing.
    """
    monkeypatch.setenv("DEVLOG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DEVLOG_INTERACTIVE_FORCE", "1")

    from rich import prompt as _rp

    # ``lis`` is not a real command. Click will exit 2 with usage text.
    responses = iter(["lis", "q"])
    monkeypatch.setattr(_rp.Prompt, "ask", lambda *a, **kw: next(responses))

    result = CliRunner().invoke(main, ["--interactive"])
    assert result.exit_code == 0  # the REPL itself does not exit
    # The error panel must be present, prefixed to the failed output.
    assert "✘" in result.output
    assert "failed" in result.output
    # The original Click usage text must still appear below the panel.
    assert "Usage" in result.output or "No such command" in result.output


def test_interactive_aliases_dispatch_to_real_commands(data_dir, monkeypatch, seed_entry, utc_iso):
    """REPL aliases l/s/w/y must dispatch to list/search/week/yesterday.

    Regression: ``_print_repl_help`` advertised these aliases, but the
    dispatch loop only special-cased h/help/? and q/quit/exit — every
    alias fell through to the Click group and failed with
    'No such command'.
    """
    monkeypatch.setenv("DEVLOG_INTERACTIVE_FORCE", "1")

    now = datetime.now(tz=timezone.utc)
    seed_entry("e1", "alpha bravo echo", tags=["replalias"])
    seed_entry("e2", "gamma delta foxtrot", utc_iso(now - timedelta(days=1)))

    from rich import prompt as _rp

    cases = [
        ("l -t replalias", "alpha bravo echo"),
        ("s alpha", "alpha bravo echo"),
        ("w", "alpha bravo echo"),
        ("y", "gamma delta foxtrot"),
    ]
    for line, expected in cases:
        responses = iter([line, "q"])
        monkeypatch.setattr(_rp.Prompt, "ask", lambda *a, **kw: next(responses))

        result = CliRunner().invoke(main, ["--interactive"])
        assert result.exit_code == 0
        assert "No such command" not in result.output, f"alias {line!r} not dispatched"
        assert "✘" not in result.output, f"alias {line!r} failed: {result.output!r}"
        assert expected in result.output, f"alias {line!r} missing {expected!r}"


def test_interactive_add_unquoted_multi_word_message(data_dir, monkeypatch):
    """An unquoted multi-word `add` message must become ONE argv token.

    Regression: the dispatch passed every shlex-split word as a separate
    argv entry, so Click's single-value MESSAGE rejected the extras with
    'Got unexpected extra arguments'.
    """
    monkeypatch.setenv("DEVLOG_INTERACTIVE_FORCE", "1")

    from rich import prompt as _rp

    responses = iter(["add multi word repl note -t uno -t dos", "q"])
    monkeypatch.setattr(_rp.Prompt, "ask", lambda *a, **kw: next(responses))

    result = CliRunner().invoke(main, ["--interactive"])
    assert result.exit_code == 0
    assert "Got unexpected extra arguments" not in result.output
    assert "✘" not in result.output
    entries = storage.load_entries()
    assert len(entries) == 1
    assert entries[0].message == "multi word repl note"
    assert entries[0].tags == ["uno", "dos"]


def test_interactive_add_flags_only_keeps_click_validation(data_dir, monkeypatch):
    """`add -t tag` without a message still surfaces Click's error, and
    the flag boundary must not swallow the '-t' flag into the message."""
    monkeypatch.setenv("DEVLOG_INTERACTIVE_FORCE", "1")

    from rich import prompt as _rp

    responses = iter(["add -t orphan", "q"])
    monkeypatch.setattr(_rp.Prompt, "ask", lambda *a, **kw: next(responses))

    result = CliRunner().invoke(main, ["--interactive"])
    assert result.exit_code == 0  # the REPL itself does not exit
    assert "✘" in result.output  # failure surfaced as the error panel
    assert storage.load_entries() == []
