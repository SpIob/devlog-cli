"""Regression tests for the template-system fixes.

Each test pins one defect found by the adversarial review pass:

- a JSON *string* ``tags`` value in a template file was iterated
  character-by-character, storing bogus per-char tags on entries
  (``"bug"`` → ``["b", "u", "g"]``),
- the blanket post-substitution regex blanked ANY remaining ``{…}``,
  destroying braces inside user-supplied values and re-expanding
  placeholders contained in them,
- templates were looked up by filename while ``template list`` showed
  the JSON ``name`` field, so a mismatched file was listed but neither
  editable nor deletable by either name,
- ``template edit`` rebuilt the template with the edited JSON ``name``
  and saved it, writing a NEW file while the old one stayed behind.
"""

from __future__ import annotations

import json

from conftest import first_json_obj

from devlog.cli import main


def _plant_template(data_dir, filename, payload):
    """Write a template JSON file directly (hand-edited files are valid input)."""
    tdir = data_dir / "templates"
    tdir.mkdir(parents=True, exist_ok=True)
    path = tdir / filename
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# Bug 1: string `tags` iterated char-by-char into per-character tags
# ---------------------------------------------------------------------------


def test_template_string_tags_stored_as_one_tag(runner, data_dir):
    """`"tags": "bug"` yields the single tag `bug`, not b/u/g."""
    _plant_template(
        data_dir,
        "t1.json",
        {"name": "t1", "message": "hi {x}", "tags": "bug", "variables": {"x": "X"}},
    )
    result = runner.invoke(main, ["add", "--template", "t1", "--var", "x=1", "-q"])
    assert result.exit_code == 0, result.output

    entry = first_json_obj(runner.invoke(main, ["list", "-q", "--all"]).output)
    assert entry["tags"] == ["bug"]


def test_template_tags_non_string_non_list_means_no_tags(runner, data_dir):
    """None/number/dict `tags` values are treated as no tags, not iterated."""
    for i, raw in enumerate((None, 42, {"a": 1})):
        name = f"weirdtags{i}"
        _plant_template(
            data_dir,
            f"{name}.json",
            {"name": name, "message": "m {x}", "tags": raw, "variables": {"x": "X"}},
        )
        result = runner.invoke(main, ["add", "--template", name, "--var", "x=1", "-q"])
        assert result.exit_code == 0, result.output

    listing = runner.invoke(main, ["list", "-q", "--all"])
    tags = [json.loads(line)["tags"] for line in listing.output.splitlines() if line.strip()]
    assert len(tags) == 3
    assert all(t == [] for t in tags)


def test_template_tags_list_still_kept(runner, data_dir):
    """A proper `tags` list passes through the coercion unchanged."""
    _plant_template(
        data_dir,
        "tlist.json",
        {"name": "tlist", "message": "m {x}", "tags": ["a", "b"], "variables": {"x": "X"}},
    )
    result = runner.invoke(main, ["add", "--template", "tlist", "--var", "x=1", "-q"])
    assert result.exit_code == 0, result.output

    entry = first_json_obj(runner.invoke(main, ["list", "-q", "--all"]).output)
    assert entry["tags"] == ["a", "b"]


# ---------------------------------------------------------------------------
# Bug 2: blanket regex destroyed braces inside substituted values
# ---------------------------------------------------------------------------


def test_expand_keeps_braces_inside_var_values(runner, data_dir):
    """`--var 'json={"a": 1}'` must survive expansion verbatim."""
    _plant_template(
        data_dir,
        "cfg.json",
        {
            "name": "cfg",
            "message": "Config: {json}",
            "tags": [],
            "variables": {"json": "Config JSON"},
        },
    )
    result = runner.invoke(main, ["add", "--template", "cfg", "--var", 'json={"a": 1}', "-q"])
    assert result.exit_code == 0, result.output

    entry = first_json_obj(runner.invoke(main, ["list", "-q", "--all"]).output)
    assert entry["message"] == 'Config: {"a": 1}'


def test_expand_never_re_expands_substituted_values(runner, data_dir):
    """A value containing another declared placeholder is not re-expanded."""
    _plant_template(
        data_dir,
        "two.json",
        {"name": "two", "message": "A {x} B {y}", "tags": [], "variables": {"x": "X", "y": "Y"}},
    )
    result = runner.invoke(
        main, ["add", "--template", "two", "--var", "x={y}", "--var", "y=REAL", "-q"]
    )
    assert result.exit_code == 0, result.output

    entry = first_json_obj(runner.invoke(main, ["list", "-q", "--all"]).output)
    assert entry["message"] == "A {y} B REAL"


