# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.17.0] - 2027-01-02

### Added
- Corpus-driven search ranking (`rank_entries` in `scripts/codemate/store.py`) for `find` and `context`: language-agnostic zero-DF filtering (no hardcoded stopwords), IDF weighting, and adjacent bigram bonuses so short natural-language prompts match entries cleanly.
- `logic.py context [PROMPT...] [--session ID]` command (`scripts/codemate/context.py`) returning a compact summary (repo, branch, dirty files, handoff, matching `terms.md` groups, top rules, `closed.md` warnings, `style.md` `test:` command) and working in zero-store mode without `.code-logic/`.
- `logic.py doctor` command (`scripts/codemate/doctor.py`) checking Python version, `git`, entrypoint executable permission, optional `codebase-memory-mcp`, nested stores, and `.code-logic/logic.py` version drift against the plugin `VERSION`.
- Secret guard allowlist: inline `# code-mate:ignore-secret` marker and `.code-logic/secrets-ignore` (literal substrings and `re:` regex lines) honored across `cmd_secrets`, `hook_read`, `hook_before`, and `review.leads` / `print_diff`.
- Automatic test suggestions (`suggest_tests` / `style_test_cmd`) in `cmd_review` for Python, JS/TS, PHP, and Go source files.

### Changed
- Enhanced `changed_names()` in `scripts/codemate/review.py` and `DEFINES`/`METHOD_DEF` in `scripts/codemate/scope.py` to detect Go receiver methods, arrow functions, and TS/Java/C#/Kotlin class methods while ignoring control-flow blocks (up to 12 names).
- Updated `skills/change/SKILL.md` and `skills/ask/SKILL.md` with short 1–2 sentence prompt guidance using `logic context` and IDF-ranked `logic find`.

## [0.16.0] - 2027-01-02

### Added
- OpenAI Codex CLI plugin support (`.codex-plugin/plugin.json`, `.codex-plugin/hooks.json`, and `.agents/plugins/marketplace.json`) for local and GitHub repository marketplace installs.
- Codex protocol handling in `scripts/codemate/hooks/` (`is_codex`, `exec_command`/`shell` command parsing, `apply_patch` parsing and hunk simulation for `hook before` and `hook touch`, `permissionDecision: "deny"` for guards and search nudge without `ToolSearch`, and strict `{"decision": "block", "reason": ...}` responses for `Stop` hooks).
- Codex unit tests in `tests/test_codemate_units.py`.

### Changed
- Updated `scripts/codemate/constants.py`, `skills/*/SKILL.md` (`${PLUGIN_ROOT:-${CLAUDE_PLUGIN_ROOT}}` and Codex read-only subagent note), `README.md`, and `.github/workflows/test.yml` to cover Codex alongside Claude Code and Antigravity.

## [0.15.1] - 2027-01-02

### Changed
- Refactored the monolithic 2,069-line `scripts/logic.py` into a typed, stdlib-only Python 3.8+ package (`scripts/codemate/`) while keeping `scripts/logic.py` as a 24-line executable entrypoint with lazy imports so hook hot paths (`search`, `read`, `touch`) avoid loading `Store` or compiling unused regexes.
- Updated `cmd_init` to bundle `codemate/` into a single self-contained executable `.code-logic/logic.py` using stdlib `zipapp`, and derived store fallback discovery from `sys.argv[0]` so copied stores continue working standalone.
- Improved performance across review and store tracking: single-pass `diff_opcodes()` reused by line counting, `changed_names()`, and `leads()`; batched `Store.follow()` per repo and per entry file; cached per-file line hashes (`Store.line_hashes()`) and `DefaultBranch.committed()`; reused `DefaultBranch` inside `review_base()`; explicit `DefaultBranch` attribute initialization; `collections.Counter` duplicate-ID check; and short-circuit bounds in `has_text()`.
- Added optional `CODE_MATE_DEBUG=1` traceback logging to `stderr` in `cmd_hook` while keeping default fail-safe silent behavior.
- Added `test_init_zipapp_runs_standalone` in `tests/test_logic.py` and direct unit tests in `tests/test_codemate_units.py`.

### Fixed
- Unified `review.leads()` secret detection on `secret_match()` so dummy/placeholder values and environment variable lookups no longer trigger false positives, while `ENV_ASSIGNED` secrets are caught consistently.
- Removed the `os.chdir()` side effect in `hook_before` by passing `cwd` explicitly to `Store.rel()` and `scope_places()`.

## [0.15.0] - 2026-12-31

### Added
- Redacted Local Secret Guard in `scripts/logic.py` (`secret_match`, `redact_line`, `hook_read`, `cmd_secrets`, and `test_secret_guard_redaction_and_dummy_filter`):
  - Filters out common dummy/placeholder values (`dummy`, `example`, `your_...`, `12345678`, etc.) and environment variable lookups (`getenv`, `os.environ`, `process.env`, `$_ENV`, `${VAR}`) to minimize false positives.
  - Redacts real hardcoded secrets as `<REDACTED:len=N>` across `review`, `show`, `secrets`, and `PreToolUse` hooks so raw secret values never reach the model.
  - Wired `hook read` into `hooks.json` (`read_file|view_file`) and `hooks/hooks.json` (`Read`) to prompt for user permission before reading `.env`/key files or files containing hardcoded secrets.
  - Updated `hook_before` to catch newly written hardcoded secrets even in new files or repositories without `.code-logic/`.
  - Added `logic.py secrets [PATH...] [--all]` CLI command (skips `.env`/key files with an explicit notice unless `--include-env` is passed).

