---
name: learn
description: Learn the business logic of a codebase as entries tied to source lines. Use when asked to learn, map, document or onboard onto a codebase or an area of it, or to refresh what was learned.
argument-hint: "[area or repository, empty = survey first]"
---

# Learn a codebase

Scope: $ARGUMENTS

Read [entry-format.md](../../references/entry-format.md), [store.md](../../references/store.md) and
[research.md](../../references/research.md) first. `logic` below means
`python3 "${PLUGIN_ROOT:-${CLAUDE_PLUGIN_ROOT}}/scripts/logic.py"` (or `scripts/logic.py` two levels above this `SKILL.md` when neither variable is set). Never change application code.

## 1. Store

Run `logic list`. If there is no store, choose the root: the repository, or the parent folder when several repositories share
users, data or sign-in. Then `logic init <root>`. If a store exists, extend it and run `logic check` first.
Make sure each repository in scope has a current index (research.md), and search with it before `grep`.
Entries describe the default branch. If another branch is checked out, find the places with the index, but read the lines you record
with `git show origin/<default>:<path>` and use `logic accept ID --default` (entry-format.md, "Which branch"). Do not switch the user's branch.

## 2. Survey (no scope given, or no map yet)

- Read the README, CLAUDE.md, AGENTS.md or GEMINI.md. They are claims to verify, not sources.
- `get_architecture` for routes, entry points and hotspots. List scheduled jobs, webhooks and queue consumers too: rules hide there.
- Files that change most: `git log --since="1 year ago" --name-only --format= | sort | uniq -c | sort -rn | head -40`.
- Look for things closed on purpose: `if (false)`, `DISABLED`, feature flags, commented-out links, and commits that say hide or
  disable. If people use a mark, write it to `closed.md`. Ask the user about what looks closed but has no mark.
- Write `map.md`: one row per domain with entry points, repositories, state (`learned` / `partly` / `not yet`) and its order.
  Put first what is expensive to get wrong: money, access rights, personal data, irreversible actions, contracts between services.
  Then what is asked or changed often.

- Write `style.md` as described in [craft.md](../../references/craft.md), "Conventions of a repository".
- **New / greenfield repo:** create `style.md` (language/version, framework, layout, `test:` command) and a light `map.md` first; skip detailed entries for code still changing daily, and record only fixed foundational decisions.
- **Short-term / client (outsource) work:** survey only the module or screens tied to the assigned ticket instead of mapping the whole repository.

Show the map to the user in a few lines, and start with the first domain without waiting.

## 3. One domain at a time

0. `logic list --partial`: complete the partial entries of this domain through the steps below, then remove their
   `confidence:` line.
   If `logic wait` shows merged rules, ask the user once whether to record them, and do so after a yes.
1. Find every entry point: route, job, webhook, admin screen, API.
2. Follow each to its effect: conditions, writes, calls to other services, what is shown on failure.
3. For each state (column, session key, flag), list all writers and readers. Differences between them are the entries worth having.
4. Compare parallel implementations and record the differences.
5. Add the domain's words to `terms.md`: what the code, the screens and the users call the same thing, in every language used.
6. Write entries for what someone would otherwise guess wrong. About 5 to 15 per domain; ten correct ones beat fifty shallow ones.

## 4. Refute before recording

For each entry, reopen the cited lines and look for a counterexample: another path, an early return, a setting, an older API.
Correct it or mark the part "not confirmed". Only then `logic accept ID...`.
Entries about money, access rights or accounts also get a `verify:` question, older ones of this domain too. When the domain is done, have
them checked together (entry-format.md, "Independent check"). Finish with `logic check`.

## 5. Report

Update `map.md`. Tell the user, in their language, which domains are done, the few findings that matter most, what looks wrong in the code
(reported, not fixed), what is not verified, and what comes next. For a large codebase stop after one or two domains and say so.
