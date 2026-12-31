---
name: change
description: Write or change code cleanly without going beyond the request. Use before writing or editing any code, without being asked - new features, new files, fixes, refactors, and opening, closing or changing behaviour.
user-invocable: false
---

# Change only what was asked, and write it cleanly

Request: $ARGUMENTS

`logic` below means `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/logic.py"`.
Before writing code, read [craft.md](${CLAUDE_PLUGIN_ROOT}/references/craft.md) once.

**Small and local?** One place, nothing closed on purpose, no function, setting or template that others use: make the edit in the
style of the file and skip the rest. New logic, a new function or a new file is never small.

1. **Pin down the request** in three lines: what changes, for whom and on which pages, what stays as it is.
2. **List what is closed.** `logic closed <words>`, with the words of the request and the code's own. Then `logic find <topic>`.
   Judge each place by the reason in its mark, not by the function or link it uses:
   - the request names it: in scope
   - same mark, same function or same link, but another feature, page or user type: **stays closed**
   - unclear: ask the user, with the list. One question for all of them. Do not open it meanwhile.
   For a bug, first find the line that causes it and check that it explains every symptom. A fix that does not help is taken back, not built upon.
3. **List who shares the code** you are about to change: with the index first (`query_graph` or `trace_path`), then `git grep` for
   settings, templates, styles and scripts, and `logic file <path>:<line>` for recorded rules the edit would break. Stored data or a request
   format: find every other reader and writer. If a rule would break and that was not the request, ask before editing ([research.md](${CLAUDE_PLUGIN_ROOT}/references/research.md)).
4. **Design before editing** ([craft.md](${CLAUDE_PLUGIN_ROOT}/references/craft.md)), in a few lines: what already exists and is
   called (and what you searched), which class owns the new code and why, what stays in the view, and the style of each file touched.
5. **Choose the narrowest edit.**
   - Change the requested place, not the shared function, flag or template behind it. New logic goes into its owning class and is
     called from that place: that is not widening the change.
   - If the shared part must change, add a parameter or condition whose default keeps the old behaviour for everyone else.
   - Never flip a global switch to open one page. Never search and replace a mark or condition across files.
   - No refactoring, renaming, formatting or fixing of other things on the way. Mention them at the end instead.
6. **Set the scope** when something closed is to be opened. The user confirms the list once:
   `logic scope "<request>" --open <path:line> ... --files <path> ... --session ${CLAUDE_SESSION_ID}`
   List only places the request names. Never widen the scope to get past a question: a refusal means it stays closed.
7. **Edit**, with the edit tools rather than `sed` or scripts, so that the guard sees each change.
8. **Review.** When the work is finished, follow the `code-mate:review` skill once for the whole change.
9. **Keep what surprised you.** Only where the code turned out different from what you first assumed, and the next person would assume
   the same. Usually that is nothing or one rule. You have read the code already, so do no new research.
   - The rule is on the default branch: extend or add an entry with `confidence: partial (change)`, cite lines you did not change, `logic accept ID`.
     About money, access rights or accounts: "Independent check" in the entry format.
   - The rule is new on this branch: `logic wait "<rule>" --at <path>:<start>-<end>`. It is recorded after the merge.

**Report**, in the user's language and in this order: what was changed (`file:line`); what existing code it reuses, and why new code
sits where it does; what looks related and was left closed; what shared code was touched
and why the others are unaffected; what was not checked. If the user says that something is closed on purpose and the code
does not show it, record it (`keep:` in [entry-format.md](${CLAUDE_PLUGIN_ROOT}/references/entry-format.md)).
