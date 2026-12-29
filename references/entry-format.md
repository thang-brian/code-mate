# The store and its entries

```
<root>/.code-logic/        root = the repository, or a folder that holds several related repositories
  entries/<domain>.md      what was learned
  terms.md                 words that mean the same, so any of them finds the entry
  map.md                   domains, their order, and what is not learned yet
  closed.md                marks that show a place is closed on purpose
  waiting.md               rules that exist only on a branch, until it is merged (written by the script)
  lock.json                hashes of the cited lines (written by the script, no source text inside)
  logic.py                 copy of the script, so it also works without the plugin
```

It belongs to the codebase, not to the plugin. Whether to commit it is the user's choice.

## Entry

```
### PAY-03 · A failed renewal keeps access for 7 days
- The nightly job retries a failed charge on days 1, 3 and 7. After day 7 it sets `users.plan = free`.
- Exception: a session opened before that keeps the old plan until logout.
- Not confirmed: whether the payment provider also retries on its side.

Sources:
- `billing/jobs/renew.py:41-68` — retry days and the downgrade
- `web/auth/session.py:112-120` — plan is read only at login
```

- **Partial entries.** An entry whose flow was not followed from every entry point to every write and reader carries the line
  `confidence: partial (ask)` directly under its heading, with where it came from in brackets (`ask`, `change` or `review`). `list` and
  `find` mark it `[PARTIAL]`, and `find` lists it after full entries. No such line means it went through all steps of `learn`.
  Remove the line only after doing that work, then `accept` it.
- **Kept on purpose.** `keep: <reason>` directly under the heading says that this behaviour is a decision and must not change by
  accident. The guard then asks the user before an edit of the cited lines. Only for decisions the user or the code states.
- **To be verified.** `verify: <question>` directly under the heading, on entries about money, access rights or accounts. See below.
- Heading: `### ID · Title`. ID = capital prefix per domain, dash, number. Never reuse an ID. The title states the rule, so a search result alone is useful.
- Source line: ``- `path:start-end` — why it matters``. Path is relative to the root, always with a range.
- Cite the few lines that decide the rule (usually 3 to 40), not whole files. Every statement needs a source or the words "not confirmed".
- Say what the code does. If it looks like a bug, record the behaviour and put the doubt in its own entry (prefix `ASK`).
- Record values (limits, days, status codes, column names) and conditions, not a retelling of the code.
- Leave out what one search answers anyway: file locations, signatures, framework basics.
- Never copy passwords, keys, tokens or personal data. Name the setting instead.
- Write in the language of the existing entries, or the user's language in a new store. The word before the source list is free.
- Text under a plain `## Heading` is a note: `find` searches it, `check` does not.

## Independent check

Whoever wrote an entry misses the same exception when checking it. So entries about money, access rights or accounts, and only those,
are also read by a second agent that does not know the answer. `logic list`, `find` and `show` mark them `[VERIFIED]` or `[NOT VERIFIED]`.
Older entries without a `verify:` line stay as they are. Add the line when you work on them anyway.

1. Write the question so that it does not hint at the answer, and name where to start:
   `verify: When, and for whom, does access end after a failed renewal? Start: nightly renewal job, pricing page`.
   Not "does access really last 7 days?". One question must cover the whole entry.
2. `accept` the entries, then run `logic verify ID...` **once for all of them**, at the end of the work. It writes the questions to a file and
   prints one sentence. Give one fresh subagent exactly that sentence: no entry, no summary, not a fork, which has seen the answer.
3. Compare. For everything that one says and the other does not, open the lines on the default branch: the code decides, not the
   majority. Correct the entry, put what stays open under "Not confirmed", `accept` it.
4. `logic verify ID... --done`, only for questions that were answered. Tell the user in one line what the check changed.

It stays verified until its statements or cited lines change. Do not repeat it before that; `--again` is for when the user asks.
**No subagents here:** do not play the second reader yourself. Leave `[NOT VERIFIED]` and say so once; `logic verify` finds it in a later session.

## Which branch

Entries describe the default branch (`main`, `master`, ...), also while another branch is checked out. Otherwise unfinished work would be
recorded as fact.

- `logic show ID --default` prints the cited code as it is on the default branch. To read more: `git show origin/<default>:<path>`.
  Neither switches the user's branch.
- `logic accept ID` refuses text that the default branch does not have. After learning from the default branch, with its line numbers:
  `logic accept ID --default`. Line numbers follow the checked-out code by themselves when the text is the same.
- The script finds the default branch from git (the remote's HEAD, then `main`, `master`, then `init.defaultBranch`). If it cannot, it records
  nothing and says how to set it.
- Out of date against the default branch: learn that entry again, when it is needed, without asking. Not the whole store.
- Changed only by the checked-out branch: leave it until the merge. A new rule of the branch goes to the waiting list:
  `logic wait "<rule>" --at <path>:<start>-<end>`. `logic wait` alone says which ones are merged, also
  by squash or rebase. Ask the user before recording those. After a yes: read each on the default branch, record what is true there as an entry
  (`accept ID --default`), then `logic wait --drop N`. Nothing that comes from the branch goes into an entry before that.
- `logic accept ID --here` records the checked-out branch anyway, only when the user wants that.

## Terms

One group per line in `terms.md`, joined by ` = `: `- invoice = bill = 請求書`. `find` treats the words of a group as equal and
finds them inside longer Japanese or Chinese words. Put in only words that really name the same thing in this codebase, seen
in the code or on its screens. A loose synonym brings up the wrong entries.

## Closed on purpose

`closed.md` lists the marks this codebase uses, one per line, and the question the user sees, in the user's language:

```
question: Open something that is closed on purpose?

- `DISABLED-FOR-LAUNCH` — hidden until the full launch
```

Before an edit changes a line with such a mark, or one of the two lines below it, the user is asked, unless the place is in the
scope they confirmed. List only marks people wrote on purpose. Code closed without a mark needs an entry with `keep:`.

## Script

`python3 <root>/.code-logic/logic.py COMMAND` or the plugin's `scripts/logic.py`, from anywhere below the root.

| Result | Meaning | Do |
|---|---|---|
| OK | same text, same place | use the entry |
| LINES UPDATED | same text on other lines: the script corrected the numbers | nothing |
| MOVED | same text, but several identical copies | see which copy is meant, then `accept --moved` (takes the nearest) |
| CHANGED | the text is different | read the code again, correct the entry, `accept ID` |
| MISSING | the file is gone | find where it went, correct the entry, `accept ID` |
| NEW | never recorded | `accept ID` once the entry is right |

`OK` means the cited lines are unchanged. It does not prove that no other code now changes the behaviour.
Never run `accept` just to silence a warning: it records "I read this and the entry is right".
