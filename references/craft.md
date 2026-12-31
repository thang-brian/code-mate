# Code that is clean, not just working

For every line of code you write. The goal is the cleanest solution to maintain, not the fastest one to produce.
The request still sets the scope: these rules shape the code you were asked for and never widen it.

## Before writing

Answer in a few lines, from the code, not from memory:

1. **Does it exist already?** Search the index for functions and classes that do this or part of it: by the business words, the
   table or field it reads, the call it wraps, and synonyms. Then `search_code` or `git grep` for what the index cannot see.
   Call what exists. Say "there is none" only after that search, and name what you searched. Never rewrite your own version of a
   function that is there.
2. **Where does it belong?** In the existing class that owns this business subject. If none owns it, a new class named after the
   subject. A class is not the place just because it is loaded everywhere or because similar code went there before: do not add to a
   catch-all (`Common`, `Util`, `Helper`) or an oversized class. Leave the old code there; moving it is a separate request.
3. **What is data, rule and display?** A view or template only displays. Queries, calls and conditions go into the owning class.
4. **What goes in and comes out?** A function another page can call: explicit parameters and return value, no hidden reads of
   request, session or globals inside a rule.
5. **Which version runs?** Use the syntax it supports, and the newer form where it is clearer.

## While writing

- Names say what the thing is or does. One function does one job.
- Declare parameter, return and property types where the language and version allow.
- Return early instead of nesting. No copied blocks, no magic values, no global variables, no dead code.
- Comments say why, not what.
- Split off a function or class only when the request needs it. No layers or options for cases that do not exist yet.

## Style

The first that applies wins:

1. What the user or the project's instructions (`CLAUDE.md`, `AGENTS.md`) say.
2. What the framework needs: class names its autoloader can find, method names it calls, file locations. The project's naming
   for that framework counts as part of this.
3. **Existing file:** the style of that file: indentation, braces, naming. Do not reformat lines the request does not touch. If the
   file is mixed, follow the code around your change.
4. **New file:** the current official standard of the language, or the formatter or linter the project configures.

| Language | Standard for new files |
|---|---|
| PHP | PHP-FIG PER Coding Style (replaces PSR-12 and PSR-2), PSR-1, PSR-4 where the autoloader allows |
| Python | PEP 8, type hints |
| JavaScript, TypeScript | the project's ESLint and Prettier setup; without one, Prettier defaults and the common naming of the language |
| CSS, HTML | the project's formatter; without one, Prettier defaults |
| Any other | the style guide its own maintainers publish |

For a language or version you are not sure about, look up the current standard before writing instead of recalling it.

**One naming convention per file.** Never mix `snake_case` and `camelCase` for the same kind of name, or capitalised and
uncapitalised class names. A new name in an existing file looks like its neighbours.

## Conventions of a repository

`<root>/.code-logic/style.md` holds, per repository: running language version and where you got it, framework and its naming rules,
indentation and braces, formatter or linter, which class owns which subject, and classes not to add to. Read it before writing.
If a store exists and it is missing or incomplete, add what you found. Without a store, do not create one for this.

A declared minimum (`composer.json`, `engines`) is not the running version. Take that from the user, the instructions, a Dockerfile
or CI. If nothing says and the syntax depends on it, ask once.

## Before calling it done

Read your own diff as a reviewer would: something that exists written again, code in the wrong class or in a view, mixed naming or
indentation, a function doing two jobs, missing types, an old form where the running version has a clearer one. Run the project's
formatter, linter or `php -l` style syntax check on your files when it is available, on new files only for formatters.
Fix what your own code got wrong.
