---
name: review
description: Review finished code in one pass - changes beyond the request, effects on other places, security holes, bugs, and recorded logic that is now out of date. Use after coding, before a commit or merge, for a branch or pulled changes, and when the code-mate notice at the end of a turn names files to check.
argument-hint: "[empty = current changes, or a branch, file or deep]"
---

# Review the change

Target: $ARGUMENTS

`logic` below means `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/logic.py"`.

**Keep it cheap.** Every step reads the whole conversation again, so few large calls cost less than many small ones. Send
independent calls together. Read a diff once and in full, not file by file with `grep` and `sed`. Do not open a file when the diff, an
entry or the index already answers the question. Match the effort to the change: a few local lines need steps 1, 2, 5 and 7 and a short answer.

## 1. Collect

`logic review --session ${CLAUDE_SESSION_ID}` in each repository that was changed. It takes the uncommitted changes, or the commits of this
branch if there are none; `--base REF` compares with something else. It reads the checked-out code: if the target is another branch, ask the
user to check it out first. The output lists what to look at, what is known, one index query, and a file with the whole diff.

**`LARGE CHANGE`** means that only a plan was printed. Then:

1. Ask the user once how far to go, with the numbers from the plan: the risky files (`--risk`, recommended), everything, or one area.
   If they already said it, or nobody can answer, take the risky files and say so. A small change never needs this question.
2. One part: do it here. Several parts: give each to its own subagent, so that no context has to carry the whole change. The brief: this
   file's path, the repository, the `--part N` command (with `--risk` if chosen), "steps 2 to 6 for this part only, change no files, and
   return at most 30 lines: findings with `file:line`, changed contracts (functions, columns, request fields, session keys, constants) and
   entries to correct". No subagents available: work through the parts in order and keep only the findings of each.
3. Check yourself what crosses the parts: the plan's "changed in one part and used in another" line, and each contract that one part changed
   against the others. Then steps 6 and 7 once for everything.

## 2. Start from what is known

Run the printed `show ...` command: those entries already say how this code behaves, so do not research it again. Do the changed lines still
keep each rule? A rule that breaks without being asked for is a finding.

Entries marked OUT OF DATE are learned again now, without asking, and only these:
`git fetch --quiet origin <default branch>` once if possible, then the printed `show ... --default`. It prints the code of the
default branch without switching branches. Correct the text and line numbers, then `logic accept ID --default`.

## 3. Who else is affected?

Send the printed `callers` query to the index with `query_graph`: one call for all changed functions. Make sure that the index is current first, and index the
repository if it is missing or old ([research.md](${CLAUDE_PLUGIN_ROOT}/references/research.md)). The `shared:` lines cover templates, settings and
names that the index misses. Search with `git grep` only for what both cannot see: columns, request fields, session keys, built names.
Then say for each user of the changed code whether it behaves the same.

## 4. Beyond the request?

Every changed block must answer to something the user asked for. `OPENED OUTSIDE THE SCOPE` is an error; `OPENED, no scope agreed` is a
question for the report. Look also for what no mark shows: a route, API or direct link that is now reachable, a default that changed for everyone.

## 5. Security and correctness

Follow [security.md](${CLAUDE_PLUGIN_ROOT}/references/security.md) for the changed code. A small diff can still carry the worst hole, so never skip
this. `look:` lines are leads, not findings. Then look for wrong conditions, missing cases, and values that can be empty. Run the
project's own tests for the affected paths if they can run here.

## 6. Recorded logic

- "this branch changes its lines": leave the entry. It describes the default branch until this is merged. Name it in the report.
- "re-read, then accept" (the default branch is checked out): read the new code, correct the entry if needed, `logic accept ID`.
- New rules wait until they are on the default branch. Then record only what would be costly to guess
  ([format](${CLAUDE_PLUGIN_ROOT}/references/entry-format.md)), with `confidence: partial (review)` unless the whole flow was traced.

## 7. Report

In the user's language. First whether it can go in as it is. Then the findings, worst first, each with `file:line`, what happens and to whom, and the
fix. Mark those that were there before this change. Then what was fixed, and what was not checked: files left out of the selection, and
whether callers came from the index or, and why, from text search only. Leave out empty sections. Never print a password, key or token; give its place only.

**Fix or report?** Take back your own edits that nobody asked for, and fix holes that your own edits in this conversation opened. Everything
else is reported, not changed: older problems, other people's code, anything that needs a decision.

**deep**: only when the user asks for it. Also run the built-in `security-review` and `code-review` skills if this session has them, and merge the
results without repeating a finding. They cost much more.
