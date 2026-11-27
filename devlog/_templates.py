"""Entry templates for `devlog add --template`.

Templates are stored as JSON files in <data-dir>/templates/ with a
structure that supports variable substitution. A template looks like:

{
  "name": "bug-report",
  "description": "Standard bug report template",
  "tags": ["bug", "backend"],
  "message": "## Bug Report\\n\\n**What happened:** {what}\\n\\n**Expected:** {expected}\\n\\n**Steps to reproduce:** {steps}",
  "variables": {
    "what": "What actually happened?",
    "expected": "What did you expect?",
    "steps": "Steps to reproduce"
  }
}

When `devlog add --template bug-report` is run, the user is prompted
for each variable (with the description as hint), then the template
is expanded and used as the entry message.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    pass

TEMPLATES_DIR_NAME = "templates"


def _templates_dir() -> Path:
    from devlog.storage._base import get_data_dir

    return get_data_dir() / TEMPLATES_DIR_NAME


def _validate_template_name(name: str) -> None:
    """Reject names that would escape ``<data-dir>/templates/``.

    The name becomes a filename (``f"{name}.json"``), so it must never
    carry path separators, lead with a dot (hidden files, ``..``), or be
    empty. Raises :class:`ValueError`; CLI callers render it as a clean
    error instead of a traceback.
    """
    if not name or not name.strip():
        raise ValueError("Template name cannot be empty.")
    if name != name.strip():
        raise ValueError(f"Template name cannot have leading/trailing whitespace: {name!r}")
    if "/" in name or "\\" in name:
        raise ValueError(
            f"Template name cannot contain path separators: {name!r}. "
            "Names are used as file names inside the templates directory."
        )
    if name.startswith("."):
        raise ValueError(f"Template name cannot start with a dot: {name!r}.")


def _list_template_files() -> list[Path]:
    d = _templates_dir()
    if not d.exists():
        return []
    return sorted(d.glob("*.json"))


def coerce_tags(raw: Any) -> list[str]:
    """Coerce a template file's ``tags`` value into a list of tag strings.

    A bare JSON string is ONE tag (iterating it used to yield bogus
    per-character tags like ``['b', 'u', 'g']``); a list is kept as-is
    (per-tag validation happens when the template is used); anything
    else (None/number/dict) means no tags.
    """
    if isinstance(raw, str):
        return [raw]
    if isinstance(raw, list):
        return [str(t) for t in raw]
    return []


@dataclass
class Template:
    name: str
    description: str
    tags: list[str]
    message: str
    variables: dict[str, str]
    # File this template was loaded from (None when built in code). A
    # file's JSON `name` may differ from its filename, so delete/edit
    # must operate on THIS file rather than re-resolving by name.
    path: Path | None = None

    @classmethod
    def from_file(cls, path: Path) -> Template | None:
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            # Back-compat: old templates might not have variables
            variables = data.get("variables", {})
            if isinstance(variables, dict):
                # Ensure all values are strings
                variables = {k: str(v) for k, v in variables.items()}
            else:
                variables = {}
            return cls(
                name=data.get("name", path.stem),
                description=data.get("description", ""),
                tags=coerce_tags(data.get("tags", [])),
                message=str(data.get("message", "")),
                variables=variables,
                path=path,
            )
        except (json.JSONDecodeError, OSError, KeyError):
            return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "tags": self.tags,
            "message": self.message,
            "variables": self.variables,
        }

    def save(self) -> None:
        _validate_template_name(self.name)
        _templates_dir().mkdir(parents=True, exist_ok=True)
        path = self.path if self.path is not None else _templates_dir() / f"{self.name}.json"
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(self.to_dict(), fh, indent=2, ensure_ascii=False)

    def delete(self) -> bool:
        if self.path is not None:
            # Delete the file this template was actually loaded from —
            # its JSON `name` may differ from the filename on disk.
            try:
                self.path.unlink()
                return True
            except OSError:
                return False
        _validate_template_name(self.name)
        path = _templates_dir() / f"{self.name}.json"
        try:
            path.unlink()
            return True
        except OSError:
            return False


def list_templates() -> list[Template]:
    return [t for f in _list_template_files() if (t := Template.from_file(f)) is not None]


def get_template(name: str) -> Template | None:
    """Resolve a template by the same name `template list` shows.

    Matches the JSON ``name`` field first — with the same last-file-wins
    order as :func:`get_all_templates` — falling back to the file stem
    for files whose JSON name differs from their filename. Whatever
    ``template list`` displays is therefore editable/deletable by that
    same name.
    """
    try:
        _validate_template_name(name)
    except ValueError:
        return None
    by_name: Template | None = None
    by_stem: Template | None = None
    for f in _list_template_files():
        t = Template.from_file(f)
        if t is None:
            continue
        if t.name == name:
            by_name = t  # keep scanning: the last matching file wins
        elif f.stem == name and by_stem is None:
            by_stem = t
    return by_name if by_name is not None else by_stem


def expand_template(template: Template, values: dict[str, str]) -> tuple[str, list[str]]:
    """Expand a template with the given variable values.

    Returns (expanded_message, tags).

    Substitution runs in a single pass over the placeholder pattern, so
    braces inside provided values are kept verbatim and a value holding
    ``{…}`` is never re-expanded. A placeholder that receives no value
    expands to the empty string (optional vars), as before.
    """
    import re

    def _sub(match: re.Match[str]) -> str:
        key = match.group(1)
        if key in values:
            return values[key]
        return ""  # variable with no value provided (optional vars)

    message = re.sub(r"\{([^}]+)\}", _sub, template.message)
    return message, template.tags


# Built-in templates that ship with devlog (can be overridden by user files)
BUILTIN_TEMPLATES: dict[str, Template] = {
    "bug": Template(
        name="bug",
        description="Standard bug report",
        tags=["bug"],
        message=(
            "## Bug Report\n\n"
            "**What happened:** {what}\n\n"
            "**Expected:** {expected}\n\n"
            "**Steps to reproduce:** {steps}\n\n"
            "**Environment:** {env}"
        ),
        variables={
            "what": "What actually happened?",
            "expected": "What did you expect?",
            "steps": "Steps to reproduce",
            "env": "OS, Python version, etc.",
        },
    ),
    "feature": Template(
        name="feature",
        description="Feature work log",
        tags=["feature"],
        message=(
            "## Feature: {title}\n\n"
            "**Goal:** {goal}\n\n"
            "**Approach:** {approach}\n\n"
            "**Status:** {status}"
        ),
        variables={
            "title": "Feature name",
            "goal": "What problem does this solve?",
            "approach": "Implementation approach",
            "status": "Status (started/in-progress/done)",
        },
    ),
    "meeting": Template(
        name="meeting",
        description="Meeting notes template",
        tags=["meeting", "notes"],
        message=(
            "## Meeting: {title}\n\n"
            "**Attendees:** {attendees}\n\n"
            "**Key decisions:** {decisions}\n\n"
            "**Action items:** {actions}\n\n"
            "**Notes:** {notes}"
        ),
        variables={
            "title": "Meeting title",
            "attendees": "Who was there?",
            "decisions": "Decisions made",
            "actions": "Action items (owner: task)",
            "notes": "Free-form notes",
        },
    ),
    "deploy": Template(
        name="deploy",
        description="Deployment log",
        tags=["deploy", "devops"],
        message=(
            "## Deployment: {service}\n\n"
            "**Version:** {version}\n\n"
            "**Environment:** {env}\n\n"
            "**Changes:** {changes}\n\n"
            "**Status:** {status}"
        ),
        variables={
            "service": "Service name",
            "version": "Version/tag deployed",
            "env": "Environment (prod/staging)",
            "changes": "What changed?",
            "status": "Status (success/failed/rolled back)",
        },
    ),
}


def get_all_templates() -> dict[str, Template]:
    """Return merged dict of built-in + user templates (user wins)."""
    result = dict(BUILTIN_TEMPLATES)
    for t in list_templates():
        result[t.name] = t
    return result
