"""Diff analysis, shared-code detection, security leads, and the `review` CLI command."""
from __future__ import annotations

import difflib
import os
import re
import subprocess
import sys
import tempfile
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from .constants import SRC, STORE, VERIFY
from .git_ops import DefaultBranch, remind, waiting
from .models import EntryDict, FileReviewDict, ScopeDict
from .scope import CONFIG, CONTROL_WORDS, DEFINES, KEYED, METHOD_DEF, UNSHARED, allowed, load_scope, opened, tell
from .secrets import load_secret_ignores, redact_line, secret_match
from .store import Store, here_repos, label, take

INPUT = (
    r'\$_(GET|POST|REQUEST|COOKIE|FILES)\b|\bInput::|\bCookie::get|\$request\b|\$this->request'
    r'|php://input|\breq(uest)?\.(body|query|params|cookies|form|args|GET|POST|COOKIES|headers|json|values)\b'
    r'|\bparams\[|\bcookies\[|document\.cookie|localStorage|location\.(search|hash)'
)
VALUE = r'(\$\w|\+\s*\w|\{\w|\w\s*\+|%s|f["\'])'
LEADS = [
    (name, re.compile(rx, re.I))
    for name, rx in (
        (
            'money or rights from a browser value',
            r'(?=.*(%s|type=["\']?hidden))(?=.*(price|amount|discount|total|point|coupon|premium|member|plan|role|admin|permission|user_?id|owner|limit|_num\b))'
            % INPUT,
        ),
        (
            'file path from a variable',
            r'\b(readfile|fopen|file_get_contents|file_put_contents|unlink|rmdir|copy|rename|move_uploaded_file|include|include_once|require|require_once|send_?file|sendFile|createReadStream|readFile(Sync)?|writeFile(Sync)?|open|download|extractTo)\b\s*\(?[^;]*'
            + VALUE,
        ),
        (
            'query built from a variable',
            r'(\b(DB::(query|raw|expr|statement)|whereRaw|orderByRaw|selectRaw|mysqli?_query|raw)\s*\(|->query\s*\(|\b(select|update|delete from|insert into)\s.*\b(from|set|where|values)\b).*'
            + VALUE,
        ),
        (
            'command or code execution',
            r'(?<![\w.>:$])(exec|shell_exec|system|passthru|popen|proc_open|eval|unserialize|assert)\s*\(|\b(os\.system|subprocess\.|child_process|pickle\.loads|yaml\.load\()',
        ),
        (
            'output without escaping',
            r'\.innerHTML\s*\+?=|dangerouslySetInnerHTML|\bv-html|\{!!|\|\s*(raw|safe)\b|html_safe|\.html\(\s*[^)\s\'"]|(echo|<\?=|print)\s.*(%s)'
            % INPUT,
        ),
        (
            'redirect or request to a variable address',
            r'(\bredirect\w*\s*\(|Location:|location\.(href|replace|assign)|curl_init\s*\(|CURLOPT_URL|\bfetch\s*\(|requests\.(get|post)\s*\().*(%s|\$\w*(url|link|return|next|back|path)\w*)'
            % INPUT,
        ),
        (
            'protection turned off',
            r'SSL_VERIFY(PEER|HOST)\W+(0|false)|verify\s*=\s*False|rejectUnauthorized\W+false|Allow-Origin\W+\*|http_?only\W+false|csrf\w*\W+(false|off|except)|withoutMiddleware|csrf_exempt|\bmd5\s*\(.*passw',
        ),
        ('browser value', INPUT),
    )
]
GUARD = re.compile(
    r'auth|permission|csrf|verif|validat|sanitiz|escape|htmlspecialchars|htmlentities|\be\(|is_?admin|is_?login|logged_?in|basename\(|realpath|in_array\(|allow|throttle|signature|\b(abort|deny|forbid)',
    re.I,
)

