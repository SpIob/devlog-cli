# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Fixed

- **`stats` streak/days-since for non-UTC users:** the current-streak
  and days-since anchors now use the same LOCAL today as the rest of
  the panel. Previously they anchored on the UTC date while being fed
  local dates, so east of UTC the current streak read 0 and
  `days_since_last` read -1 every morning before the UTC offset
  elapsed, and west of UTC `days_since_last` read +1 in the evening.
- **`import` lost concurrent writes:** both import paths now hold the
  cross-process write lock across their whole load→dedupe→save window.
  Previously the lock was only taken inside the save, so any `add`
  completing while the import file was being parsed was silently
  overwritten by the stale full replace — both commands exited 0 and
  the entry was gone.
- **`import` robustness:** malformed external payloads no longer crash
  or poison the store. `tags: null` / non-string tag items (jrnl,
  Day One, generic JSON) are coerced to the stored-tag contract
  instead of raising `TypeError`/`AttributeError` tracebacks; a JSON
  import row with a non-string message or an unparseable `created_at`
  is counted as an unreadable row instead of stored (it crashed
  `devlog tags`/`stats` later); imported ids are normalised to the
  lowercase contract — Day One's uppercase UUIDs produced entries that
  `show`/`edit`/`delete` could never find; imported tags are folded to
  `[a-z0-9-]` (`work_project` → `work-project`) so every tag command
  can manage them.
- **Markdown round-trip:** export → import now preserves messages that
  contain `---` or `**Tags:**` lines (previously silently truncated,
  retagged from injected fake tag lines, and degraded to minute
  precision) and keeps full-precision timestamps by anchoring blocks
  on the hidden `created_at` comment.
- **`restore`:** a JSON object without an `entries` key is rejected as
  structurally invalid (exit 2) instead of "restoring" an empty
  journal with exit 0 — which silently wiped the current store.
- **`--preset` honours `DEVLOG_TZ`:** preset bounds are computed in the
  local zone like `--since`/`--until` and the `today`/`on` commands.
  Previously every preset used UTC day bounds, so `list --preset
  today` silently disagreed with `list --since today` for non-UTC
  users.
- **`devlog on <impossible-date>`:** well-formed but impossible dates
  (`2026-02-30`) exit 2 with the standard "Invalid date" message
  instead of a raw `ValueError` traceback.
- **Tag queries:** multiple `-t` flags now AND across flags as the
  README documents — `-t linux,mac -t x86,arm` means
  `(linux OR mac) AND (x86 OR arm)`. Previously all comma-parts were
  flattened into one global OR, so an entry matching a single side of
  a single group matched the whole query.
- **Saved views:** the stored description is displayed again by
  `view list` / `view show` (and their `--quiet` JSON) instead of
  always showing a placeholder; a view saved with only a description
  is listed and runnable instead of vanishing; `view run` honours the
  saved `--sort updated_at`; `view run -n 0` / `-n -5` fail like every
  other command instead of showing everything; `view save -n 0` is
  rejected at save time; saving a view with no filters and no
  description is rejected instead of printing a success lie.
- **Corrupt store rows:** item-level garbage inside an otherwise valid
  store (a non-dict row, a row with non-string `id`/`message`/
  `created_at`) now surfaces through the standard corruption panel and
  exit 2 — including corrupt `undo` snapshots — instead of a raw
  `TypeError` traceback from every read command. A hand-edited string
  `tags` value loads as one tag instead of its individual characters
  (which poisoned the tag index with 1-char ghosts).
- **SQLite backend:** a pre-write snapshot failure (e.g. a stray file
  named `backups`) is best-effort exactly like on JSON — it used to
  abort the journal write itself with a raw `OSError` traceback, so
  the same store state was writable on one backend and unwritable on
  the other.
- **Windows:** two concurrent readers no longer fail with a spurious
  "Cannot read … Check file permissions" (the byte-range "shared" lock
  was actually exclusive, and guarded nothing real — reads now take no
  store lock on any platform), and a writer racing a reader no longer
  loses its write: `os.replace` over a file another process holds open
  fails on Windows, so the save retries for a bounded window before
  reporting the clean write error.
