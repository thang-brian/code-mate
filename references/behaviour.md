# When an input gets a different result

Only when a change makes an input that works today get something else: a status code, redirect, rejection, default value or
indexing rule. This finds what is inside the request and what to mention. It is not for judging whether the request is right.

## 1. Find how it is handled today

- Search for every place that reads that input, by its name, not only near the lines you will edit: clean-up and defaults,
  canonical and redirects, pagination, sitemap, links that produce it.
- For the lines that decide its result: `git blame`, or `git log -L<start>,<end>:<path>` when the last commit only reformatted them.
  Read the task or ticket named in the commit message to learn why. No task named, or it cannot be read: say the reason is unknown.
- **No usable history** (a new or imported repository, or blame stops at the first commit): the code as it runs today is the basis.
  Read the other places above, its tests and comments. If `map.md` names an older repository for this one, search its history for the
  same code (`git log -S'<text>'`, since paths and line numbers may differ).
- Report the two apart: "the code does this" (`file:line`) is a fact, "why" is unknown unless a task, comment or test says so. Never
  make up a reason. Missing history is not a reason to stop or to ask.

## 2. Write the table

One row for each value that can behave differently (missing, empty, text, negative, zero, first, last, past the last):

| Value | Today (`file:line`) | Set by (task, why) | After the change | Decided by |
|---|---|---|---|---|

"Decided by" is the words of the request, an existing rule, or "my assumption". A value the request does not name stays as it is.

## 3. Decide, then edit

- The request names the value: change it as written. No question, also when it goes against an earlier task or another place that
  reads the value differently: report that in one line.
- The request does not name it: it stays as it is. No question.
- The words are vague ("invalid", "empty"), so that only a guess tells whether the value is meant: ask once, with those rows.
  If nobody can answer, keep today's behaviour for them and report them.

## 4. Afterwards

- Expected results in tests and test steps come from the request or an existing rule. Never read them off the new code.
- Record the rule the request or the user set ([entry-format.md](${CLAUDE_PLUGIN_ROOT}/references/entry-format.md)), or `logic wait` on a
  branch, so that the next change finds it.
