"""Store management, entry parsing, lock.json tracking, and line-hash caching."""
from __future__ import annotations

import collections
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import unicodedata
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .constants import BAD, CJK, HEAD, KEEP, PARTIAL, SRC, STORE, VERIFY
from .models import EntryDict, SourceSpan


def script_dir() -> str:
    """Directory of the running script (works for both scripts/logic.py and zipapp .code-logic/logic.py)."""
    argv0 = sys.argv[0] if sys.argv and sys.argv[0] else __file__
    return os.path.dirname(os.path.abspath(argv0))


def find_store(start: str) -> Optional[str]:
    env = os.environ.get('CODE_LOGIC_DIR')
    if env:
        env = os.path.abspath(os.path.expanduser(env))
        return env if os.path.basename(env) == STORE else os.path.join(env, STORE)
    here = script_dir()
    d = os.path.abspath(start)
    while True:
        if os.path.isdir(os.path.join(d, STORE, 'entries')):
            return os.path.join(d, STORE)
        up = os.path.dirname(d)
        if up == d:
            break
        d = up
    return here if os.path.basename(here) == STORE else None


def child_stores(root: str) -> List[str]:
    out: List[str] = []
    try:
        for entry in sorted(os.listdir(root)):
            if entry.startswith('.'):
                continue
            if os.path.isdir(os.path.join(root, entry, STORE, 'entries')):
                out.append(os.path.join(entry, STORE))
    except OSError:
        pass
    return out


def plain(s: str) -> str:
    s = unicodedata.normalize('NFD', s.lower()).replace('đ', 'd')
    return ''.join(c for c in s if unicodedata.category(c) != 'Mn')


def digest(lines: Sequence[str]) -> str:
    return hashlib.sha256('\n'.join(lines).encode('utf-8', 'replace')).hexdigest()[:20]


def write(path: str, text: str) -> None:
    tmp = '%s.%d.tmp' % (path, os.getpid())
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(text)
    os.replace(tmp, path)


