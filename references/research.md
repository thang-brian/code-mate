# Researching code through the index

The index is [codebase-memory-mcp](https://github.com/DeusData/codebase-memory-mcp). Its tools end in
`codebase-memory-mcp__<tool>`; the prefix depends on the session (`mcp__codebase-memory-mcp__...`,
`mcp__remote-devices__codebase-memory-mcp__...`). If they are not visible, look for deferred tools before
deciding they are missing.

## Order

1. **Recorded entries** (`logic find`, `file`, `show`): already researched and tied to lines.
2. **The index**, for everything the entries do not cover: where something is, who calls it, what a function contains.
3. **`git grep` and file reads**, for what the index cannot see (last section but one), or when it returned nothing.

Do not start with `grep` because it is at hand. Load the index tools at the beginning of the work. If they were not used, say why.

## Before the first query: have a current index

1. `list_projects`: take the project whose root path is this repository. One repository is one project.
2. **Not indexed:** run `index_repository(repo_path=<absolute path>)`, then search. Do not ask first and do not skip to
   guessing. For a large repository use `async=true`, poll with `status=true`, and work with `git grep` until it is ready.
3. **Indexed: check only the files you rely on.** After the first search, `check_index_coverage(project, paths=[...])` with
   those files gives `indexed_at` and a line per file. Run `index_repository` again, then search again, when
   - `freshness` of a file is not `metadata_match`, or
   - the branch is not the checked-out one, or
   - `indexed_at` is older than the last commit, pull or checkout: `git reflog -1 --date=iso-strict --format=%gd`.
   A file marked `unusable` or `read_source_directly` is not in the graph: search it with `git grep` and read it.
   Indexing again does not help there. Do not call `index_status` for this: on a large repository it returns hundreds of
   unparsed files. Only the project of the active session is refreshed automatically.
4. Do this once per repository in a session, only for repositories the question needs.
5. The index shows the branch that was checked out when it was built. For code of another branch use `git show <branch>:<path>` and
   `git grep <text> <branch>`.

No index tools at all: do the work with `git grep` and file reads, and tell the user once that installing
codebase-memory-mcp would make this faster. Do not install it without being asked.

## Which tool

| Need | Call |
|---|---|
| Where is X handled? | `search_graph(project, query="words from the domain", limit=10)` |
| The words may differ from the code | `search_graph(project, semantic_query=["word", "synonym", ...])` |
| Exact name | `search_graph(project, name_pattern=".*Name.*")` |
| A string, column, session key, config key | `search_code(project, pattern=...)`, then `git grep` |
| Who calls it, what does it call | `trace_path(project, function_name, direction="inbound" or "outbound", depth=2)` |
| Callers of several functions at once | `query_graph(project, query='MATCH (a)-[:CALLS]->(b) WHERE b.name IN ["x", "y"] RETURN b.name, a.name, a.file_path LIMIT 200')` |
| Calls between services | `trace_path(..., mode="cross_service")`, then grep the URL or path in the other repository |
| Read one function | `get_code_snippet(project, qualified_name)` with the name exactly as search returned it |
| Shape of an unknown repository | `get_architecture(project, aspects=["overview","routes","entry_points","hotspots"])` |
| Hotspots are all vendored or minified files | the same call with `path="app"` (or `src`, ...) |
| Effect of a small change | `detect_changes(project, depth=1, limit=40)`; for a large one it lists far too much, use the query above |

Keep limits near 10 and narrow with `file_pattern` or `label` instead of paging through results.

## What the index does not prove

- **No result is not absence.** Script inside templates (limits and prices often live there), templates themselves, dynamic dispatch, magic methods, string-built names, framework routes
  and generated code can be missing from the graph. Confirm with `search_code` or `git grep` in each repository.
- **An edge is a possible call**, not proof that it runs. Read the condition around it.
- **Line numbers may be stale.** Cite only lines you opened in the current files.
- Copies, dead code and test helpers rank as high as live code. Check that something reaches it: a route, caller or job.

## Claims with "only", "always", "never", "all"

These are the claims that turn out wrong. Before stating or recording one, search **every writer and every
reader** of the field, session key, flag or function, in every repository that shares it, and open each one.
A second path that skips the check (session kept from an earlier login, admin tool, batch job, webhook, old API)
is the usual counterexample. If you did not search them all, say which part you did not check.
