# Code Mate

A maintenance teammate plugin for Google Antigravity (App, CLI, IDE, and Mobile via Remote Control). It learns your codebase's business logic tied to exact source lines, enforces edit scope and secret guards, writes clean code that reuses what exists, and runs independent blind code and security reviews.

Works with any language and any codebase. The agent replies in the language you write in.

## Key Features

- **Hash-tracked business logic (`.code-logic/` + `lock.json`)**: Records business rules tied to exact line ranges on your default branch. Automatically adjusts shifted line numbers and flags rules to re-read when underlying code changes.
- **Strict scope & closed-place guard**: `PreToolUse` and `Stop` hooks ask before editing intentionally disabled places listed in `.code-logic/closed.md` and report shared functions, settings, and templates touched at the end of a turn.
- **Redacted local secret guard**: Blocks accidental reads of `.env`/key files or hardcoded secrets without explicit permission, redacts matching values as `<REDACTED:len=N>` before they reach the model, and warns before writing new hardcoded secrets.
- **Independent blind review & second reader (`[VERIFIED]`)**: Uses a fresh read-only subagent to double-check high-risk rules (money, access rights, accounts) and review changes for scope drift, side effects, and security risks.
- **Index-first research**: Queries `codebase-memory-mcp` before falling back to broad text searches, keeping token usage low.

## What's Included

| Component | Name / Path | Purpose |
| --- | --- | --- |
| Skill | `/code-mate:ask <question>` | Answer how the codebase behaves or what a planned change would affect, citing `file:line`. |
| Skill | `/code-mate:review [target]` | Review uncommitted or branch changes for scope, side effects, security, bugs, style, and outdated rules. |
| Skill | `/code-mate:learn [area]` | Survey a codebase or learn one domain into `.code-logic/`. |
| Skill | `change` (auto-triggered) | Pins down scope, checks closed places and reuse opportunities, and designs clean edits before writing code. |
| Subagent | `reader` | Read-only code reader invoked by `code-mate` skills for blind reviews and `[VERIFIED]` checks. |
| Hooks | `hooks.json` | Cross-platform lifecycle hooks (`PreToolUse`, `PostToolUse`, `Stop`) running `scripts/logic.py`. |
| CLI helper | `scripts/logic.py` | Zero-dependency Python script usable directly from the terminal or CI. |

## Prerequisites

- **Python 3.8 or later** and **`git`** (no third-party Python packages required).
- **Recommended:** [`codebase-memory-mcp`](https://github.com/DeusData/codebase-memory-mcp) for fast code-index lookups before text search. Without it, the plugin falls back to `git grep`.
- **Workspace trust:** In the Antigravity App, trust the workspace folder so lifecycle hooks can run.

## Quickstart

1. Run `/code-mate:learn` (or ask the agent *"Learn this codebase and map its main domains"*) once in a project to create `.code-logic/` and map its main domains.
2. Ask questions with `/code-mate:ask <topic>` (or in natural language) to get answers tied to exact lines.
3. Make changes normally—the `change` skill and scope/secret guards run automatically.
4. Run `/code-mate:review` when finished to inspect scope, side effects, security leads, and outdated entries.

### Direct CLI Usage

```bash
python3 scripts/logic.py review --base origin/main   # exit 1 if a closed place was opened outside approved scope
python3 scripts/logic.py check                       # show entries whose source lines changed
python3 scripts/logic.py health                      # summarize store health and waiting rules
python3 scripts/logic.py handoff                     # inspect branch handoff saved for fresh chats
python3 scripts/logic.py secrets                     # scan locally for hardcoded secrets (redacted)
```

## Privacy & Local Execution

- `scripts/logic.py` uses only the Python standard library and `git`.
- Makes no network requests.
- Writes only inside `.code-logic/` and temporary files in the system temp directory (session state and branch handoffs).
- Redacts detected secret values as `<REDACTED:len=N>` before printing.
- To leave a repository untouched without editing `.gitignore`, add `.code-logic/` to `.git/info/exclude` or set `CODE_LOGIC_DIR` outside the repo.

## Surface Notes

- **Antigravity App, CLI, and IDE:** Full support for skills, subagent, and lifecycle hooks.
- **Antigravity Mobile (Remote Control):** Steer your paired workstation with full support for skills, hooks, and subagent reviews.
- **Antigravity Mobile (Remote Agents):** Local lifecycle hooks and custom `stdio` MCP servers do not run inside isolated cloud sandboxes.

## License

[MIT](https://github.com/thang-brian/code-mate/blob/master/LICENSE) · [Source & Issues](https://github.com/thang-brian/code-mate)