# ---------------------------------------------------------------------------
# Bug 3: lookup by filename vs JSON-name mismatch
# ---------------------------------------------------------------------------


def test_template_deletable_by_json_name_when_filename_differs(runner, data_dir):
    """Whatever `template list` shows is deletable by that same name."""
    path = _plant_template(
        data_dir,
        "t3file.json",
        {"name": "t3alias", "message": "hello", "tags": [], "variables": {}},
    )
    listing = runner.invoke(main, ["template", "list", "-q"])
    assert listing.exit_code == 0, listing.output
    names = [json.loads(line)["name"] for line in listing.output.splitlines() if line.strip()]
    assert "t3alias" in names  # listed under its JSON name...

    result = runner.invoke(main, ["template", "delete", "t3alias", "-y"])
    assert result.exit_code == 0, result.output
    assert not path.exists()  # ...and deletable by that same name


def test_get_template_json_name_precedence_with_stem_fallback(data_dir):
    """get_template matches the JSON `name` first, file stem as fallback."""
    from devlog._templates import get_template

    _plant_template(
        data_dir,
        "t3file.json",
        {"name": "t3alias", "message": "hello", "tags": [], "variables": {}},
    )
    by_json_name = get_template("t3alias")
    assert by_json_name is not None
    assert by_json_name.message == "hello"

    by_stem = get_template("t3file")
    assert by_stem is not None
    assert by_stem.message == "hello"


# ---------------------------------------------------------------------------
# Bug 4: `template edit` honoured a renamed `name` field (orphaned file)
# ---------------------------------------------------------------------------


def test_template_edit_keeps_original_identity(runner, data_dir, monkeypatch):
    """A `name` change in $EDITOR must not fork the template into a new file."""
    import devlog.cli._shared as cli_shared

    path = _plant_template(
        data_dir,
        "t4.json",
        {"name": "t4", "description": "d", "tags": [], "message": "m4", "variables": {}},
    )

    def rename_editor(content):
        data = json.loads(content)
        data["name"] = "t4renamed"
        data["message"] = "edited message"
        return json.dumps(data, indent=2, ensure_ascii=False)

    monkeypatch.setattr(cli_shared, "_edit_in_editor", rename_editor)
    result = runner.invoke(main, ["template", "edit", "t4"])
    assert result.exit_code == 0, result.output
    assert "Updated template: t4" in result.output

    # The original file was updated in place; no renamed copy exists.
    assert sorted(p.name for p in (data_dir / "templates").glob("*.json")) == ["t4.json"]
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk["name"] == "t4"
    assert on_disk["message"] == "edited message"


def test_template_edit_by_json_name_updates_mismatched_file(runner, data_dir, monkeypatch):
    """A file whose JSON name differs from its filename is editable by the
    listed name, and the edit lands in the original file."""
    import devlog.cli._shared as cli_shared

    path = _plant_template(
        data_dir,
        "t6file.json",
        {"name": "t6alias", "description": "", "tags": [], "message": "old", "variables": {}},
    )
    monkeypatch.setattr(
        cli_shared,
        "_edit_in_editor",
        lambda content: json.dumps({**json.loads(content), "message": "new"}),
    )
    result = runner.invoke(main, ["template", "edit", "t6alias"])
    assert result.exit_code == 0, result.output

    assert sorted(p.name for p in (data_dir / "templates").glob("*.json")) == ["t6file.json"]
    assert json.loads(path.read_text(encoding="utf-8"))["message"] == "new"


def test_template_edit_non_object_json_clean_error(runner, data_dir, monkeypatch):
    """A hand-edited non-object buffer is a clean error, never a traceback."""
    import devlog.cli._shared as cli_shared

    _plant_template(
        data_dir,
        "t5.json",
        {"name": "t5", "description": "", "tags": [], "message": "m", "variables": {}},
    )
    monkeypatch.setattr(cli_shared, "_edit_in_editor", lambda _content: '["a", "list"]')
    result = runner.invoke(main, ["template", "edit", "t5"])
    assert result.exit_code == 1
    assert "JSON object" in result.output
    assert "Traceback" not in result.output
