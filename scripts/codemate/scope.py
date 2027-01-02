"""Closed-place guards and per-request scope management."""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from typing import List, Optional, Sequence, Tuple

from .constants import STORE
from .models import ClosedPlace, ScopeDict
from .store import Store, here_repos, plain, take, wanted, write

DEFINES = re.compile(
    r"\b(?:function|def|func|fn|class|trait|interface)\s+(?:\([^)]+\)\s*)?&?(\w+)"
    r"|\bdefine\(\s*['\"](\w+)"
    r"|^\s*(?:export\s+)?(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s*)?(?:\([^)]*\)|[A-Za-z_]\w*)\s*=>"
    r"|^\s{0,4}(?:export\s+)?(?:const|let|var)\s+(\w+)\s*="
    r"|\b(\w+)\s*[:=]\s*(?:async\s+)?function\b"
    r"|^\s*(?:const|static)\s+(\w+)\s*="
)
METHOD_DEF = re.compile(
    r"^\s*(?:(?:public|private|protected|internal|static|async|override|final|abstract|virtual|readonly|export)\s+)*"
    r"(?:[\w<>\[\]?|]+\s+)?([A-Za-z_]\w*)\s*\([^;]*\)\s*(?::\s*[\w<>\[\]|?,\s]+)?\s*\{"
)
CONTROL_WORDS = frozenset({
    'if', 'for', 'foreach', 'while', 'switch', 'catch', 'return', 'else', 'try',
    'match', 'synchronized', 'using', 'lock', 'with', 'when', 'do',
})
KEYED = re.compile(r"^\s*['\"]?([A-Za-z_][\w.-]+)['\"]?\s*(?:=>|:|=)\s")
CONFIG = re.compile(r'(^|/)(config|settings?|conf)(/|\.|_)', re.I)
UNSHARED = (
    '__construct', '__init__', 'constructor', 'index', 'main', 'before', 'after',
    'setUp', 'render', 'handle', 'boot', 'register',
)


def scope_file(st: Store, session: Optional[str]) -> str:
    name = re.sub(r'\W', '', session or '')
    if not name or name == 'CLAUDE_SESSION_ID':
        name = 'default' + hashlib.sha256(os.path.realpath(st.dir).encode()).hexdigest()[:12]
    return os.path.join(tempfile.gettempdir(), 'code-mate-%s.scope' % name[:64])


def load_scope(st: Store, session: Optional[str]) -> Optional[ScopeDict]:
    for f in (scope_file(st, session), scope_file(st, '')):
        if os.path.exists(f) and time.time() - os.path.getmtime(f) < 12 * 3600:
            with open(f, encoding='utf-8') as fh:
                return json.load(fh)
    return None


def mark_of(st: Store, line: str) -> Optional[Tuple[str, str]]:
    return next((m for m in st.marks if m[0] in line), None)


def place(st: Store, path: str, lines: Sequence[str], i: int) -> ClosedPlace:
    near = [x.strip() for x in lines[i + 1:i + 5] if x.strip()][:2]
    return {
        'file': path,
        'line': i + 1,
        'text': lines[i].strip(),
        'near': near,
        'why': (mark_of(st, lines[i]) or ('', ''))[1],
    }


def opened(st: Store, path: str, before: str, after: str) -> List[ClosedPlace]:
    """Places closed on purpose whose own line, or one of the two lines below it, differs after the change."""
    has_keep = any(e['keep'] and any(s[0] == path for s in e['src']) for e in st.entries)
    if not st.marks and not has_keep:
        return []
    old, new = before.split('\n'), after.split('\n')
    if old == new:
        return []
    gone = set()
    for tag, a, b, _, _ in difflib.SequenceMatcher(None, [x.strip() for x in old], [x.strip() for x in new], autojunk=False).get_opcodes():
        if tag in ('replace', 'delete'):
            gone.update(range(a, b))
    ends = re.compile(r'\bend(if|foreach|for|while)?\b.*', re.I)
    out: List[ClosedPlace] = [
        place(st, path, old, i)
        for i, line in enumerate(old)
        if mark_of(st, line)
        and not ends.match(line.strip().lstrip('<?php ').strip())
        and (
            i in gone
            or (i + 1 in gone and i + 1 < len(old) and not mark_of(st, old[i + 1]))
            or (i + 2 in gone and not any(mark_of(st, x) for x in old[i + 1:i + 3]))
        )
    ]
    for e in st.entries:
        for s in e['src'] if e['keep'] else []:
            if s[0] == path:
                a = st.state(e['id'], s)[2] or s[1]
                if any(a - 1 <= i <= a - 1 + s[2] - s[1] for i in gone):
                    out.append({
                        'file': path,
                        'line': a,
                        'text': '%s · %s' % (e['id'], e['title']),
                        'near': [],
                        'why': e['keep'],
                        'id': e['id'],
                    })
    return out


def allowed(scope: Optional[ScopeDict], p: ClosedPlace) -> bool:
    for x in (scope or {}).get('open', []):
        if p.get('id') and x.get('id') == p['id']:
            return True
        if not p.get('id') and x['file'] == p['file'] and x['text'] == p['text'] and (not x['near'] or set(x['near']) & set(p['near'])):
            return True
    return False


