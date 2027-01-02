"""CLI router with lazy imports so hooks and lightweight commands start fast."""
from __future__ import annotations

import os
import subprocess
import sys
from typing import Callable, Dict, Optional, Sequence

from .constants import STORE

USAGE = """code-mate: keep what was learned about a codebase tied to exact source lines.

Knowledge lives next to the code, in <root>/.code-logic/ (found by walking up from
the current directory, or set CODE_LOGIC_DIR). Python 3.8+, standard library only.
Never changes source code; init and accept write only inside .code-logic/.

  init [DIR]                   create DIR/.code-logic (default: here), or refresh its copy of this script
  list [--partial]             every entry, grouped by file (--partial: only the ones not traced end to end)
  find WORDS... [--read]       entries and notes containing the words (--read: print the best ones in full, with the cited
                               code, so that no file has to be opened again; accents ignored; words listed as
                               equal in terms.md, one group per line: `- invoice = bill = 請求書`, find each other)
  show ID... [--default]       print entries and check their sources (--default: also print the cited code as it is on the
                               default branch, without switching branches)
  file PATH[:LINE]...          entries that cite this file (and line)
  check [ID|PATH-PREFIX...]    are the cited lines still the ones that were read?
  health                       summary of store health: entry states, partial/unverified counts, waiting rules, config files
  diff [REPO...] [--base REF]  changed files in git -> entries to re-read
  accept ID... [--default | --here] | --moved
                               record sources after reading them. Entries describe the default branch: on another branch,
                               text that the default branch does not have is refused. --default: the line numbers are those of
                               the default branch; --here: record this branch anyway; --moved: when a shifted text has several
                               copies, take the nearest
  verify [ID...] [--again]     write the questions of entries with a `verify:` line to a file for a second reader, without the
                               recorded answers. Without IDs: those not verified yet; --again: also those that are
  verify ID... --done          the second reader answered, and every difference was settled in the code
  wait [RULE --at PATH:START-END | --drop N...]
                               rules that exist only on this branch: keep one in waiting.md until its code is on the default
                               branch; without arguments: list them, and say which are merged (also by squash or rebase)
  closed [WORDS...]            places closed on purpose (marks listed in closed.md, entries with a `keep:` line)
  scope [REQUEST --open PATH:LINE|ID ... --files PATH ...] [--session ID]
                               what the current request may open and edit; without arguments: show it
  review [REPO...] [--base REF] [--session ID] [--risk] [--part N] [--all]
                               everything to look at in the changed code: opened places, files outside the scope,
                               shared code, entries to re-read, and leads for a security check. Also writes the diff
                               to a temporary file. A large change gives a plan in parts first: then --part N for one
  handoff [--note TEXT | --clear]
                               read, append a note to, or clear the auto-saved session handoff for this repo/branch (stored in /tmp)
  secrets [PATH...] [--all]    scan files locally for hardcoded secrets (dummy/env values filtered, raw values redacted as <REDACTED:len=N>)
  context [PROMPT...] [--session ID]
                               load compact context (branch, handoff, matching terms, top rules, closed warnings; works without .code-logic/)
  doctor                       check python, git, entrypoint, codebase-memory-mcp, nested stores, and .code-logic/logic.py version

A text that only shifted to other lines is found again and its line numbers are corrected by
show, file, check and diff: nobody has to re-read it.
"""


def _load_store_cmd(name: str) -> Optional[Callable]:
    if name in ('list', 'find', 'show', 'file', 'check', 'health', 'diff', 'accept', 'verify', 'wait'):
        from . import commands
        return getattr(commands, 'cmd_' + name)
    if name in ('closed', 'scope'):
        from . import scope
        return getattr(scope, 'cmd_' + name)
    if name == 'review':
        from . import review
        return review.cmd_review
    return None


def main(argv: Optional[Sequence[str]] = None) -> int:
    raw = list(argv) if argv is not None else sys.argv[1:]
    name, args = (raw[0] if raw else ''), raw[1:]
    if name == 'hook':
        from .hooks import cmd_hook
        return cmd_hook(args)
    if name == 'init':
        from .commands import cmd_init
        return cmd_init(args)
    if name == 'handoff':
        from .handoff import cmd_handoff
        return cmd_handoff(os.getcwd(), args)
    if name == 'secrets':
        from .secrets import cmd_secrets
        return cmd_secrets(os.getcwd(), args)
    if name == 'context':
        from .context import cmd_context
        return cmd_context(os.getcwd(), args)
    if name == 'doctor':
        from .doctor import cmd_doctor
        return cmd_doctor(os.getcwd(), args)
    handler = _load_store_cmd(name)
    if handler is None or (name in ('find', 'show', 'file', 'accept') and not args):
        print(USAGE)
        return 2
    from .store import Store, child_stores, find_store
    d = find_store(os.getcwd())
    if name == 'review' and not d:  # works without a store too: git and the security leads need none
        top = subprocess.run(['git', 'rev-parse', '--show-toplevel'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout.decode().strip()
        if top:
            return handler(Store(os.path.join(top, STORE)), args)
    if not d or not os.path.isdir(os.path.join(d, 'entries')):
        kids = child_stores(os.getcwd())
        if kids:
            print('No %s folder here or above, but found stores in subfolders: %s. Run from inside a subfolder or set CODE_LOGIC_DIR (do not run init here unless you intend to merge them).' % (STORE, ', '.join(kids)))
        else:
            print('No %s folder here or above. Nothing has been learned about this codebase yet: use the `learn` (`code-mate:learn`) skill.' % STORE)
        if name == 'find':
            from .commands import next_calls
            next_calls([a for a in args if a != '--read'])
        return 3
    return handler(Store(d), args)