class Store:
    def __init__(self, path: str) -> None:
        self.dir = path
        self.root = os.path.dirname(path)
        self.lockfile = os.path.join(path, 'lock.json')
        self.lock: Dict[str, Any] = {'repos': {}, 'sources': {}}
        if os.path.exists(self.lockfile):
            with open(self.lockfile, encoding='utf-8') as f:
                self.lock = json.load(f)
        self._files: Dict[str, Optional[List[str]]] = {}
        self._line_hashes: Dict[str, Optional[List[str]]] = {}
        self._repos: Dict[str, Optional[str]] = {}
        self.entries: List[EntryDict] = []
        self.notes: List[Tuple[str, int, str]] = []
        self.terms: List[List[str]] = []
        self.marks: List[Tuple[str, str]] = []
        self.question: str = 'Open something that is closed on purpose?'
        self.load()

    def load(self) -> None:
        self.entries, self.notes, self.terms = [], [], []
        self.marks, self.question = [], 'Open something that is closed on purpose?'
        closed = os.path.join(self.dir, 'closed.md')
        if os.path.exists(closed):
            with open(closed, encoding='utf-8') as f:
                for line in f:
                    m = re.match(r'^\s*[-*] `([^`]+)`\s*(?:[—:-]+\s*)?(.*)$', line)
                    q = re.match(r'^question:\s*(.+)$', line, re.I)
                    if m:
                        self.marks.append((m.group(1), m.group(2).strip()))
                    elif q:
                        self.question = q.group(1).strip()
        names = os.path.join(self.dir, 'terms.md')
        if os.path.exists(names):
            with open(names, encoding='utf-8') as f:
                for line in f:
                    if re.match(r'^\s*[-*] .+ = ', line):
                        self.terms.append([plain(x.strip(' `\n')) for x in line.lstrip(' -*').split(' = ') if x.strip(' `\n')])
        base = os.path.join(self.dir, 'entries')
        for name in sorted(os.listdir(base)) if os.path.isdir(base) else []:
            if not name.endswith('.md'):
                continue
            cur: Optional[EntryDict] = None
            with open(os.path.join(base, name), encoding='utf-8') as f:
                lines = f.read().split('\n')
            for n, line in enumerate(lines, 1):
                m = HEAD.match(line)
                if m:
                    cur = {
                        'id': m.group(1),
                        'title': m.group(2),
                        'ref': name,
                        'lines': [line],
                        'src': [],
                        'partial': False,
                        'keep': '',
                        'verify': '',
                    }
                    self.entries.append(cur)
                    continue
                if re.match(r'^#{1,3} ', line):
                    cur = None
                if cur is None:
                    if line.strip():
                        self.notes.append((name, n, line))
                    continue
                cur['lines'].append(line)
                cur['partial'] = cur['partial'] or bool(PARTIAL.match(line))
                k = KEEP.match(line)
                if k:
                    cur['keep'] = k.group(1).strip()
                v = VERIFY.match(line)
                if v:
                    cur['verify'] = v.group(1).strip()
                s = SRC.match(line)
                if s:
                    cur['src'].append((s.group(1), int(s.group(2)), int(s.group(3))))
        counts = collections.Counter(e['id'] for e in self.entries)
        dup = sorted(eid for eid, cnt in counts.items() if cnt > 1)
        if dup:
            sys.exit('ERROR: duplicate IDs: ' + ', '.join(dup))
        verified_map = self.lock.get('verified', {})
        for e in self.entries:
            e['verified'] = bool(e['verify']) and verified_map.get(e['id'], {}).get('mark') == self.mark(e)

    def mark(self, e: EntryDict) -> str:
        """What a verification covers: the statements and the recorded code, not line numbers, `keep:` or `confidence:`."""
        text = [' '.join(x.split()) for x in e['lines'] if x.strip() and not SRC.match(x) and not KEEP.match(x) and not PARTIAL.match(x)]
        return digest(text + sorted(set(self.lock['sources'].get(self.key(e['id'], s), {}).get('hash', '') for s in e['src'])))

    def read(self, path: str) -> Optional[List[str]]:
        if path not in self._files:
            full = os.path.join(self.root, path)
            self._files[path] = None
            if os.path.isfile(full):
                with open(full, encoding='utf-8', errors='replace', newline='') as f:
                    self._files[path] = [x.rstrip() for x in f.read().split('\n')]
        return self._files[path]

    def line_hashes(self, path: str) -> Optional[List[str]]:
        """Cached per-line digests for a file, keyed by the store's own read() view."""
        if path not in self._line_hashes:
            lines = self.read(path)
            self._line_hashes[path] = None if lines is None else [digest([line]) for line in lines]
        return self._line_hashes[path]

    def repo(self, path: str) -> Optional[str]:
        """Git repository that holds a source, relative to the root ('.' when the root is the repository)."""
        d = os.path.dirname(os.path.join(self.root, path))
        if d not in self._repos:
            cur, found = d, None
            while True:
                if os.path.exists(os.path.join(cur, '.git')):
                    found = os.path.relpath(cur, self.root)
                    break
                up = os.path.dirname(cur)
                if up == cur:
                    break
                cur = up
            self._repos[d] = found
        return self._repos[d]

    def git(self, repo: str, *args: str) -> Optional[str]:
        try:
            p = subprocess.run(
                ['git', '-c', 'core.fsmonitor=false', '-c', 'core.quotepath=false', '-C', os.path.join(self.root, repo)] + list(args),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=90,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        return p.stdout.decode('utf-8', 'replace') if p.returncode == 0 else None

    @staticmethod
    def key(eid: str, src: SourceSpan) -> str:
        return '%s|%s:%d-%d' % ((eid,) + src[:3])

    def state(self, eid: str, src: SourceSpan) -> Tuple[str, str, Optional[int], bool]:
        """-> (code, explanation, new first line or None, is that place certain)"""
        path, a, b = src
        lines = self.read(path)
        if lines is None:
            return 'MISSING', 'file not found', None, False
        rec = self.lock['sources'].get(self.key(eid, src))
        if not rec:
            return 'NEW', 'not recorded yet: read it, then accept %s' % eid, None, False
        if digest(lines[a - 1:b]) == rec['hash']:
            return 'OK', '', None, True
        lhashes = self.line_hashes(path) or []
        first_hash = rec['first']
        starts = [i for i, h in enumerate(lhashes) if h == first_hash]
        same = [i + 1 for i in starts if digest(lines[i:i + b - a + 1]) == rec['hash']]
        if same:
            new = min(same, key=lambda x: abs(x - a))
            why = 'same text, now %d-%d' % (new, new + b - a)
            if len(same) > 1:
                why += ' (%d identical copies: check which one is meant, then accept --moved)' % len(same)
            return 'MOVED', why, new, len(same) == 1
        if starts and not rec.get('weak'):
            return 'CHANGED', 'text changed, re-read around line %d' % (min(starts, key=lambda x: abs(x + 1 - a)) + 1), None, False
        return 'CHANGED', 'text changed, first line is gone: search for the symbol', None, False

    def put(self, eid: str, path: str, a: int, b: int) -> None:
        lines = self.read(path)
        assert lines is not None
        first = lines[a - 1]
        rec: Dict[str, Any] = {'hash': digest(lines[a - 1:b]), 'first': digest([first])}
        if not re.search(r'\w{3}', first):
            rec['weak'] = True
        self.lock['sources'][self.key(eid, (path, a, b))] = rec

    def _replace_source_in_text(self, text: str, eid: str, s: SourceSpan, new: int) -> str:
        path, a, b = s
        start = re.search(r'^### %s · ' % re.escape(eid), text, re.M).start()  # type: ignore[union-attr]
        m = re.compile(r'^#{1,3} ', re.M).search(text, start + 4)
        stop = m.start() if m else len(text)
        body = text[start:stop].replace('`%s:%d-%d`' % s, '`%s:%d-%d`' % (path, new, new + b - a))
        return text[:start] + body + text[stop:]

    def shift(self, e: EntryDict, s: SourceSpan, new: int) -> None:
        """Correct the line numbers of one source inside its own entry."""
        path, a, b = s
        rp = os.path.join(self.dir, 'entries', e['ref'])
        with open(rp, encoding='utf-8') as f:
            t = f.read()
        write(rp, self._replace_source_in_text(t, e['id'], s, new))
        self.put(e['id'], path, new, new + b - a)

    def follow(self, entries: Sequence[EntryDict]) -> List[str]:
        """Correct the line numbers of texts that only shifted and have one possible place (batched per entry file)."""
        done: List[str] = []
        pending_by_ref: Dict[str, List[Tuple[EntryDict, SourceSpan, int]]] = {}
        try:
            for e in entries:
                for s in e['src']:
                    code, _, new, sure = self.state(e['id'], s)
                    if code == 'MOVED' and sure and new is not None:
                        pending_by_ref.setdefault(e['ref'], []).append((e, s, new))
            for ref, items in pending_by_ref.items():
                rp = os.path.join(self.dir, 'entries', ref)
                with open(rp, encoding='utf-8') as f:
                    text = f.read()
                for e, s, new in items:
                    text = self._replace_source_in_text(text, e['id'], s, new)
                write(rp, text)
                for e, s, new in items:
                    path, a, b = s
                    self.put(e['id'], path, new, new + b - a)
                    done.append('%s %s:%d-%d -> %d-%d' % ((e['id'],) + s + (new, new + b - a)))
            if done:
                self.load()
                self.save()
        except OSError:  # read-only store: reported as MOVED instead
            self.load()
        return done

    def save(self) -> None:
        valid = set(self.key(e['id'], s) for e in self.entries for s in e['src'])
        self.lock['sources'] = dict((k, v) for k, v in self.lock['sources'].items() if k in valid)
        if 'verified' in self.lock:
            ids = set(e['id'] for e in self.entries)
            self.lock['verified'] = dict((k, v) for k, v in self.lock['verified'].items() if k in ids)
        write(self.lockfile, json.dumps(self.lock, ensure_ascii=False, indent=1, sort_keys=True) + '\n')

    def bad(self, e: EntryDict) -> bool:
        return any(self.state(e['id'], s)[0] in BAD for s in e['src'])

    def report(self, e: EntryDict, everything: bool = False) -> None:
        for s in e['src']:
            st, why = self.state(e['id'], s)[:2]
            if everything or st != 'OK':
                print(('  [%s] %s:%d-%d %s' % ((st,) + s + (why,))).rstrip())
        if not e['src']:
            print('  [NO SOURCE] nothing ties this entry to code: treat it as unconfirmed')

    def branch_notes(self, repos: Sequence[Optional[str]]) -> None:
        for r in sorted(x for x in repos if x):
            rec = self.lock['repos'].get(r)
            now = (self.git(r, 'rev-parse', '--abbrev-ref', 'HEAD') or '').strip()
            if rec and now and now != rec['branch'].split('/', 1)[-1] and now != rec['branch']:
                print('NOTE %s: now on branch %s, entries were read on %s' % (r, now, rec['branch']))

    def rel(self, p: str, cwd: Optional[str] = None) -> str:
        p = os.path.expanduser(p)
        if not os.path.isabs(p):
            base = cwd if cwd is not None else os.getcwd()
            joined = os.path.join(base, p)
            if not os.path.exists(joined):  # not below cwd: take it as relative to the root
                return os.path.normpath(p)
            p = os.path.abspath(joined)
        return os.path.relpath(os.path.realpath(p), os.path.realpath(self.root))


def tags(e: EntryDict) -> str:
    return (' [PARTIAL]' if e['partial'] else '') + (
        ' [VERIFIED]' if e.get('verified') else ' [NOT VERIFIED]' if e['verify'] else ''
    )


def label(e: EntryDict) -> str:
    return '%s · %s (%s)%s' % (e['id'], e['title'], e['ref'], tags(e))


def pick(st: Store, args: Sequence[str]) -> List[EntryDict]:
    by = dict((e['id'], e) for e in st.entries)
    miss = [a for a in args if a.upper() not in by]
    if miss:
        sys.exit('No such ID: ' + ', '.join(miss))
    return [by[a.upper()] for a in args]


def wanted(st: Store, query: str) -> List[List[str]]:
    """The query as a list of alternatives: every part must be matched by one of its equal terms."""
    out: List[List[str]] = []
    rest = plain(query)
    terms = sorted(((x, g) for g in st.terms for x in g), key=lambda p: -len(p[0]))
    for x, g in terms:
        # A term from a script without spaces may sit inside a longer word; any other must be a whole word.
        edge = '' if re.search('[%s]' % CJK, x) else r'\b'
        new = re.sub(edge + re.escape(x) + edge, ' ', rest)
        if new != rest:
            rest = new
            if g not in out:
                out.append(g)
    # Lone hiragana left between Japanese terms are particles and endings.
    return out + [[w] for w in rest.split() if not (out and re.match('^[\u3040-\u309f]+$', w))]


RankedEntry = Tuple[int, bool, float, str, EntryDict]


def rank_entries(
    st: Store,
    query: str,
    extra_texts: Sequence[str] = (),
) -> Tuple[List[List[str]], List[RankedEntry], List[RankedEntry]]:
    """Rank entries using corpus-driven zero-DF filtering, IDF weighting, and bigram bonus.

    Returns (active_words, full_matches, all_rows) where active_words are query groups
    occurring at least once in entries, notes, or extra_texts (e.g. waiting rules).
    """
    words = wanted(st, query)
    if not words:
        return [], [], []
    entry_texts = [(e, plain(e['title'] + ' ' + e['id']), plain('\n'.join(e['lines']))) for e in st.entries]
    note_texts = [plain(n[2]) for n in st.notes]
    extra_plain = [plain(t) for t in extra_texts]

    entry_df: List[int] = []
    corpus_df: List[int] = []
    for g in words:
        edf = sum(1 for _, _, text in entry_texts if any(w in text for w in g))
        ndf = sum(1 for nt in note_texts if any(w in nt for w in g))
        xdf = sum(1 for xt in extra_plain if any(w in xt for w in g))
        entry_df.append(edf)
        corpus_df.append(edf + ndf + xdf)

    active_words = [g for idx, g in enumerate(words) if corpus_df[idx] > 0]
    entry_active = [(idx, g, entry_df[idx]) for idx, g in enumerate(words) if entry_df[idx] > 0]
    if not entry_active:
        return active_words, [], []

    n_docs = max(len(st.entries), 1)
    toks = plain(query).split()
    bigrams = ['%s %s' % (toks[i], toks[i + 1]) for i in range(len(toks) - 1)]
    rows: List[RankedEntry] = []
    for e, title, text in entry_texts:
        got = [(idx, g, df_val) for idx, g, df_val in entry_active if any(w in text for w in g)]
        if not got:
            continue
        idf_score = sum(
            (math.log((n_docs + 1.0) / (df_val + 1.0)) + 1.0)
            * max(10.0 * (w in title) + min(text.count(w), 5) for w in g)
            for _, g, df_val in got
        )
        bigram_bonus = sum((8.0 if bg in title else 3.0) for bg in bigrams if bg in text)
        rows.append((-len(got), e['partial'], -(idf_score + bigram_bonus), e['id'], e))
    rows.sort(key=lambda r: r[:4])
    full = [r for r in rows if -r[0] == len(entry_active)]
    return active_words, full, rows


def followed(st: Store, entries: Sequence[EntryDict]) -> None:
    for x in st.follow(entries):
        print('LINES UPDATED ' + x)


def here_repos(st: Store, args: Sequence[str]) -> List[str]:
    if args:
        return [st.rel(a).rstrip('/') for a in args]
    r = st.repo(os.path.relpath(os.path.join(os.getcwd(), 'x'), st.root))
    if r and not r.startswith('..'):
        return [r]
    return sorted(set(x for x in (st.repo(s[0]) for e in st.entries for s in e['src']) if x))


def take(args: List[str], name: str) -> List[str]:
    """Values after an option, up to the next option."""
    if name not in args:
        return []
    i = args.index(name)
    j = next((k for k in range(i + 1, len(args)) if args[k].startswith('--')), len(args))
    vals = args[i + 1:j]
    del args[i:j]
    return vals