- **`git sync` idempotency:** a no-op sync now exits 0 with "No changes
  to commit". Previously the untracked `<store>.lock` sidecar defeated
  the nothing-to-commit detection: nothing was staged, git printed
  "nothing added to commit" on stdout (the stderr-only check missed
  it), and sync reported a bogus failure with exit 1.
- **Very narrow terminals:** below ~59 columns the message column now
  shrinks (and below ~33 the date shortens to `YYYY-MM-DD`) instead of
  letting Rich crush the ID column to nothing — rows used to become
  unidentifiable exactly when space ran out.
- **Broken theme files:** a theme saved as UTF-16 (Notepad / PowerShell
  redirect on Windows) — or any file with undecodable bytes — now
  falls back to the default theme with a single warning on every
  command. Previously a raw `UnicodeDecodeError` traceback escaped and
  bricked the entire CLI (including `devlog list` and `--version`)
  until the file was deleted by hand.
- **Theme meta escaping:** C0 control characters and DEL in
  `theme create --name/--description` are `\uXXXX`-escaped, so the
  wizard can no longer install a `theme.toml` that every later
  invocation fails to parse (silently discarding the user's whole
  custom palette); `theme export` output round-trips through `theme
  set` for arbitrary meta.
- **Bundled themes on zip installs:** `theme builtins` / `theme use` /
  `theme create --from` work on zipapp/frozen installs — the builtin
  path is materialized to a persistent cache copy instead of a temp
  directory that `importlib.resources` deletes on context exit.
- **`config get`:** a non-integer env value for an int-typed key
  (`DEVLOG_WATCH_INTERVAL=abc`) degrades to the configured/default
  value instead of a raw `ValueError` traceback.
- **MCP server:** a `tools/call` with non-object `params` now returns a
  JSON-RPC error for that request and the loop keeps answering.
  Previously it killed the whole server process mid-session (client
  saw EOF, later requests unanswered). MCP `add_entry`/`edit_entry`
  now enforce the same 10-tags-per-entry cap and dedupe as the CLI
  (rejecting with an `isError` result) instead of storing 12 tags.
- **AI commands (Ollama):** a 200 response with a non-object JSON body
  (`null`, `5`, `true`) raises the standard `OllamaError` panel instead
  of a raw `TypeError`, and a connection dropped mid-response maps to
  `OllamaUnavailable` instead of an unhandled
  `http.client.IncompleteRead` traceback.
- **`ask` with a corrupted embeddings cache:** an `embeddings.json`
  containing null / non-numeric / mixed-length vectors is discarded
  and rebuilt instead of crashing `ask` with `TypeError`/`ValueError`;
  a cache of uniform but wrong width for the model reports the
  standard Ollama error with a remedy hint instead of a traceback.
- **Templates:** a JSON string `tags` value in a template file becomes
  one tag instead of its characters; `--var` values containing braces
  (JSON snippets, code) are preserved verbatim instead of being blanked
  by the unfilled-placeholder cleanup; a template whose JSON `name`
  differs from its filename is deletable/editable by the name `template
  list` shows; `template edit` keeps the template's identity (renaming
  the JSON `name` field no longer silently forks a second template
  while claiming to have updated the first).
- **REPL:** the documented `l`/`s`/`w`/`y` aliases now dispatch to
  `list`/`search`/`week`/`yesterday` instead of "No such command", and
  the documented unquoted multi-word form `add multi word test`
  works — the words are joined into one message, with `-t` flags still
  passing through.
- **Tests:** ~90 additional regression tests across
  `tests/test_storage_regressions.py`, `tests/test_views.py`,
  `tests/test_templates.py`, `tests/test_import.py`,
  `tests/test_importers.py`, `tests/test_stats_v2.py`,
  `tests/test_themes.py`, `tests/test_tags.py`, `tests/test_git_cli.py`,
  `tests/test_ui_columns.py`, `tests/test_date_range.py`,
  `tests/test_backup_restore.py`, `tests/test_ollama.py`,
  `tests/test_aiindex.py` and `tests/test_mcp_server.py` pin every fix
  above on both storage backends.
- **Date presets:** `--preset this-week` / `this-month` now span the
  whole current calendar week (Monday-based) / month instead of
  silently returning only today's entries, and `--preset this-year` /
  `year-to-date` work — previously they exited 2 with the internal
  sentinel errors `Invalid date "0y"` / `Invalid date "year-start"`.
  Affected `list`, `search`, `tail` and `export`; bounds for the
  already-working presets (`today`, `yesterday`, `last-7d`,
  `last-30d`) are unchanged.
