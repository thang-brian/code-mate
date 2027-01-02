# Code Mate

[![Tests](https://github.com/thang-brian/code-mate/actions/workflows/test.yml/badge.svg)](https://github.com/thang-brian/code-mate/actions/workflows/test.yml)
![Version](https://img.shields.io/badge/version-0.16.0-blue)
![Platforms](https://img.shields.io/badge/platforms-Claude%20Code%20%7C%20Antigravity%20%7C%20Codex-informational)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

A plugin for Claude Code, Antigravity, and OpenAI Codex that works like a teammate who knows the codebase. It answers questions from the code instead of guessing,
writes clean code that reuses what is already there, keeps changes within what you asked for, and reviews the result,
security included.

It works with any language and any codebase. The agent replies in the language you write in.

### Why Code Mate?

- **Hash-tracked business logic (`.code-logic/` + `lock.json`)**: Rules stay tied to exact source lines on the default branch and flag when code drifts.
- **Strict scope & closed-place guard**: `PreToolUse` and `Stop` hooks prevent accidentally reopening disabled features (`closed.md`) or silently altering shared code.
- **Independent second reader (`[VERIFIED]`)**: High-risk rules (money, access rights, accounts) are cross-checked by a fresh read-only agent without seeing the recorded answer.
- **Low token overhead**: Minimal baseline context (~406 tokens), `codebase-memory-mcp` index-first search guard, and zero external Python dependencies.

## Commands

| Command | Use it to |
|---|---|
| `/code-mate:ask <question>` | Find out how the system behaves, or what a planned change would affect. Answers cite file and line. |
| `/code-mate:review` | Check finished code: changes beyond the request, side effects, security holes, bugs, outdated notes. |
| `/code-mate:learn [area]` | Learn a codebase, or one area of it. Leave the area empty to start with a survey. |

Day to day you need `ask` and `review`. Use `learn` once when you start on a codebase or a new area. Claude can also start them on
its own when they fit. Before it writes or edits code, Claude follows a fourth skill, `change`, which pins down what the request covers,
looks for code that already does the job, and picks the class that should own new code. The rules are in `references/craft.md`.
For new files it checks the official source of the language standard again when its last check is more than 3 months old.
You do not call that one yourself.

`review` looks at your uncommitted changes. If there are none, it looks at the commits of the current branch. It starts from what was already
learned and from the code index, so that it does not research the same things twice. For a large change it shows a plan first and asks
how far to go. The parts are then reviewed separately, which costs less than one very long session.

The report separates confirmed findings from doubts, and ends with a short list of steps to try by hand. Until somebody has tried them, the
change is reported as not yet checked by a person.
`/code-mate:review deep` also runs Claude Code's built-in `security-review` and `code-review`. That is more thorough and costs much more.

## Install

**Claude Code**, from GitHub:

```
claude plugin marketplace add thang-brian/code-mate
claude plugin install code-mate@code-mate
```

From a local copy, replace the first line with `claude plugin marketplace add /path/to/code-mate`.
Then start a new session, or run `/reload-plugins` in the current one.

**claude.ai and Cowork:** zip the contents of this folder and upload the file under **Customize > Plugins**.

**Antigravity**, from GitHub:

```
git clone https://github.com/thang-brian/code-mate.git ~/.gemini/config/plugins/code-mate
```

Or from a local copy (symlink or copy directly — avoid `agy plugin install`, which imports the Claude manifest and omits `scripts/` and `references/`):

```
ln -s /path/to/code-mate ~/.gemini/config/plugins/code-mate
```

To share with a team via Git, place or submodule it in `.agents/plugins/code-mate` inside your project repository.

**OpenAI Codex**, from GitHub:

```
codex plugin marketplace add https://github.com/thang-brian/code-mate
codex plugin add code-mate@code-mate
```

From a local copy, replace the URL with `/path/to/code-mate`. The repository includes `.codex-plugin/plugin.json`, `.codex-plugin/hooks.json`, and `.agents/plugins/marketplace.json`. Review and trust the plugin hooks in Codex to enable the `PreToolUse`, `PostToolUse`, and `Stop` guards.

> Note: OpenAI's public universal plugin directory only accepts skills-only or remote-MCP plugins and does not run local lifecycle hooks. Use the local/GitHub marketplace installation for the full guard set.

Then run `/code-mate:learn` (or ask the agent to learn the codebase) once in your project.

### Requirements

- Python 3.8 or later, and git. No Python packages are needed.
- Recommended: [codebase-memory-mcp](https://github.com/DeusData/codebase-memory-mcp), installed separately, for fast search through a
  code index. Every command uses it before text search. Claude indexes a repository that has no index yet, or an old one. Without it the
  plugin uses `git grep`, which is slower.

## What it remembers

What Claude learns is written to a `.code-logic/` folder next to your code, never into the plugin. Several related repositories
can share one folder in their parent directory. You decide whether to commit it. To leave a client repository untouched without editing `.gitignore`, add `.code-logic/` to `.git/info/exclude` or set `CODE_LOGIC_DIR` outside the repo. It describes how your system works, so think
twice before you commit it to a public repository.

Each entry states a rule and the lines that prove it:

```
### PAY-03 · A failed renewal keeps access for 7 days
- The nightly job retries a failed charge on days 1, 3 and 7. After day 7 it sets `users.plan = free`.

Sources:
- `billing/jobs/renew.py:41-68` — retry days and the downgrade
```

The plugin stores a hash of those lines. When they change, it names the entries to read again. When they only move to other line
numbers, it corrects the numbers itself. An unchanged hash means that the cited lines are the same. It does not prove that no
other code changes the behaviour.

Entries describe the default branch, such as `main`. A feature branch does not change them before it is merged. When the default branch has moved
on, `ask` and `review` learn the entries they need again from there, without switching your branch.

After a larger change, Claude also records what it did not expect to find in the code. Rules that exist only on your branch wait in
`waiting.md` until the branch is merged. It does not matter where or how you merge: on the website, in a terminal, with a merge commit, squash or
rebase. The next `ask` or `review` notices it and asks whether to record the rules. To see merges made elsewhere, the plugin runs `git fetch` for
the default branch, at most once an hour and only while something is waiting.

The default branch is found from git, whatever its name. If git does not know it, nothing is recorded and Claude tells you the command to set it.

Entries written by `learn` were traced from end to end. Entries that come from a single question or change are marked
`confidence: partial` and rank lower until `learn` completes them.

### A second reader for what is expensive to get wrong

Whoever writes a rule tends to miss the same exception when checking it. Entries about money, access rights and accounts therefore carry a question:

```
### PAY-03 · A failed renewal keeps access for 7 days
verify: When, and for whom, does access end after a failed renewal? Start: nightly renewal job, pricing page
```

A second agent gets the question, but not the recorded answer, and reads the code on the default branch. Claude then compares the two and settles each
difference in the code. The entry shows `[VERIFIED]` until its text or its cited lines change, and `[NOT VERIFIED]` otherwise.

To keep the cost down, the second agent is a small read-only one on a cheaper model, up to six entries share one check, unchanged entries are not checked again, and all other entries are left out. Where no
subagents are available, the entry stays `[NOT VERIFIED]`. Stores from earlier versions work as before: a question is added when Claude
works on such an entry again.

## Staying within the request

Code is often closed on purpose: a hidden button, a page behind a flag. One request to reopen something can easily reopen
its neighbours, because they share a function or a marker.

- Every added or changed condition has to answer what it is for and which words of the request need it, in small edits too.
- When an input would get a different result than today (status code, redirect, default value), Claude first reads every place
  that handles it and the tasks behind them. A clear request is done as written, with a line about what it goes against. Claude
  asks only when the words are too vague to tell what belongs to the request, and changes nothing you did not ask for.
- List the markers your code uses in `.code-logic/closed.md`. `learn` looks for them too.
- When Claude is about to change such a place, you are asked first. For a request to reopen something, you approve the list of
  places once. Everything outside the list still needs your answer.
- At the end of a turn, the plugin names shared functions, settings and templates that were changed, and the files that use them.

A `closed.md` looks like this:

```
question: Open something that is closed on purpose?

- `DISABLED-FOR-LAUNCH` — hidden until the full launch
```

## Security review

Every `review` checks the changed code for prices or permissions taken from the browser, missing permission checks, unsafe file
paths, queries, commands and output, removed checks, and secrets in code. The script points at suspicious lines. Claude reads
the code before it calls something a problem. Lines that look like a secret are redacted as `<REDACTED:len=N>` before reaching
the model, and `PreToolUse` hooks ask permission before reading `.env`/key files or reading/writing files with hardcoded secrets.

## Token use

- A question that a complete, unchanged entry answers takes one lookup: the entry is printed with the code it cites, and nothing else is opened. For money,
  access rights and accounts this needs a `[VERIFIED]` entry.
- `review` prints the known rules and a short diff in one call. After a long conversation it runs in a fresh read-only agent, `code-mate:reader`,
  because every call in a long conversation reads all of it again.
- Text of deleted files is not printed. Their names, callers and removed checks still are.
- Start `review` and new tasks in a new session when you can. That saves more than anything the plugin does.

## Limits

- The guard sees places that carry a listed marker or have an entry with a `keep:` line. It does not see code that was closed without either.
- The first code search (`grep -r`, `git grep`, `rg`, the Grep tool) made before the code index was queried is refused with the call to make instead.
  It happens once per agent: the same search run again passes, so a machine without the index is never stuck, and nothing forces the index call.
- Where the code is on another machine than the session (claude.ai project threads), hooks see the commands but not that machine's files:
  the search guard works, the closed-place question and the end-of-turn summary do not.
- Hooks see edits made with the agent's edit tools (Claude Code's `Edit`/`Write`, Antigravity's `edit_file`/`write_file`, or Codex's `apply_patch`). Changes made through shell commands show up only in `review`.
- On Codex, `PreToolUse` hooks cannot trigger an interactive `ask` prompt directly, so secret/closed-place/scope guards return `deny` with the reason and instruct the agent to ask you before proceeding.
- Effects through data, CSS or names built at run time can be missed. Test the result in the running application.
- `[VERIFIED]` means that a second agent was asked and the differences were settled. Both can still miss the same thing, and the script cannot
  tell how carefully the answers were compared.
- The security check is a reading of the change. It is not a penetration test, and it does not cover server settings or
  vulnerabilities in dependencies.

## What runs on your machine

Hooks call `scripts/logic.py`: before an edit, after an edit, at the end of a turn, and before a code search or an index query. The script uses only the Python standard
library and git, makes no network requests, and writes only to `.code-logic/` and to temporary files. During work the hooks stay silent
unless a closed place is about to change, and a turn ends with at most one summary.

You can use the script directly, for example in CI:

```
python3 scripts/logic.py review --base origin/main   # exit code 1 if a closed place was opened outside the approved scope
python3 scripts/logic.py check                       # which entries no longer match the code
python3 scripts/logic.py health                      # summary of entry states, partial/unverified counts, and waiting rules
python3 scripts/logic.py handoff                     # read or note the auto-saved branch handoff for a fresh chat
python3 scripts/logic.py secrets                     # scan locally for hardcoded secrets (values redacted, dummy filtered)
python3 scripts/logic.py                             # all commands
```

## Development

```
python3 -m unittest discover -s tests
claude plugin validate .
agy plugin validate .
```

## License

[MIT](LICENSE) · [Changelog](CHANGELOG.md)