LARGE_FILES, LARGE_LINES, PART_LINES, PART_FILES = 60, 1500, 800, 60
SENSITIVE = re.compile(
    r'pay|bill|invoice|price|order|checkout|subscri|auth|login|sign_?in|session|account|password|admin|permission|role|upload|download|webhook|callback|migrat|cron|batch|jobs?/|routes?\b|middleware',
    re.I,
)
NO_REVIEW = re.compile(r'\.min\.(js|css)$|(^|/)(vendor|node_modules)/|\.(lock|svg|map)$', re.I)
INLINE = 12000  # characters: what fits is printed at once, a second call would read the whole conversation again

Opcodes = List[Tuple[str, int, int, int, int]]


def diff_opcodes(before: str, after: str) -> Tuple[List[str], List[str], Opcodes]:
    old, new = before.split('\n'), after.split('\n')
    opcodes = difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes()
    return old, new, opcodes


def changed_names(
    path: str,
    before: str,
    after: str,
    old: Optional[List[str]] = None,
    opcodes: Optional[Opcodes] = None,
) -> List[str]:
    """Functions, settings and templates changed in this file; other files may use them."""
    if old is None or opcodes is None:
        old, _, opcodes = diff_opcodes(before, after)
    touched: Set[int] = set()
    for tag, a, b, _, _ in opcodes:
        if tag != 'equal':
            touched.update(range(a, max(b, a + 1)))
    names: List[str] = []
    for i in sorted(touched):
        if i >= len(old):
            continue
        m_def = DEFINES.search(old[i])
        got = [x for x in m_def.groups() if x] if m_def else []
        m_meth = METHOD_DEF.match(old[i])
        if m_meth and m_meth.group(1) not in CONTROL_WORDS:
            got.append(m_meth.group(1))
        if CONFIG.search(path):
            m_key = KEYED.match(old[i])
            if m_key:
                got.append(m_key.group(1))
        depth = len(old[i]) - len(old[i].lstrip()) if old[i].strip() else 999
        for j in range(i - 1, -1, -1):
            m = re.search(r'\b(?:function|def|func|fn)\s+(?:\([^)]+\)\s*)?&?(\w+)', old[j])
            if m and len(old[j]) - len(old[j].lstrip()) < depth:
                got.append(m.group(1))
                break
            mm = METHOD_DEF.match(old[j])
            if mm and mm.group(1) not in CONTROL_WORDS and len(old[j]) - len(old[j].lstrip()) < depth:
                got.append(mm.group(1))
                break
        names += [x for x in got if x not in names and len(x) > 4 and x not in UNSHARED]
    stem = '/'.join(re.sub(r'\.\w+(\.\w+)?$', '', path).split('/')[-2:])
    if re.search(r'(^|/)(views?|templates?|partials?|components?|layouts?|includes?|shared|common)/', path, re.I) and '/' in stem:
        names.append(stem)
    return names[:12]


