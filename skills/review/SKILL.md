---
name: review
description: Review finished code in one pass - changes beyond the request, effects on other places, security holes, bugs, code quality and style, outdated entries. Use after coding, before a commit or merge, for a branch or pulled changes, and when a code-mate notice names files to check.
argument-hint: "[empty = current changes, or a branch, file or deep]"
---

# Review the change

Target: $ARGUMENTS

`logic` below means `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/logic.py"` (or `scripts/logic.py` two levels above this `SKILL.md` when `${CLAUDE_PLUGIN_ROOT}` is not set).

**Keep it cheap.** Every call reads the whole conversation again, so few large calls cost less than many small ones. Send
independent calls together. Do not open a file when the diff, an entry or the index answers the question. A few local lines need
steps 1, 2, 4, 5, 6 and 8 and a short answer.

**Long conversation already** (many files read or edited here), and more than a few changed lines: do not run steps 1 to 7 here. Give them to one
`code-mate:reader` (or `research` in Antigravity), with the brief below, and do step 8 from its report. A fresh context is far cheaper and has not talked itself into the change.

**Brief** for `code-mate:reader` / `research`: the path of this file, the plugin folder (`${CLAUDE_PLUGIN_ROOT}` or the folder two levels above this `SKILL.md`), the repository, the request and agreed scope in the user's words, the exact `logic review` command, which steps,
"change no files, record nothing, return at most 30 lines: findings and doubts with `file:line`, changed contracts (functions, columns, request fields, session keys,
constants), entries to correct". If that agent does not exist or cannot reach the code, use any fresh subagent. Then record entries (step 7) yourself.

**First question: does the change do what the request says, and nothing beyond it?** Do not judge whether a clear request is right.
Where it goes against an earlier task or rule, that is one line in the report, not a finding against the change.

## 1. Collect

`logic review --session ${CLAUDE_SESSION_ID}` (omit `--session ...` outside Claude Code) in each repository that was changed. It takes the uncommitted changes, or the commits of this
branch if there are none; `--base REF` compares with something else. It reads the checked-out code: if the target is another branch, ask the
user to check it out first. The output lists what to look at, the rules already known, one index query, and the diff. If the diff is in a file, read it once and in full.

**`LARGE CHANGE`** means that only a plan was printed. Then:

1. Ask the user once how far to go, with the numbers from the plan: the risky files (`--risk`, recommended), everything, or one area.
   If nobody can answer, take the risky files and say so.
2. One part: do it here. Several parts: one `code-mate:reader` (or `research` in Antigravity) each, with the brief above, `--part N` (and `--risk` if chosen) and "steps 2 to 7 for
   this part only". Without subagents, go through the parts in order.
3. Check yourself what crosses the parts: the plan's "changed in one part and used in another" line, and each contract that one part changed
   against the others. Then steps 7 and 8 once for everything.

## 2. Start from what is known

The printed rules (or the printed `show ...` command, if there are many) already say how this code behaves, so do not research it again. Do the changed lines still
keep each rule? A rule that breaks without being asked for is a finding.

Entries marked OUT OF DATE are learned again now, without asking, and only these:
`git fetch --quiet origin <default branch>` once if possible, then the printed `show ... --default`. It prints the code of the
default branch without switching branches. Correct the text and line numbers, then `logic accept ID --default`.

## 3. Who else is affected?

Send the printed `callers` query to the index with `query_graph`: one call for all changed functions. Make sure that the index is current first, and index the
repository if it is missing or old ([research.md](../../references/research.md)). The `shared:` lines cover templates, settings and
names that the index misses. Search with `git grep` only for what both cannot see: columns, request fields, session keys, built names.
Then say for each user of the changed code whether it behaves the same.

## 4. Beyond the request?

Every changed block must answer to something the user asked for. `OPENED OUTSIDE THE SCOPE` is an error; `OPENED, no scope agreed` is a
question for the report. Ask it of each added or changed condition, not only of each block: what is it for, and which words of the
request need it? A condition that covers more values than the request names is a finding. If an input now gets a different result,
check it against [behaviour.md](../../references/behaviour.md): the other places that read it, and the task that
set the old result. Look also for what no mark shows: a route, API or direct link that is now reachable, a default that changed for everyone.

## 5. Security and correctness

Follow [security.md](../../references/security.md) for the changed code. A small diff can still carry the worst hole, so never skip
this. `look:` lines are leads, not findings. Then look for wrong conditions, missing cases, and values that can be empty. Run the
project's own tests for the affected paths if they can run here (use `test:` from `.code-logic/style.md` when recorded).

## 6. Clean code and style

Check the added lines against [craft.md](../../references/craft.md) and `.code-logic/style.md`: search the index for
each new function, to find one that already did the job; the class it was put in; logic in a view; mixed naming or indentation; a new
file off the language standard. Also check for leftover debug statements (`console.log`, `var_dump`, `dd`, temporary `print`) and hardcoded local/staging URLs or settings before handoff. These are findings, not taste. Code that was there before is not judged.

## 7. Recorded logic

- "this branch changes its lines": leave the entry. It describes the default branch until this is merged. Name it in the report.
- "re-read, then accept" (the default branch is checked out): read the new code, correct the entry if needed, `logic accept ID`.
- Entries you corrected or added about money, access rights or accounts: one "Independent check" ([format](../../references/entry-format.md)) for all of them, at the end.
- A new rule that would be costly to guess: `logic wait "<rule>" --at <path>:<start>-<end>` on a branch, an entry with `confidence: partial (review)` on
  the default branch. `WAITING LIST`: end the report
  with the question whether to record the merged rules now, once per conversation, and record them only after a yes.

## 8. Report

In the user's language, without empty sections. Never print a password, key or token; give its place only.

1. Does it do what was asked and nothing more? Then: can it go in as it is? List any out-of-scope edge cases or follow-up items discovered separately so the developer or PM can confirm or raise a change request.
2. **Findings**, worst first: `file:line`, what happens and to whom, the fix. Mark those that were there before this change. Only what you
   traced from cause to effect and could not disprove.
3. **Not sure**: at most five, one line each, with what would settle it. Drop the rest, and anything that is only taste. A breach of craft.md in the new code is not taste.
4. **Try by hand**, if users can notice the change: 3 to 7 steps, each with who and where, what to do, and what should be seen. Take the main path, the
   most likely failure, one other place that shares the code, and each neighbour that must still be closed. What should be seen comes
   from the request or an existing rule, never from the new code alone: mark a result that nobody decided as "not confirmed". End with: not yet checked by a
   person. Change that only after someone says they tried it. Tests passing or code read by you is not that.
5. What was fixed, and what was not checked: files left out, and why callers came from text search if the index was not used.

**Fix or report?** Take back your own edits that nobody asked for, and fix holes and craft.md breaches that your own edits in this conversation made. Everything
else is reported, not changed: older problems, other people's code, anything that needs a decision.

**deep**: only when the user asks for it. Also run the built-in `security-review` and `code-review` skills (or `security-audit` and `code-reviewer` in Antigravity) if this session has them, and merge the
results without repeating a finding. They cost much more.
