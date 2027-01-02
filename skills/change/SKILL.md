---
name: change
description: Write or change code cleanly without going beyond the request. Use before writing or editing any code, without being asked - new features, new files, fixes, refactors, and opening, closing or changing behaviour.
user-invocable: false
disable-slash-command: true
---

# Change only what was asked, and write it cleanly

Request: $ARGUMENTS

`logic` below means `python3 "${PLUGIN_ROOT:-${CLAUDE_PLUGIN_ROOT}}/scripts/logic.py"` (or `scripts/logic.py` two levels above this `SKILL.md` when neither variable is set).
Continuing work from an earlier chat? Run `logic handoff` first to load the auto-saved branch context (and `logic handoff --clear` when finished).
Before writing code, read [craft.md](../../references/craft.md) once.

**First rule: do what the request says, and nothing beyond it.** A clear request is carried out as written, without stopping to argue
whether it is right: whoever wrote it answers for that. If it goes against an earlier task or rule, still do it and say so in one
line. Ask only when the request is vague, so that you would have to guess whether something belongs to it.

**Every change, however small.** Before writing each condition or branch that you add or change, answer:

1. What is it for, and which words of the request need it?
2. Is it inside what has to change? If you cannot point to the words, leave it out. If the words can be read both ways, ask.

Write the narrowest condition that meets the request. "404 for pages past the last one" needs `page > last`, not also `page < 1`.

**Small and local?** One place, nothing closed on purpose, no function, setting or template that others use: make the edit in the
style of the file and skip the rest. New logic, a new function or a new file is never small. Neither is a change in what an input
gets back: a status code, redirect, rejection, default value or indexing rule.

1. **Pin down the request** in three lines: what changes, for whom and on which pages, what stays as it is. Turn a vague word such as
   "invalid" or "empty" into the values it means. For a short 1–2 sentence prompt, run `logic context "<request>"` first (one call for
   branch, handoff, matching terms, top rules, and closed warnings — works even without `.code-logic/`), inspect the relevant code to
   resolve what the code can answer, and only ask the user at most 1–2 short questions (with a recommended default) for genuinely ambiguous decisions.
2. **List what is closed.** `logic closed <words>`, with the words of the request and the code's own. Then `logic find <topic>`.
   Judge each place by the reason in its mark, not by the function or link it uses:
   - the request names it: in scope
   - same mark, same function or same link, but another feature, page or user type: **stays closed**
   - unclear: ask the user, with the list. One question for all of them. Do not open it meanwhile.
   For a bug, follow [debug.md](../../references/debug.md) before editing.
   **Does an input that gets a result today get a different one?** Then follow
   [behaviour.md](../../references/behaviour.md) before editing. Otherwise skip it.
3. **List who shares the code** you are about to change: with the index first (`query_graph` or `trace_path`), then `git grep` for
   settings, templates, styles and scripts, and `logic file <path>:<line>` for recorded rules the edit would break. Stored data or a request
   format: find every other reader and writer. If a rule would break and that was not the request, ask before editing ([research.md](../../references/research.md)).
4. **Design before editing** ([craft.md](../../references/craft.md)), in a few lines: what already exists and is
   called (and what you searched), which class owns the new code and why, what stays in the view, and the style of each file touched.
5. **Choose the narrowest edit.**
   - Change the requested place, not the shared function, flag or template behind it. New logic goes into its owning class and is
     called from that place: that is not widening the change.
   - If the shared part must change, add a parameter or condition whose default keeps the old behaviour for everyone else.
   - Never flip a global switch to open one page. Never search and replace a mark or condition across files.
   - No refactoring, renaming, formatting or fixing of other things on the way. Mention them at the end instead.
   - For multi-layer upgrades or wide changes: work in order (Core/Framework -> Dependencies -> App) in small batches with a blind review after each batch (use `logic handoff` across fresh chats), never mix compatibility fixes with business-logic changes, and check callers/reachability before spending effort or adding packages for dead code.
6. **Set the scope** when something closed is to be opened. The user confirms the list once:
   `logic scope "<request>" --open <path:line> ... --files <path> ... --session ${CLAUDE_SESSION_ID}` (omit `--session ...` outside Claude Code)
   List only places the request names. Never widen the scope to get past a question: a refusal means it stays closed.
7. **Edit**, with the edit tools rather than `sed` or scripts, so that the guard sees each change.
8. **Review.** When the work is finished, follow the `code-mate:review` skill once for the whole change — using a fresh blind subagent (`code-mate:reader` / `research` / Codex read-only subagent) for anything beyond a 1–3 line trivial local edit.
9. **Keep what surprised you.** Only where the code turned out different from what you first assumed, and the next person would assume
   the same. Usually that is nothing or one rule. You have read the code already, so do no new research.
   - The rule is on the default branch: extend or add an entry with `confidence: partial (change)`, cite lines you did not change, `logic accept ID`.
     About money, access rights or accounts: "Independent check" in the entry format.
   - The rule is new on this branch: `logic wait "<rule>" --at <path>:<start>-<end>`. It is recorded after the merge.

**Report**, in the user's language and in this order: what was changed (`file:line`); what existing code it reuses, and why new code
sits where it does; what looks related and was left closed; what shared code was touched
and why the others are unaffected; what was not checked; after behaviour.md, its table and the rows nobody has confirmed. If the user says that something is closed on purpose and the code
does not show it, record it (`keep:` in [entry-format.md](../../references/entry-format.md)).
