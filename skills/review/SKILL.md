---
name: review
description: Review finished code in one pass - changes beyond the request, effects on other places, security holes, bugs, and recorded logic that is now out of date. Use after coding, before a commit or merge, for a branch or pulled changes, and when the code-mate notice at the end of a turn names files to check.
argument-hint: "[empty = current changes, or a branch, file or deep]"
---

# Review the change

Target: $ARGUMENTS

`logic` below means `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/logic.py"`. Match the effort to the size of the change: a few local lines
need steps 1, 4 and 6 only, and a short answer.

1. **Collect.** `logic review --session ${CLAUDE_SESSION_ID}` in each repository that was changed. It takes the uncommitted changes, or
   the commits of this branch if there are none; `--base REF` compares with something else. Then read the diff itself, new
   files included. The script finds places to look at. It does not decide whether they are wrong.
2. **Beyond the request?** Every changed block must answer to something the user asked for. `OPENED OUTSIDE THE SCOPE` is an error.
   Look also for what no mark shows: a route, API or direct link that is now reachable, a default that changed for everyone.
3. **Who else is affected?** For each `shared:` line, and for each changed function with `trace_path(direction="inbound")` and
   `git grep`, say whether its users behave the same. Stored data and request formats: check every other reader and writer
   ([research.md](${CLAUDE_PLUGIN_ROOT}/references/research.md)).
4. **Security.** Follow [security.md](${CLAUDE_PLUGIN_ROOT}/references/security.md) for the changed code. A small diff can still carry
   the worst hole, so never skip this step.
5. **Does it work?** Look for wrong conditions, missing cases, and values that can be empty. Run the project's own tests for the
   affected paths if they can run here.
6. **Recorded logic.** For each `re-read:` line, read the new code. Still true: `logic accept ID`. No longer true: correct the
   entry first. Record a new rule only if it would be costly to guess ([format](${CLAUDE_PLUGIN_ROOT}/references/entry-format.md)),
   with `confidence: partial (review)` unless its whole flow was traced.

**deep**: only when the user asks for it. After the steps above, also run the built-in `security-review` and `code-review` skills if this
session has them, and merge the results without repeating a finding. They cost much more.

**Fix or report?** Take back your own edits that nobody asked for, and fix holes that your own edits in this conversation
opened. Everything else is reported, not changed: older problems, other people's code, anything that needs a decision.

**Report**, in the user's language: first whether it can go in as it is. Then the findings, worst first, each with `file:line`,
what happens and to whom, and the fix. Mark those that were there before this change. Then what was fixed, and
what was not checked. Leave out empty sections and points where nothing was found. Never print a password, key or token; give its place only.