- **`config edit`:** the editor's changes are now actually saved.
  Previously the command opened the editor on a temp copy, discarded
  the result, and printed success — every edit was silently lost.
  The edited content must parse as a JSON object (an empty buffer
  resets to defaults) before it replaces `config.json`.
- **`$VISUAL` / `$EDITOR` with arguments:** values like `code -w` or
  `emacsclient -nw` now work. The whole env string used to be passed
  as a single executable name, so any editor configured with flags
  failed with "Editor exited abnormally" — for `devlog edit`,
  `template edit` and `config edit` alike. Single-token editors
  behave exactly as before.
- **MCP `get_entry` / `edit_entry` / `delete_entry`:** ambiguous ID
  prefixes are now refused with a "matches multiple entries" tool
  error, matching the CLI. Previously a short prefix silently matched
  the first entry — `delete_entry` with an ambiguous prefix could
  delete the wrong entry.
- **Templates:** template names are validated before any filesystem
  access. Path separators, leading dots and empty names are rejected
  with a clean error instead of `template save '../config'`
  overwriting `<data-dir>/config.json` or `template save 'a/b'`
  crashing with a raw `FileNotFoundError` traceback; `template delete`
  and `template edit` are covered by the same rule.
- **AI commands:** `digest` and `ask` now render the standard
  corruption panel and exit 2 on a corrupt store instead of a raw
  `CorruptedStorageError` traceback.
- **AtomicStore (config.json / views.json):** read-modify-write is now
  serialized across processes via the journal's `storage_write_lock`
  on a stable `<name>.lock` sidecar. Previously the lock flocked an
  inode that `os.replace` immediately swapped out and never covered
  the load→save window, so parallel `config set` calls could silently
  lose keys. Contended writes wait (default 10s) then fail with the
  standard "journal store is busy" error.
- **`add --template`:** new repeatable `--var name=value` option
  supplies template variables non-interactively — templates are now
  usable from scripts and agents, and even work without a TTY. The
  interactive prompt is only used when no values are given; unset
  variables expand empty as before.
- **Redirected output:** piped stdout/stderr now use UTF-8 regardless of
  the platform locale. Previously the first Rich glyph (`✔`/`✘`/`ℹ`)
  crashed commands with `UnicodeEncodeError` when stdout was a pipe on
  Western-locale Windows (cp1252), and stalled the renderer under a
  POSIX `C` locale; `--quiet` JSON piped on Windows was also mojibake.
  Real console output is unchanged (Rich already speaks the Win32
  console API there).
- **JSON backend:** concurrent writes no longer lose entries. Mutating
  operations (`add`/`edit`/`delete`/`import`/`restore`/`repair`) now hold
  a cross-process write lock (`<store>.lock` sidecar, re-entrant per
  process) across their whole read-modify-write, so a parallel writer
  can no longer slip a read between another writer's read and replace.
  Under contention a command now waits (default 10s, tunable via
  `DEVLOG_WRITE_LOCK_TIMEOUT`) and then fails with an honest
  "journal store is busy" error instead of a misleading
  "Check file permissions" message. The lock is available to both
  backends at the storage facade.
- **`git sync`:** commits are now scoped to the journal directory's
  paths only. Previously the command resolved the enclosing repository
  (walking up from the data dir) and ran `git add -A` at the repo ROOT —
  with a stray `~/.git` present that staged the entire home directory.
  The `*.lock` sidecar is never committed, and "nothing to commit"
  after staging exits successfully.
- **Tags:** `devlog add`/`edit` now split comma-separated `-t a,b` into
  distinct tags (matching the OR semantics `a,b` already has in
  queries) and reject `!` as filter-only query syntax. Previously the
  raw string was stored as a single tag containing `,`/`!` — violating
  the documented `[a-z0-9-]` charset and unreachable by every tag
  command. The per-entry 10-tag cap is now counted after splitting.
  Legacy comma/`!` tags in existing stores are flagged by `doctor` and
  can be stripped with `devlog repair`.
- **`--at` / `--since` / `--until`:** well-formed but impossible
  calendar dates (`2026-02-30`, `2026-13-01`) now exit 2 with the
  standard "Invalid --at/date" message instead of a raw `ValueError`
  traceback.
