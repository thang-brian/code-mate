"""Git default-branch inspection and branch-only waiting rules."""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import tempfile
import time
from typing import Dict, List, Optional, Sequence, Tuple

from .constants import BAD, NO_DEFAULT
from .models import EntryDict, WaitingRule
from .store import Store, digest, write


def lines_at(st: Store, repo: str, rev: str, path: str) -> List[str]:
    text = st.git(repo, 'show', '%s:./%s' % (rev, os.path.relpath(path, repo)))
    return [x.rstrip() for x in text.split('\n')] if text is not None else []


def has_text(lines: Sequence[str], a: int, b: int, text: str) -> bool:
    span = b - a + 1
    if span <= 0 or span > len(lines):
        return False
    return any(digest(lines[i:i + span]) == text for i in range(len(lines) - span + 1))


class DefaultBranch(Store):
    """The same entries and lock, but files are read from the default branch. Nothing is checked out."""

    def __init__(self, st: Store) -> None:
        self.dir = st.dir
        self.root = st.root
        self.lockfile = st.lockfile
        self.lock = st.lock
        self.entries = st.entries
        self.notes = st.notes
        self.terms = st.terms
        self.marks = st.marks
        self.question = st.question
        self._repos = st._repos
        self.here = st
        self._files: Dict[str, Optional[List[str]]] = {}
        self._line_hashes: Dict[str, Optional[List[str]]] = {}
        self._refs: Dict[str, Optional[str]] = {}
        self._names: Dict[str, Optional[Tuple[str, str]]] = {}
        self._tips: Dict[str, Optional[str]] = {}
        self._committed: Dict[str, List[str]] = {}

    def name(self, repo: str) -> Optional[Tuple[str, str]]:
        """(remote or '', branch) of the default branch, found from git; None when git does not tell."""
        if repo not in self._names:
            has = lambda x: self.git(repo, 'rev-parse', '-q', '--verify', x) is not None
            local = (self.git(repo, 'for-each-ref', '--format=%(refname:lstrip=2)', 'refs/heads') or '').split()
            far = (self.git(repo, 'for-each-ref', '--format=%(refname:lstrip=2)', 'refs/remotes') or '').split()
            remotes = sorted(set(x.split('/')[0] for x in far), key=lambda x: (x != 'origin', x))
            found: Optional[Tuple[str, str]] = None
            for m in remotes:
                head = (self.git(repo, 'symbolic-ref', '-q', 'refs/remotes/%s/HEAD' % m) or '').strip()
                if head and has(head):
                    found = m, head.split('/', 3)[3]
                    break
            usual = ['main', 'master', (self.git(repo, 'config', '--get', 'init.defaultBranch') or '').strip()]
            found = found or next(((m, x) for m in remotes for x in usual if x and '%s/%s' % (m, x) in far), None)
            found = found or next((('', x) for x in usual if x in local), None)
            if not found and not remotes and len(local) < 2:  # nothing else it could be
                found = '', (local or [(self.git(repo, 'branch', '--show-current') or '').strip()])[0]
            self._names[repo] = found if found and found[1] else None
        return self._names[repo]

    def tip(self, repo: str) -> Optional[str]:
        """Ref with the newest code of the default branch: the local branch when it has merges that are not pushed yet."""
        if repo not in self._tips:
            remote, branch = self.name(repo) or ('', '')
            ref = '%s/%s' % (remote, branch) if remote else branch
            if remote:
                ids = [
                    (self.git(repo, 'rev-parse', '-q', '--verify', x) or '').strip()
                    for x in ('refs/heads/' + branch, ref)
                ]
                if ids[0] and ids[0] != ids[1] and self.git(repo, 'merge-base', '--is-ancestor', ids[1], ids[0]) is not None:
                    ref = branch
            self._tips[repo] = ref or None
        return self._tips[repo]

    def ref(self, repo: str) -> Optional[str]:
        """Where to read the default branch, or None when it is checked out or unknown (see `aside`)."""
        if repo not in self._refs:
            name = self.name(repo)
            now = (self.git(repo, 'branch', '--show-current') or '').strip()
            self._refs[repo] = self.tip(repo) if name and now != name[1] else None
        return self._refs[repo]

    def unknown(self, path: str) -> bool:
        repo = self.repo(path)
        return bool(repo) and not self.name(repo)

    def aside(self, path: str) -> bool:
        """The checked-out code is not the default branch, or nobody can tell: it must not become an entry."""
        return bool(self.ref_of(path)) or self.unknown(path)

    def committed(self, path: str) -> List[str]:
        """Lines on the default branch as committed, also while it is checked out with other edits."""
        if path not in self._committed:
            repo = self.repo(path)
            t = self.tip(repo) if repo else None
            self._committed[path] = lines_at(self, repo, t, path) if repo and t else []
        return self._committed[path]

    def ref_of(self, path: str) -> Optional[str]:
        repo = self.repo(path)
        return self.ref(repo) if repo else None

    def read(self, path: str) -> Optional[List[str]]:
        ref = self.ref_of(path)
        if not ref:
            return self.here.read(path)
        if path not in self._files:
            repo = self.repo(path)
            text = self.git(repo, 'show', '%s:./%s' % (ref, os.path.relpath(path, repo))) if repo else None
            self._files[path] = None if text is None else [x.rstrip() for x in text.split('\n')]
        return self._files[path]

    def standing(self, e: EntryDict, path: Optional[str] = None) -> str:
        """'old': the default branch no longer matches the entry; 'branch': only the checked-out branch differs;
        'edit': the default branch is checked out and its code differs; 'ok'."""
        src = [s for s in e['src'] if path in (None, s[0])]
        if any(self.state(e['id'], s)[0] in BAD for s in src):
            return 'old' if any(self.ref_of(s[0]) for s in src) else 'branch' if any(self.unknown(s[0]) for s in src) else 'edit'
        return 'branch' if any(self.here.state(e['id'], s)[0] in BAD for s in src) else 'ok'


