# The store and its entries

```
<root>/.code-logic/        root = the repository, or a folder that holds several related repositories
  entries/<domain>.md      what was learned
  terms.md                 words that mean the same, so any of them finds the entry
  map.md                   domains, their order, and what is not learned yet
  style.md                 running version, standards and when checked, conventions, which class owns what (references/craft.md)
  closed.md                marks that show a place is closed on purpose
  waiting.md               rules that exist only on a branch, until it is merged (written by the script)
  lock.json                hashes of the cited lines (written by the script, no source text inside)
  logic.py                 copy of the script, so it also works without the plugin
```

It belongs to the codebase, not to the plugin. Whether to commit it is the user's choice.
To keep a client repository completely clean (even without editing `.gitignore`), either add `.code-logic/` to `.git/info/exclude`, place `.code-logic/` in the parent folder, or point `CODE_LOGIC_DIR` to a directory outside the repo.

When a repository was started again without its history, `map.md` can say where the older one is, one line each:
`history: <repository> continues <path of the older repository>`. Add it when the user names that repository.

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
