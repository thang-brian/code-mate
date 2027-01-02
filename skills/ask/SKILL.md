---
name: ask
description: Answer how this codebase behaves (rules, conditions, limits, what a change would affect) from recorded logic and the code index, with file and line. Use for any question about existing behaviour, and before coding in an area whose rules are not known yet.
argument-hint: "[question]"
---

# Answer from code, not from memory

Question: $ARGUMENTS

1. **Look up.** Run `python3 "${PLUGIN_ROOT:-${CLAUDE_PLUGIN_ROOT}}/scripts/logic.py" find <2-4 key words> --read` (or `scripts/logic.py` two levels above this `SKILL.md` when neither variable is set). Short natural-language questions (1–2 sentences) also work directly — `find` ranks by corpus IDF and ignores words absent from the store; use `context "<question>"` when you also need branch, handoff, or closed-place warnings. It prints the best entries with the code they
   cite, as it is now: do not open those lines again. Search in the language the entries are written in, with the code's own domain words.
   When a pair was missing (the same thing named differently in the code, the entries or the question), add it to
   `.code-logic/terms.md`. If the code is on another machine, run the copy there: `python3 <root>/.code-logic/logic.py`.
2. **Is that enough?** If a full entry with every source `[OK]` answers the whole question, go straight to step 5: no index, no files, no notes.
   About money, access rights or accounts, only when it is `[VERIFIED]`. Never for "what would this change affect?". Otherwise do steps 3 and 4 for what is missing:
   - `[CHANGED]`, `[MISSING]`: the entry is a hint. `show ID --default`: either the default branch moved on, then learn the entry again from there,
     or only this branch differs, then answer for this branch and leave the entry.
   - `[PARTIAL]`: check the parts it leaves open. `[NOT VERIFIED]`: only its writer has checked it, look for the missing exception.
3. **Research what the entries do not cover** with the index, before any `grep`. If the repository has no index or it is behind the code,
   index it first. When `find` had nothing, make the calls it printed before anything else. Read
   [research.md](../../references/research.md) for the calls and their blind spots.
   Follow the whole path: entry point, condition, write, and who reads the result.
   For "what would this change affect?": `logic.py file <path>:<line>` for recorded rules, `trace_path(direction="inbound")` and
   `git grep` for callers, and every other reader and writer of the same data.
4. **Try to break the answer** before giving it. For "only", "always" or "never", search every writer and reader.
   For several apps or repositories, check each; copies drift apart.
5. **Answer** in the user's language. First the answer in one or two sentences, then the conditions and exceptions, with
   `file:line` for each. Separate what the code shows from what you infer, and name what you could not check
   (database contents, settings, external services). Give the branch when it is not the default one.
6. **Keep it, sparingly.** Correct an entry that was wrong. If a store exists and research found a business rule that took more
   than one search and would be costly to guess, or found a cause or rule where `find` had nothing, extend the entry on that subject, or add one if there is none, as described in
   [entry-format.md](../../references/entry-format.md). A new entry from here carries `confidence: partial (ask)`.
   Run `accept ID` and say so in one line. If it is about money, access rights or accounts: "Independent check" there, once, before answering. Its words go to `terms.md`. Record nothing for a small or one-off question.
   On a branch, a rule that exists only there goes to `logic.py wait`, never into an entry.
7. **Waiting list.** If `find` says that rules seem to be merged, end the answer with one line: "N rules on the waiting list are merged. Record them
   now?" Ask once per conversation. After a yes, follow "Which branch" in the entry format. After a no, leave them.

If no store exists, offer the `learn` skill in one line. Do not create a store just to answer.

Do not change application code for a question.