## [0.14.1] - 2026-12-31

### Changed
- `references/debug.md`: added language-agnostic guidance to inspect persisted runtime state (stale queue/lock/cache files, permissions, serialized data), scan repo-wide for systematic runtime/upgrade error patterns (recording the agreed fix in `.code-logic/style.md`), and verify actual execution beyond syntax/compile checks.
- `skills/change/SKILL.md`: added layered upgrade discipline (Core/Framework -> Dependencies -> App) in small batches with blind review and `logic handoff` between fresh chats, separating compatibility fixes from business-logic edits, and checking reachability before updating dead code.
- `references/security.md`: included stale queue/lock files and serialized runtime state in deploy compatibility warnings.

## [0.14.0] - 2026-12-31

### Added
- Zero-token auto-handoff in `scripts/logic.py`: `hook_stop` automatically saves a compact branch-scoped handoff in `/tmp` (request, approved scope, edited files, alerts) when files are edited or when the conversation transcript reaches 300 KB.
- `logic.py handoff [--note TEXT | --clear]` command (and `test_handoff_auto_save_and_long_chat_notice` unit test) to resume work in a fresh chat with minimal token overhead.
- One-time long-chat notice in `hook_stop` when the conversation transcript reaches 300 KB and a `Stop` summary is emitted.
- `skills/change/SKILL.md`: instruction to check `logic handoff` when continuing from an earlier chat.

## [0.13.2] - 2026-12-31

### Changed
- `skills/review/SKILL.md` and `skills/change/SKILL.md`: default to an independent blind-review subagent (`code-mate:reader` on Claude Code, `research` with model `flash` on Antigravity) after edits instead of self-reviewing in the same conversation context, passing only the original request, approved scope, and `logic review` command without author justifications.
- `skills/review/SKILL.md`: added a compact 5-row status summary table (`Scope`, `Closed & shared code`, `Security & deploy`, `Clean code & tests`, `Manual check`) and reviewer-source label (`Independent subagent` / `Self-reviewed`) at the top of review reports.

## [0.13.1] - 2026-12-31

### Added
- Nested `.code-logic/` store detection in `scripts/logic.py` (`child_stores`, `cmd_init` warnings, subfolder hints in `main()`, and `test_nested_store_detection`) to prevent accidental overlapping stores when switching between single-repo and parent-workspace views.

### Changed
- Added zero-footprint client repo guidance (`.git/info/exclude`, parent folder, `CODE_LOGIC_DIR`) in `references/store.md` and `README.md`.
- Added greenfield and short-term/outsource scoping guidance in `skills/learn/SKILL.md` and delivery-branch (`--here` / `--base`) notes in `references/entry-format.md`.
- Added handoff checks for leftover debug statements, hardcoded local/staging URLs, and out-of-scope change-request notes in `skills/review/SKILL.md`.

## [0.13.0] - 2026-12-31

### Added
- `logic.py health` command (with unit test `test_health_summary`) to summarize entry states (`ok`, `changed`, `missing`, `moved`), `partial` / `verified` / `not verified` counts, `waiting.md` rules, and `.code-logic/` config files.
- Structured bug investigation guide in `references/debug.md` (loaded on-demand from `skills/change/SKILL.md`).
- Deploy and stored-state backward-compatibility warning checklist in `references/security.md` (reports risks on migrations, cache/Redis, queue payloads, sessions, and APIs without making out-of-scope changes).
- Convention to record the project's single-test command (`test: ...`) in `.code-logic/style.md` (`references/craft.md`, `skills/review/SKILL.md`).

## [0.12.0] - 2026-12-31

### Added
- Full Antigravity plugin support (`plugin.json`, root `hooks.json`, `assets/logo.svg`).
- Dual-protocol hook handling in `scripts/logic.py` for both Claude Code and Antigravity (`edit_file`, `write_file`, `replace_file_content`, `multi_replace_file_content`, `write_to_file`, `run_command`, `grep_search`, `mcp_codebase-memory-mcp_*`).
- Antigravity hook unit tests (`test_antigravity_closed_places`, `test_antigravity_stop_and_touch`, `test_antigravity_search_guard`) in `tests/test_logic.py`.
- Antigravity installation and validation instructions in `README.md`.

### Changed
- Converted skill and reference links (`skills/*/SKILL.md`, `references/behaviour.md`) to portable relative paths.
- Added `GEMINI.md` support alongside `CLAUDE.md` and `AGENTS.md` in `skills/learn/SKILL.md` and `references/craft.md`.
- Added Antigravity `research` subagent (tier `flash`) and `security-audit` / `code-reviewer` fallbacks in `skills/review/SKILL.md` and `scripts/logic.py`.

## [0.11.3] - 2026-12-31

### Added
- Claude Code plugin with `.code-logic/` hash-tracked business logic store (`lock.json`, `waiting.md`).
- `codebase-memory-mcp` search-first guard (`hook_search`).
- Independent second reader verification (`[VERIFIED]`) for rules about money, access rights, and accounts.
- Closed-place scope guard (`closed.md`, `keep:`, `scope`) and end-of-turn shared-code summary (`Stop` hook).
- Input behaviour diff analysis (`references/behaviour.md`) and code style/craft checks (`references/craft.md`).
- Token optimization for `find --read`, `review` batching, and subagent delegation.