def who_uses(st: Store, repo: str, names: Sequence[str], timeout: float) -> Optional[Dict[str, List[Tuple[str, str]]]]:
    """One search for all names -> {name: [(file, line text)]}, or None when it takes too long."""
    if not names:
        return {}
    try:
        p = subprocess.run(
            ['git', '-c', 'core.fsmonitor=false', '-c', 'core.quotepath=false', '-C', os.path.join(st.root, repo), 'grep', '-nIwF']
            + [y for n in names for y in ('-e', n)]
            + ['--', '.', ':!*.min.js', ':!*/vendor/*', ':!*/node_modules/*'],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    found: Dict[str, List[Tuple[str, str]]] = {n: [] for n in names}
    word_res = {n: re.compile(r'(?<!\w)%s(?!\w)' % re.escape(n)) for n in names}
    for row in p.stdout.decode('utf-8', 'replace').split('\n'):
        m = re.match(r'^(.*?):\d+:(.*)$', row)
        if not m:
            continue
        f_rel, line_text = m.group(1), m.group(2)
        for n in names:
            if n in line_text and word_res[n].search(line_text):
                found[n].append((os.path.normpath(os.path.join(repo, f_rel)), line_text))
    return found


def shared(path: str, names: Sequence[str], found: Dict[str, List[Tuple[str, str]]]) -> List[Tuple[str, List[str]]]:
    """Which of these names other files use -> [(name, [files])]."""
    out: List[Tuple[str, List[str]]] = []
    for n in names:
        rows = [x for x in found[n] if x[0] != path and not x[0].startswith(STORE)]
        users = sorted(set(f for f, _ in rows))
        if any(re.search(r'\b(?:function|def|func|fn)\s+&?%s\b' % re.escape(n), text) for _, text in rows):
            continue  # defined in several files: the name alone does not tell who uses this one
        if len(users) > ('/' in n):  # a template used in one place is not shared
            out.append((n, users))
    return out


def uses(n: str, users: Sequence[str]) -> str:
    return '`%s` is also used by %d other file%s: %s%s' % (
        n,
        len(users),
        '' if len(users) == 1 else 's',
        ', '.join(users[:5]),
        ' ...' if len(users) > 5 else '',
    )


def leads(
    path: str,
    before: str,
    after: str,
    old: Optional[List[str]] = None,
    new: Optional[List[str]] = None,
    opcodes: Optional[Opcodes] = None,
    extra_ignore: Sequence[Tuple[bool, Any]] = (),
) -> List[str]:
    """Changed lines that often carry a hole -> [text]. Hints for a reader, not findings. A secret is never printed."""
    if NO_REVIEW.search(path):
        return []
    if old is None or new is None or opcodes is None:
        old, new, opcodes = diff_opcodes(before, after)
    out: List[Tuple[float, str]] = []
    was = set(x.strip() for x in old)
    now = set(x.strip() for x in new)
    prose = bool(re.search(r'\.(md|txt|rst|csv|css|scss)$', path, re.I))
    for tag, a, b, c, d in opcodes:
        for i in range(c, d) if tag in ('insert', 'replace') else ():
            t = new[i].strip()
            if not t or t in was:
                continue
            if secret_match(t, extra_ignore=extra_ignore):
                out.append((0, '%d possible secret (text not shown)' % (i + 1)))
            elif not prose and not re.match(r'(//|#|\*|/\*|<!--)', t):
                kind = next((n for n, (_, rx) in enumerate(LEADS) if rx.search(t)), None)
                if kind is not None:
                    out.append((kind + 1, '%d %s: %s' % (i + 1, LEADS[kind][0], t[:120])))
        for i in range(a, b) if tag in ('delete', 'replace') and not prose else ():
            t = old[i].strip()
            if t and t not in now and GUARD.search(t) and not secret_match(t, extra_ignore=extra_ignore) and not re.match(r'(//|#|\*|/\*|<!--)', t):
                out.append((0.5, '%s a check was removed or changed (old line %d): %s' % (min(c + 1, len(new)), i + 1, t[:120])))
    rows: List[str] = []
    for k in sorted(set(k for k, _ in out)):
        some = [x for q, x in out if q == k]
        rows += ['look: line ' + x for x in some[:3]]
        if len(some) > 3:
            more = ' and %d more' % (len(some) - 40) if len(some) > 40 else ''
            rows.append('look: and lines %s%s' % (', '.join(x.split()[0] for x in some[3:40]), more))
    return rows


def review_base(st: Store, r: str, base: str, main: Optional[DefaultBranch] = None) -> Tuple[str, str]:
    """Commit to compare with: the given one, else HEAD, else where this branch left the default branch if nothing is uncommitted."""
    if not base and not (st.git(r, 'status', '--porcelain', '-uno') or '').strip() and not new_files(st, r):
        branch_view = main if main is not None else DefaultBranch(st)
        base = '/'.join(x for x in branch_view.name(r) or () if x)  # the remote one: commits not pushed yet are part of the review
    base = base or 'HEAD'
    return base, (st.git(r, 'merge-base', base, 'HEAD') or base).strip()


def new_files(st: Store, r: str) -> Optional[Set[str]]:
    """Files git does not track yet, without the state that tools keep in hidden folders; None if they cannot be listed."""
    out = st.git(r, 'ls-files', '-o', '--exclude-standard')
    return None if out is None else set(x for x in out.split('\n') if x and not re.search(r'(^|/)\.(?!github/|gitlab/|circleci/|husky/)[^/]+/', x))


def changed_files(st: Store, r: str, base: str, session_scope: Optional[ScopeDict], main: DefaultBranch) -> Optional[List[FileReviewDict]]:
    """Every changed file with what the script can say about it."""
    out = st.git(r, 'diff', '--name-only', '--no-renames', '--relative', base, '--')
    if out is None:
        return None
    added = new_files(st, r)
    if added is None:
        print('%s: new files could not be listed' % r)
        added = set()
    files: List[FileReviewDict] = []
    sc = session_scope
    touched_paths: Set[str] = set()
    ignores = load_secret_ignores(st.root)
    for f in sorted(set(x for x in out.split('\n') if x) | added):
        path = os.path.normpath(os.path.join(r, f))
        if path.startswith(STORE + os.sep):
            continue
        x: FileReviewDict = {
            'path': path,
            'repo': r,
            'file': f,
            'base': base,
            'new': f in added,
            'names': [],
            'opened': [],
            'rows': [],
            'rules': {},
            'shared': [],
            'lines': 0,
            'bad': 0,
            'skip': '',
            'gone': 0,
        }
        files.append(x)
        full = os.path.join(st.root, path)
        if os.path.isfile(full):
            with open(full, 'rb') as h:
                if os.path.getsize(full) > 2000000 or b'\0' in h.read(8000):
                    x['skip'] = 'binary or over 2 MB'
                    continue
        before = '' if x['new'] else st.git(r, 'show', '%s:./%s' % (base, f)) or ''
        after = '\n'.join(st.read(path) or [])
        before = '\n'.join(y.rstrip() for y in before.split('\n'))
        for p in opened(st, path, before, after):
            ok = allowed(sc, p)
            x['bad'] += not ok
            x['opened'].append(('opened, in scope: ' if ok else 'OPENED OUTSIDE THE SCOPE: ' if sc else 'OPENED, no scope agreed: ') + tell(p))
        if sc and sc['files'] and not any(path == y or path.startswith(y + '/') for y in sc['files']):
            x['opened'].append('file outside the scope')
            x['bad'] += 1
        if NO_REVIEW.search(path):
            x['skip'] = 'generated, minified or third-party'
            continue
        old_lines, new_lines, opcodes = diff_opcodes(before, after)
        x['lines'] = sum(max(b - a, d - c) for tag, a, b, c, d in opcodes if tag != 'equal')
        if not os.path.exists(full) and x['lines'] > 40:
            x['gone'], x['lines'] = x['lines'], 1  # deleted: its text is not printed, so it does not count
        x['names'] = changed_names(path, before, after, old=old_lines, opcodes=opcodes) if before else []
        x['rows'] += leads(path, before, after, old=old_lines, new=new_lines, opcodes=opcodes, extra_ignore=ignores)
        touched_paths.add(path)

    # Batch-follow shifted entries once across all changed files in this repo.
    near = [e for e in st.entries if any(s[0] in touched_paths for s in e['src'])]
    if near:
        st.follow(near)
    by_path: Dict[str, List[EntryDict]] = {}
    for e in st.entries:
        for s in e['src']:
            if s[0] in touched_paths:
                lst = by_path.setdefault(s[0], [])
                if e not in lst:
                    lst.append(e)
    for x in files:
        if x['path'] in by_path:
            x['rules'] = {e['id']: main.standing(e, x['path']) for e in by_path[x['path']]}

    names = sorted(set(n for x in files for n in x['names']))
    found = who_uses(st, r, names, 100)
    for x in files:
        if found is None and x['names']:
            x['rows'].insert(0, 'who uses this could not be searched in time: ' + ', '.join(x['names']))
        elif found is not None:
            x['shared'] = shared(x['path'], x['names'], found)
            for n, users in x['shared']:
                for e in st.entries:  # a recorded rule elsewhere that uses the changed code
                    if '/' not in n and not n.isupper() and e['id'] not in x['rules']:
                        pat = re.compile(r'(?<!\w)%s(?!\w)' % re.escape(n))
                        if any(s[0] in users and any(pat.search(y) for y in (st.read(s[0]) or [])[s[1] - 1:s[2]]) for s in e['src']):
                            x['rules'][e['id']] = 'uses ' + n
    return files


def risky(x: FileReviewDict) -> bool:
    return bool(
        x['opened']
        or x['shared']
        or x['rules']
        or SENSITIVE.search(x['path'])
        or any(not re.match(r'look: (and )?lines?\b[^:]*(browser value:|$)', y) for y in x['rows'])
    )


def in_parts(files: Sequence[FileReviewDict]) -> List[List[FileReviewDict]]:
    """Neighbouring files together, a few parts of about the same size."""
    size = max(PART_LINES, -(-sum(x['lines'] for x in files) // 5))
    most = max(PART_FILES, -(-len(files) // 5))
    parts: List[List[FileReviewDict]] = [[]]
    for x in files:
        if parts[-1] and (sum(y['lines'] for y in parts[-1]) + x['lines'] > size or len(parts[-1]) >= most):
            parts.append([])
        parts[-1].append(x)
    return parts


def print_diff(st: Store, files: Sequence[FileReviewDict], session: str, name: str) -> None:
    """The diff of these files, long lines cut and secrets hidden: printed when short, else in a temporary file."""
    text: List[str] = []
    for key in sorted(set((x['repo'], x['base']) for x in files)):
        old = [x['file'] for x in files if (x['repo'], x['base']) == key and not x['new'] and not x['gone']]
        for i in range(0, len(old), 100):
            text.append(
                st.git(key[0], 'diff', '-U3', '--no-color', '--no-ext-diff', '--no-renames', '--relative', key[1], '--', *old[i:i + 100]) or ''
            )
    for x in files:
        if x['new']:
            text.append('new file: %s\n' % x['path'] + '\n'.join('+' + y for y in st.read(x['path']) or []) + '\n')
    lines: List[str] = []
    ignores = load_secret_ignores(st.root)
    for y in ''.join(text).split('\n'):
        if y.startswith(('index ', 'old mode', 'new mode')) or re.match(r'--- (a/|/dev/null)', y):
            continue
        lines.append(redact_line(y)[:400] if secret_match(y, extra_ignore=ignores) else y if len(y) <= 400 else y[:400] + ' ... (cut)')
    for x in files:
        if x['gone']:
            lines.append('deleted: %s (%d lines; read with git show %s:./%s)' % (x['path'], x['gone'], x['base'][:12], x['file']))
    if sum(len(y) + 1 for y in lines) <= INLINE:
        print('diff:\n' + '\n'.join(lines).strip('\n'))
        return
    fd, path = tempfile.mkstemp('.diff', 'code-mate-%s%s-' % (re.sub(r'\W', '', session)[:12], name))
    with os.fdopen(fd, 'w', encoding='utf-8', errors='replace') as f:
        f.write('\n'.join(lines))
    print('diff: %s (%d lines, %d KB)' % (path, len(lines), os.path.getsize(path) // 1024 + 1))


def common_dir(paths: Sequence[str]) -> str:
    dirs: Dict[str, int] = {}
    for p in paths:
        d = '/'.join(os.path.dirname(p).split('/')[:6]) or '.'
        dirs[d] = dirs.get(d, 0) + 1
    top = sorted(dirs, key=lambda d: -dirs[d])
    return ', '.join('%s (%d)' % (d, dirs[d]) for d in top[:4]) + (' and %d more folders' % (len(top) - 4) if len(top) > 4 else '')


def show_plan(files: Sequence[FileReviewDict], chosen: Sequence[FileReviewDict], parts: Sequence[Sequence[FileReviewDict]], risk: bool) -> None:
    n = lambda xs: '%d files, %d changed lines' % (len(xs), sum(x['lines'] for x in xs))
    print('LARGE CHANGE: %s. This is a plan, not the review. Agree on the extent with the user first.' % n(files))
    danger = [x for x in files if risky(x)]
    if not risk:
        print('risky files only (--risk): %s, in %d parts' % (n(danger), len(in_parts(danger)) if danger else 0))
    for i, part in enumerate(parts, 1):
        print('part %d (%s--part %d): %s, %d risky: %s' % (i, '--risk ' if risk else '', i, n(part), sum(1 for x in part if x in danger), common_dir([x['path'] for x in part])))
    for x in files:
        if x['bad']:
            bad_lines = '; '.join(
                re.sub(r'^.*?: \S+?(:\d+)  .*', r'line\1', y).replace('line:', 'line ')
                for y in x['opened']
                if not y.startswith('opened, in scope')
            )
            print('opened or outside the scope: %s, %s' % (x['path'], bad_lines))
    where = dict((x['path'], i) for i, part in enumerate(parts, 1) for x in part)
    cross: Dict[str, str] = {}
    for x in chosen:
        for name, users in x['shared']:
            other = sorted(set(where[u] for u in users if where.get(u, where[x['path']]) != where[x['path']]))
            if other:
                cross.setdefault(name, 'part %d -> %s' % (where[x['path']], ', '.join(map(str, other))))
    if cross:
        items = list(cross.items())
        suffix = ' and %d more' % (len(items) - 20) if len(items) > 20 else ''
        print('changed in one part and used in another: ' + '; '.join('`%s` %s' % y for y in items[:20]) + suffix)


def style_test_cmd(st: Store) -> Optional[str]:
    style = os.path.join(st.dir, 'style.md')
    if not os.path.isfile(style):
        return None
    try:
        with open(style, encoding='utf-8', errors='replace') as f:
            for line in f:
                s = line.strip()
                if s.lower().startswith('test:'):
                    val = s[5:].strip()
                    return val or None
    except OSError:
        return None
    return None


def suggest_tests(st: Store, paths: Sequence[str]) -> Tuple[Optional[str], List[str]]:
    """Suggest matching test files and style.md test command for changed source files."""
    found: List[str] = []
    seen: Set[str] = set()
    for raw in paths:
        norm = os.path.normpath(raw)
        base_dir = os.path.dirname(norm)
        filename = os.path.basename(norm)
        stem, ext = os.path.splitext(filename)
        ext_l = ext.lower()
        cands: List[str] = []
        if ext_l == '.py':
            if not filename.startswith('test_') and not filename.endswith('_test.py'):
                cands = [
                    os.path.join(base_dir, 'test_%s.py' % stem),
                    os.path.join(base_dir, '%s_test.py' % stem),
                    os.path.join('tests', 'test_%s.py' % stem),
                    os.path.join('tests', '%s_test.py' % stem),
                ]
        elif ext_l in ('.js', '.jsx', '.ts', '.tsx', '.mjs', '.cjs'):
            if not re.search(r'[._-](test|spec)$', stem, re.I):
                cands = [
                    os.path.join(base_dir, '%s.test%s' % (stem, ext)),
                    os.path.join(base_dir, '%s.spec%s' % (stem, ext)),
                    os.path.join(base_dir, '__tests__', '%s.test%s' % (stem, ext)),
                    os.path.join(base_dir, '__tests__', '%s.spec%s' % (stem, ext)),
                ]
        elif ext_l == '.php':
            if not stem.endswith('Test'):
                cap = stem[:1].upper() + stem[1:]
                cands = [
                    os.path.join(base_dir, '%sTest.php' % cap),
                    os.path.join('tests', '%sTest.php' % cap),
                    os.path.join('tests', 'Unit', '%sTest.php' % cap),
                ]
        elif ext_l == '.go':
            if not stem.endswith('_test'):
                cands = [os.path.join(base_dir, '%s_test.go' % stem)]
        for cand in cands:
            rel = os.path.normpath(cand)
            if rel not in seen and os.path.isfile(os.path.join(st.root, rel)):
                seen.add(rel)
                found.append(rel)
    return style_test_cmd(st), sorted(found)[:10]


def cmd_review(st: Store, args: Sequence[str]) -> int:
    arg_list = list(args)
    session = ' '.join(take(arg_list, '--session'))
    base = (take(arg_list, '--base') or [''])[0]
    number = (take(arg_list, '--part') or [''])[0]
    flags = [a for a in arg_list if a in ('--risk', '--all')]
    arg_list = [a for a in arg_list if a not in flags]
    risk = '--risk' in flags
    sc = load_scope(st, session)
    files: List[FileReviewDict] = []
    bad = 0
    print('Request: ' + sc['request'] if sc else 'No scope set: every opened place is listed.')
    main = DefaultBranch(st)
    for r in here_repos(st, arg_list):
        named, start = review_base(st, r, base, main=main)
        if named != 'HEAD':
            print('%s: branch %s, compared with where it left %s' % (r, (st.git(r, 'branch', '--show-current') or '').strip() or '(no branch)', named))
        got = changed_files(st, r, start, sc, main)
        if got is None:
            print('%s: cannot compare with %s' % (r, named))
            bad += 1
        files += got or []
    if os.path.isdir(st.dir):
        st.save()
    bad += sum(x['bad'] for x in files)
    read = [x for x in files if not x['skip']]
    chosen = [x for x in read if risky(x)] if risk else read
    parts = in_parts(chosen)
    if number:
        if not number.isdigit() or not 1 <= int(number) <= len(parts):
            sys.exit('There are %d parts' % len(parts))
        chosen = parts[int(number) - 1]
    elif '--all' not in flags and (len(chosen) > LARGE_FILES or sum(x['lines'] for x in chosen) > LARGE_LINES):
        show_plan(read, chosen, parts, risk)
        return 1 if bad else 0
    quiet: List[str] = []
    trace: List[str] = []
    rules: Dict[str, str] = {}
    title = dict((e['id'], e['title']) for e in st.entries)
    status_labels = {
        'ok': '',
        'branch': ' (this branch changes its lines)',
        'edit': ' (its lines are changed: re-read, then accept)',
        'old': ' (OUT OF DATE: learn it again)',
    }
    for x in chosen if number or risk else files:
        for i, how in x['rules'].items():
            if rules.get(i) != 'old':
                rules[i] = how if how in ('old', 'branch', 'edit') else rules.get(i, how)
        rows = (
            x['opened']
            + ['rule %s · %s%s' % (i, title[i], status_labels.get(how, ' (%s)' % how)) for i, how in x['rules'].items()]
            + ['shared: ' + uses(*y) for y in x['shared']]
            + x['rows']
            + (['not read: ' + x['skip']] if x['skip'] else [])
        )
        trace += [n for n in x['names'] if '/' not in n and n not in trace]
        if rows:
            print(x['path'] + (' (new)' if x['new'] else '') + ''.join('\n    ' + y for y in rows))
        else:
            quiet.append(x['path'] + (' (new)' if x['new'] else ''))
    if quiet:
        print('nothing noticed in: %s%s' % (', '.join(quiet[:25]), ' and %d more' % (len(quiet) - 25) if len(quiet) > 25 else ''))
    if trace:
        more_names = ' (and %d more names)' % (len(trace) - 60) if len(trace) > 60 else ''
        print('callers, one index query: MATCH (a)-[:CALLS]->(b) WHERE b.name IN [%s] RETURN b.name, a.name, a.file_path LIMIT 200%s' % (', '.join('"%s"' % n for n in trace[:60]), more_names))
    old = [i for i in rules if rules[i] == 'old']
    if old:
        print('learn again from the default branch: show %s --default, correct, accept ... --default' % ' '.join(old))
    known = [e for e in st.entries if e['id'] in rules and e['id'] not in old]
    text = '\n'.join(
        label(e) + '\n' + '\n'.join(y for y in e['lines'][1:] if y.strip() and not SRC.match(y) and not VERIFY.match(y))
        for e in known
    )
    if known:
        print('what is known about this code:\n' + text if len(text) <= INLINE // 2 else 'what is known about this code: show ' + ' '.join(e['id'] for e in known))
    elif rules:
        print('every known rule here is out of date')
    remind(waiting(st, True))
    if chosen:
        print_diff(st, chosen, session, '-part' + number if number else '')
    if len(chosen) < len(read):
        print('%d of %d changed files are in this selection.' % (len(chosen), len(read)))
    test_cmd, test_files = suggest_tests(st, [x['path'] for x in chosen])
    if test_cmd or test_files:
        hint_parts: List[str] = []
        if test_files:
            hint_parts.append(', '.join(test_files))
        if test_cmd:
            hint_parts.append('style.md: %s' % test_cmd)
        print('tests to run: %s' % ' | '.join(hint_parts))
    print('%d changed files, %d findings outside the scope. `look` lines are leads for the security check, not findings; a file without one still has to be read.' % (len(files), bad))
    return 1 if bad else 0