- **`repair`:** the "Removed N entries" summary no longer counts the
  characters of a non-list `entries` value (`{"entries": "not a list"}`
  reported "Removed 10").
- **`doctor` / `repair`:** a store containing undecodable (non-UTF-8)
  bytes now surfaces through the same clean corruption-error contract
  as invalid JSON instead of a raw `UnicodeDecodeError` traceback.
- **`stats`:** a future-dated newest entry now renders
  "in N days (future-dated)" instead of "-N days ago"; `Avg/day` widens
  to four decimals when the journal is too sparse for two decimals to
  show a meaningful value.
- **Tests:** 14 regression tests pinning the fixes above
  (`tests/test_qa_fixes.py`).
- **SQLite backend:** a corrupt or hand-mangled `entries.db` (garbage
  bytes, wrong file type) now surfaces through the same error contract
  as a corrupt `entries.json`: `devlog list`/`doctor`/`repair` print an
  actionable message and exit 2 instead of a raw
  `sqlite3.DatabaseError` traceback. Corruption ("file is not a
  database", "malformed") maps to `CorruptedStorageError`; transient
  failures (e.g. a locked database) keep a generic handled message.
- **SQLite backend:** `devlog doctor` now validates rows exactly like
  the JSON backend — a hand-edited `tags`/`created_at` column is
  reported as a validation issue (exit 1, inline list, quiet-JSON
  `issues` array) instead of "all clear".

### Changed

- **Internal:** split the storage monolith (`devlog/storage.py`) into a
  `devlog/storage/` package. `devlog.storage` is now a facade that
  dispatches to the active backend: `_base` (shared exceptions, paths,
  locking, validation, stats helpers), `_json` (default backend, incl.
  right-truncation recovery of a corrupt store) and `_sqlite` (opt-in
  via `DEVLOG_BACKEND=sqlite`). Shared time helpers moved to the new
  `devlog/_time.py`; `devlog/_dates.py`, `devlog/_tagops.py` and the AI
  CLI no longer import the storage layer. Every public name is
  re-exported unchanged, and the old `devlog/sqlite_storage.py` module
  is gone — no user-facing behavior change.
- **Internal:** `repair`, `restore` and `doctor` no longer branch on the
  storage backend. The facade now exposes `get_store_path()` — the
  active store (`entries.json` or `entries.db`) — and `corrupt_issue()`,
  which lets each backend name its own `doctor` failure kind and
  message (`corrupt_json` / `corrupt_db`). One consequence: `devlog
  repair` on the SQLite backend now asks for confirmation before
  rewriting, exactly like the JSON backend (it previously overwrote
  without prompting).
- **CI:** the test matrix now runs a sqlite-backend leg
  (`DEVLOG_BACKEND=sqlite`) on the supported Python bookends; the
  sqlite parity test file previously never executed in CI.

### Added

- **Tests:** 19 sqlite-backend parity tests (`tests/test_sqlite_backend.py`)
  mirroring the JSON suite's corruption, repair, pre-write-snapshot and
  stats-robustness coverage.

## [2.0.0] - 2026-11-02

Tier 3 — differentiators: local-AI digest/ask and the MCP server. Ships
the never-tagged Tier 1 remainder (`devlog undo`, Stats v2) alongside,
matching the v1.7.0 precedent of folding ready work into the next tag.

### Added

- **`devlog digest --week`** — weekly journal summary, fully offline by
  default: an extractive digest grouped by local day with per-entry
  times, tags, and a tag-totals footer. `--llm` (or `DEVLOG_AI=1`)
  hands the extractive text to a local Ollama model for a written
  summary; `--model` selects the model, `--json` emits a single
  `{week_start, week_end, entry_count, digest}` object, `--quiet`
  prints the raw text. Ollama errors (server down, model missing)
  render as actionable messages and exit 1 — never a traceback.
- **`devlog ask "<query>"`** — semantic search over the journal using
  local embeddings. First run embeds the whole journal once and caches
  `{entry_id: vector}` in `<data-dir>/embeddings.json`; later runs only
  embed new entries and the query (stale ids are pruned, a model change
  triggers a rebuild). `--json` returns ranked
  `{id, message, created_at, score}` results; `--top N` bounds the list.
  Works on both storage backends — the index lives in its own file, so
  no schema migration was needed.
- **`devlog mcp`** — Model Context Protocol server over stdio
  (newline-delimited JSON-RPC 2.0, stdlib-only). Exposes
  `list_entries`, `search_entries`, `add_entry`, and `get_stats` to AI
  agents (Hermes, OpenCode, Continue.dev, Claude Desktop). Tool errors
  use the MCP `isError` convention instead of crashing the loop.
  Sanity check: `devlog mcp --check`.
- **Ollama HTTP client** — minimal `urllib`-based client in
  `devlog/_ollama.py`; the base install gains no dependencies. Host
  override via `DEVLOG_OLLAMA_HOST` (default
  `http://127.0.0.1:11434`), embedding model via `DEVLOG_EMBED_MODEL`
  (default `nomic-embed-text`), LLM summary model defaults to
  `llama3.2`.
- **`devlog undo`** — single-step rollback. Every mutating command now
  snapshots the previous store (`backups/entries-TIMESTAMP.pre.json`,
  microsecond-precision names) before writing, on both the JSON and
  SQLite backends. Repeated `undo` calls step back one write at a time
  (snapshots are consumed, so no toggle); `--dry-run` to inspect,
  `--keep N` prunes old snapshots, manual `devlog backup` files are
  never consumed.
- **Stats v2** — `devlog stats` now shows current/longest writing
  streaks, days-since-last-entry, and top tag co-occurrence pairs in
  the panel. `--quiet` JSON gains `streaks`, `top_tag_pairs`, and
  `days_since_last` fields.

## [1.7.0] - 2026-11-02

Tier 2 — data & integrations (SQLite backend, git mode, competitor importers).

### Added

- **SQLite storage backend** — opt-in via `DEVLOG_BACKEND=sqlite`. Stores entries
  in `<data-dir>/entries.db` (WAL journal mode, 5s busy timeout, index on
  `created_at`, schema-version table for future migrations). `add` is a single
  INSERT instead of a full-file rewrite, so write cost no longer grows with
  journal size. All commands work unchanged; switch back by unsetting the var.
- **Cross-process file locking for the JSON backend** — shared locks on reads,
  exclusive locks + `fsync` before the atomic `os.replace` on writes
  (`flock` on POSIX, `msvcrt.locking` on Windows). Concurrent devlog processes
  can no longer clobber each other.
- **Git integration** — new `devlog git` command group:
  `devlog git status` (repo/branch/remote/dirty state, `--json` for scripts),
  `devlog git sync` (`git add -A` + commit of the repo containing the data
  dir), and `devlog git log [--oneline] [-n N]`. Keeps the journal inside an
  existing repo in sync + gives free history; see the README recipe.
- **`devlog add --from-commit <ref>`** — create an entry from a git commit:
  message from the subject line, tags from a conventional-commit scope
  (`feat(auth):` → `auth`) or `[tag]` prefix plus a `commit-<short-hash>` tag,
  `created_at` from the author date (normalised to UTC). Any MESSAGE argument
  becomes a note prefix; `-t` tags merge in front.
- **Competitor importers** — `devlog import --format jrnl|dayone` for jrnl and
  Day One JSON exports (auto-detected from file content when `--format auto`).
  Reuses the existing dedupe path: ids and `(created_at, message)`
  fingerprints are respected, so re-imports are no-ops. jrnl's `starred` flag
  becomes a `starred` tag; Day One uuids and tags are preserved (tags
  lowercased, spaces → hyphens).
- **`devlog on <date>`** — entries for a specific day: `today`, `yesterday`,
  `Nd` days ago, or `YYYY-MM-DD` (local-zone bucketing when `DEVLOG_TZ` is
  set). The missing sibling of `today`/`yesterday`/`week`.
- **Smarter search** — multiple space-separated terms now AND together,
  `"quoted phrases"` match as a single term, and `--regex` interprets the
  query as a case-insensitive regular expression (invalid patterns exit 2).
  Plain single-term substring search is unchanged and still the default.
- **`--at Nd` / `--at Nw`** — `add --at` and `edit --at` now accept relative
  day/week forms, matching what `--since`/`--until` already supported.

### Changed

- `doctor` and `repair` are backend-aware: on SQLite they report/repair the
  `entries.db` store (corrupt-JSON right-truncation recovery remains a
  JSON-backend concept); `restore`'s overwrite prompt now triggers when the
  active backend's store exists, not just `entries.json`.

## [1.6.1] - 2026-10-30

### Changed

- **PyPI distribution renamed `devlog-cli` → `devlog-tool`.** PyPI blocked the
  original name at pending-publisher registration ("too similar to an existing
  project" — `devlog`, `devlogs`, and `dev-log-cli` all exist, the last one is
  also a developer journaling CLI). Nothing had been published yet, so this is
  a free rename: the installed **command stays `devlog`** and the Python
  package stays `devlog` — only the pip name changes. Install with
  `pipx install devlog-tool`. The GitHub repo remains `SpIob/devlog-cli`.

## [1.6.0] - 2026-10-30

Tier 0 — hygiene and release infrastructure (additive, low risk).

### Added

- MIT `LICENSE` file (text previously lived only in the README).
- This changelog.
- GitHub Actions CI: pytest matrix (3.10–3.14 × ubuntu/macos/windows),
  benchmark job, and a ruff gate; badge in the README.
- Release workflow publishing to PyPI via trusted publishing (OIDC — no
  API token stored) and attaching the sdist/wheel to a GitHub Release.
- Ruff configuration in `pyproject.toml` (E/F/I/UP/FA/RUF); the whole
  codebase and test suite are lint-clean.
- `Entry.from_dict()` — tolerant deserialization used by
  `storage.load_entries()` (see Fixed).

### Changed

- Raised the minimum Python version from 3.9 to 3.10 (3.9 is end-of-life;
  the package previously failed to import on 3.9 anyway due to PEP 604
  annotations in `cli.py` / `storage.py`).
- Split the `theme` command group (~470 lines) out of `cli.py` into
  `devlog/_theme_cli.py`; no behavior change.
- Packaging: bundled theme TOMLs are now declared as package data.
  They were silently missing from built wheels, so `devlog theme list`,
  `theme use`, and every other theme command crashed on any
  pip-installed copy while working in source checkouts.

### Fixed

- Tolerant deserialization: `storage.load_entries()` now builds entries via
  `Entry.from_dict()`, which ignores unknown JSON keys instead of crashing
  every command (`Entry(**item)` raised on any field added by a future
  devlog version). Missing required fields (`id`, `message`,
  `created_at`) still raise, now with a message naming the field.
- Latent undefined-name in `storage.local_date_for` annotation (`date` →
  `_date`).
- All pyflakes findings: unused imports across `_io`, `_dates`,
  `_interactive`, `_tagops`, `ui`, `conftest`, and test modules;
  placeholder f-strings in `ui.py` / `cli.py`.
- README: removed a leftover editing note from the `repair` section.

## [1.5.0] - 2026-10-30

Baseline for this changelog; see the repository history for everything up to
this point. Highlights of the 1.x line:

- Full CRUD (`add/list/search/show/edit/delete`) with relative dates
  (`7d`, `2h`), `DEVLOG_TZ` local-timezone bucketing, and idempotent
  markdown/JSON import-export round-trips.
- Analytics: `stats` with sparkline, `calendar` heatmap, `tags` overview,
  `tag`/`merge-tag`/`rename-tag` operations.
- Store health: `repair` (with corrupt-file right-truncation recovery),
  `backup`, `restore`, `doctor`.
- 8 bundled themes plus an interactive `theme create` wizard (11 theme
  subcommands), shell completions for bash/zsh/fish, and a REPL.
- Performance: 10k-entry stress-tested (`list` 91ms, `search` 103ms,
  `stats` 104ms, `export` 114ms) with atomic writes everywhere.

[Unreleased]: https://github.com/SpIob/devlog-cli/compare/v2.0.0...HEAD
[2.0.0]: https://github.com/SpIob/devlog-cli/compare/v1.7.0...v2.0.0
[1.7.0]: https://github.com/SpIob/devlog-cli/compare/v1.6.1...v1.7.0
[1.6.1]: https://github.com/SpIob/devlog-cli/compare/v1.6.0...v1.6.1
[1.6.0]: https://github.com/SpIob/devlog-cli/compare/v1.5.0...v1.6.0
[1.5.0]: https://github.com/SpIob/devlog-cli/releases/tag/v1.5.0