def tell(p: ClosedPlace) -> str:
    return '%s:%d  %s' % (p['file'], p['line'], p['text'][:160]) + (' (%s)' % p['why'] if p['why'] else '')


def all_closed(st: Store, repos: Sequence[str]) -> Tuple[List[ClosedPlace], List[str]]:
    out: List[ClosedPlace] = []
    failed: List[str] = []
    for r in repos if st.marks else []:
        args = ['grep', '-nIF'] + [y for m in st.marks for y in ('-e', m[0])] + ['--', '.', ':!*.min.js', ':!' + STORE]
        t = st.git(r, *args)
        if t is None and st.git(r, 'rev-parse', 'HEAD') is None:
            failed.append(r)
        by = {}
        for row in (t or '').split('\n'):
            m = re.match(r'^(.*?):(\d+):', row)
            if m:
                by.setdefault(os.path.normpath(os.path.join(r, m.group(1))), []).append(int(m.group(2)))
        for f, ns in sorted(by.items()):
            lines = st.read(f) or []
            for n in ns:
                if n <= len(lines) and not re.search(r'\bend(if|foreach|for|while)?\b[^\'"]*(//|/\*|#)', lines[n - 1]):
                    p = place(st, f, lines, n - 1)
                    p['below'] = lines[n:min([n + 10] + [k - 1 for k in ns if k > n])]
                    out.append(p)
    return out, failed


def scope_places(st: Store, names: Sequence[str], cwd: Optional[str] = None) -> Tuple[List[ClosedPlace], List[str]]:
    out: List[ClosedPlace] = []
    wrong: List[str] = []
    for n in names:
        e = next((e for e in st.entries if e['id'] == n.upper() and e['keep']), None)
        if e:
            out.append({
                'id': e['id'],
                'file': e['src'][0][0] if e['src'] else '',
                'line': e['src'][0][1] if e['src'] else 0,
                'text': '%s · %s' % (e['id'], e['title']),
                'near': [],
                'why': e['keep'],
            })
            continue
        m = re.match(r'^(.*):(\d+)$', n)
        path = st.rel(m.group(1), cwd=cwd) if m else ''
        lines = (st.read(path) or []) if m else []
        i = int(m.group(2)) - 1 if m else -1
        if 0 <= i < len(lines) and mark_of(st, lines[i]):
            out.append(place(st, path, lines, i))
        else:
            wrong.append(n)
    return out, wrong


def cmd_closed(st: Store, args: Sequence[str]) -> int:
    if not st.marks and not any(e['keep'] for e in st.entries):
        print('Nothing is recorded as closed on purpose: no marks in %s/closed.md, no entry with a `keep:` line.' % STORE)
        return 1
    rows, failed = all_closed(st, here_repos(st, []))
    rows += [
        {'file': s[0], 'line': s[1], 'text': '%s · %s' % (e['id'], e['title']), 'near': [], 'why': e['keep']}
        for e in st.entries
        if e['keep']
        for s in e['src'][:1]
    ]
    words = wanted(st, ' '.join(args)) if args else []
    hit = lambda text: all(any(w in plain(text) for w in g) for g in words)
    first = [p for p in rows if hit(p['text'] + ' ' + p['file'])]
    second = [p for p in rows if p not in first and hit(' '.join([p['text'], p['file']] + p.get('below', [])))] if words else []
    for p in first[:60]:
        print(tell(p) + ''.join('\n      ' + x[:150] for x in p['near'][:1]))
    if second:
        print('The mark names ANOTHER reason; only the code below it has these words. Same function or link, not automatically the same request:')
        for p in second[:40]:
            print(tell(p) + ''.join('\n      ' + x[:150] for x in p['near'][:1]))
    cut = '' if len(first) <= 60 and len(second) <= 40 else ' (list cut: add words)'
    print('%d of %d closed places%s.' % (len(first) + len(second), len(rows), cut))
    for r in failed:
        print('%s: could not be searched' % r)
    return 0


def cmd_scope(st: Store, args: Sequence[str]) -> int:
    arg_list = list(args)
    session = ' '.join(take(arg_list, '--session'))
    names, files = take(arg_list, '--open'), take(arg_list, '--files')
    if not arg_list and not names and not files:
        sc = load_scope(st, session)
        if not sc:
            print('No scope set.')
        else:
            print(
                'Request: %s\nMay open: %s\nFiles: %s'
                % (sc['request'], '; '.join(tell(p) for p in sc['open']) or 'nothing that is closed on purpose', ', '.join(sc['files']) or 'not limited')
            )
        return 0
    if not arg_list:
        sys.exit('scope needs the request in words')
    places, wrong = scope_places(st, names)
    if wrong:
        sys.exit('Not a closed place (use PATH:LINE as `closed` prints it, or the ID of an entry with keep:): ' + ', '.join(wrong))
    sc_out: ScopeDict = {'request': ' '.join(arg_list), 'open': places, 'files': [st.rel(f).rstrip('/') for f in files]}
    write(scope_file(st, session), json.dumps(sc_out, ensure_ascii=False))
    print('Scope set: %d closed places may be opened. Everything else stays as it is.' % len(places))
    return 0