WAITING = re.compile(r'^- `(.+):(\d+)-(\d+)` on (\S+) \((\w+), (\w+)\): (.+)$')


def landed(st: Store, main: DefaultBranch, row: Tuple[str, int, int, str, str, str]) -> str:
    """'' = still only on its branch, else why the rule can be looked at. Merge, squash and rebase, wherever they were made."""
    f, a, b, branch, commit, text = row
    r = st.repo(f)
    ref = main.tip(r) if r else None
    if not ref or not r:
        return ''
    now = main.committed(f)
    if has_text(now, a, b, text):
        return 'MERGED'
    tip = (st.git(r, 'rev-parse', '-q', '--verify', 'refs/heads/' + branch) or '').strip()
    if not tip:
        return 'BRANCH IS GONE, text not on the default branch: check'
    there = lines_at(st, r, tip, f)
    if not has_text(there, a, b, text):
        if tip.startswith(commit):
            return ''  # not committed yet
        if (st.git(r, 'branch', '--show-current') or '').strip() == branch and has_text(st.read(f) or [], a, b, text):
            return ''  # the branch moved on, this part is still not committed
    if st.git(r, 'merge-base', '--is-ancestor', tip, ref) is not None:
        return 'BRANCH MERGED, text differs: check'
    # Squash or rebase: the commits are others, but every line the branch added to this file has arrived.
    base = (st.git(r, 'merge-base', tip, ref) or '').strip()
    diff = st.git(r, 'diff', '-U0', base, tip, '--', os.path.relpath(f, r)) if base else None
    new = set(x[1:].strip() for x in (diff or '').split('\n') if x.startswith('+') and not x.startswith('+++')) - {''}
    if new and new <= set(x.strip() for x in now) and new - set(x.strip() for x in lines_at(st, r, base, f)):
        return 'BRANCH MERGED (squash or rebase), text differs: check'
    return ''


def waiting(st: Store, fetch: bool = False) -> List[WaitingRule]:
    """[{line, rule, where, branch, now, note}] now: '' = still waiting, else why it can be looked at."""
    path = os.path.join(st.dir, 'waiting.md')
    out: List[WaitingRule] = []
    if not os.path.exists(path):
        return out
    main = DefaultBranch(st)
    with open(path, encoding='utf-8') as f:
        rows = [m for m in (WAITING.match(x.rstrip()) for x in f) if m]
    if fetch:
        for r in sorted(set(x for x in (st.repo(m.group(1)) for m in rows) if x)):
            fetch_default(st, r, main.name(r))
    for m in rows:
        f, a, b, branch = m.group(1), int(m.group(2)), int(m.group(3)), m.group(4)
        now = landed(st, main, (f, a, b, branch, m.group(5), m.group(6)))
        repo = st.repo(f)
        out.append({
            'line': m.group(0),
            'rule': m.group(7),
            'where': '%s:%d-%d' % (f, a, b),
            'branch': branch,
            'now': now,
            'note': NO_DEFAULT % repo if (main.unknown(f) and repo) else '',
        })
    return out


def fetch_default(st: Store, repo: str, name: Optional[Tuple[str, str]]) -> None:
    """A merge made on a website is only visible after a fetch. At most once an hour, never asks for a password, failure is silent."""
    if not name or not name[0]:
        return
    full = os.path.realpath(os.path.join(st.root, repo))
    stamp = os.path.join(tempfile.gettempdir(), 'code-mate-%s.fetch' % hashlib.sha256(full.encode()).hexdigest()[:16])
    try:
        if os.path.exists(stamp) and time.time() - os.path.getmtime(stamp) < 3600:
            return
        write(stamp, '')
        subprocess.run(
            ['git', '-c', 'gc.auto=0', '-c', 'maintenance.auto=false', '-C', full, 'fetch', '--quiet', '--no-tags', '--no-recurse-submodules', name[0], name[1]],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
            env=dict(os.environ, GIT_TERMINAL_PROMPT='0'),
            start_new_session=True,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass


def remind(rows: Sequence[WaitingRule]) -> None:
    ready = sum(1 for x in rows if x['now'])
    if ready:
        print(
            'WAITING LIST: %d of %d rules seem to be merged now (`wait` lists them). Finish the task first, then ask the user ONCE in this conversation '
            'whether to record them. Record none of them before a yes.' % (ready, len(rows))
        )
