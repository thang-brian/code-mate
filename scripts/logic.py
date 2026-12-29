#!/usr/bin/env python3
"""code-mate: keep what was learned about a codebase tied to exact source lines.

Knowledge lives next to the code, in <root>/.code-logic/ (found by walking up from
the current directory, or set CODE_LOGIC_DIR). Python 3.8+, standard library only.
Never changes source code; init and accept write only inside .code-logic/.

  init [DIR]                   create DIR/.code-logic (default: here), or refresh its copy of this script
  list [--partial]             every entry, grouped by file (--partial: only the ones not traced end to end)
  find WORDS...                entries and notes containing the words (accents ignored; words listed as
                               equal in terms.md, one group per line: `- invoice = bill = 請求書`, find each other)
  show ID...                   print entries and check their sources
  file PATH[:LINE]...          entries that cite this file (and line)
  check [ID|PATH-PREFIX...]    are the cited lines still the ones that were read?
  diff [REPO...] [--base REF]  changed files in git -> entries to re-read
  accept ID... | --moved       record sources after reading them (--moved: when a shifted text has several copies, take the nearest)
  closed [WORDS...]            places closed on purpose (marks listed in closed.md, entries with a `keep:` line)
  scope [REQUEST --open PATH:LINE|ID ... --files PATH ...] [--session ID]
                               what the current request may open and edit; without arguments: show it
  review [REPO...] [--base REF] [--session ID]
                               everything to look at in the changed code: opened places, files outside the scope,
                               shared code, entries to re-read, and leads for a security check

A text that only shifted to other lines is found again and its line numbers are corrected by
show, file, check and diff: nobody has to re-read it.
"""
import difflib, hashlib, json, os, re, shlex, shutil, subprocess, sys, tempfile, time, unicodedata

STORE = '.code-logic'
SRC = re.compile(r'^\s*[-*] `([^`]+):(\d+)-(\d+)`(.*)$')
KEEP = re.compile(r'^\s*keep:\s*(.+)$', re.I)
PARTIAL = re.compile(r'^\s*confidence:\s*partial\b', re.I)
CODE = re.compile(r'\.(php|phtml|py|rb|js|jsx|ts|tsx|mjs|cjs|vue|svelte|go|rs|java|kt|kts|scala|cs|c|cc|cpp|h|hpp|m|swift|dart|ex|exs|pl|lua|sql|sh)$', re.I)
NOT_LOGIC = re.compile(r'(^|/)(tests?|specs?|__tests__|vendor|node_modules|dist|build)/|\.min\.js$|[._-](test|spec)\.\w+$|(^|/)test_[^/]*$', re.I)
HEAD = re.compile(r'^### ([A-Z][A-Z0-9]*-\d+) · (.+)$')
SECRET = re.compile(r'AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY|gh[pousr]_[A-Za-z0-9]{30,}|sk-[A-Za-z0-9_-]{30,}|xox[abprs]-[A-Za-z0-9-]{20,}')
ASSIGNED = re.compile(r'''(passw(or)?d|secret|api_?key|access_?key|auth_?token|private_?key)\w*['"\]]*\s*(=>|[:=,])\s*['"][^'"\s$<>{}]{8,}['"]''', re.I)
INPUT = r'\$_(GET|POST|REQUEST|COOKIE|FILES)\b|\bInput::|\bCookie::get|\$request\b|\$this->request|php://input|\breq(uest)?\.(body|query|params|cookies|form|args|GET|POST|COOKIES|headers|json|values)\b|\bparams\[|\bcookies\[|document\.cookie|localStorage|location\.(search|hash)'
VALUE = r'(\$\w|\+\s*\w|\{\w|\w\s*\+|%s|f["\'])'
LEADS = [(name, re.compile(rx, re.I)) for name, rx in (
    ('money or rights from a browser value', r'(?=.*(%s|type=["\']?hidden))(?=.*(price|amount|discount|total|point|coupon|premium|member|plan|role|admin|permission|user_?id|owner|limit|_num\b))' % INPUT),
    ('file path from a variable', r'\b(readfile|fopen|file_get_contents|file_put_contents|unlink|rmdir|copy|rename|move_uploaded_file|include|include_once|require|require_once|send_?file|sendFile|createReadStream|readFile(Sync)?|writeFile(Sync)?|open|download|extractTo)\b\s*\(?[^;]*' + VALUE),
    ('query built from a variable', r'(\b(DB::(query|raw|expr|statement)|whereRaw|orderByRaw|selectRaw|mysqli?_query|raw)\s*\(|->query\s*\(|\b(select|update|delete from|insert into)\s.*\b(from|set|where|values)\b).*' + VALUE),
    ('command or code execution', r'(?<![\w.>:$])(exec|shell_exec|system|passthru|popen|proc_open|eval|unserialize|assert)\s*\(|\b(os\.system|subprocess\.|child_process|pickle\.loads|yaml\.load\()'),
    ('output without escaping', r'\.innerHTML\s*\+?=|dangerouslySetInnerHTML|\bv-html|\{!!|\|\s*(raw|safe)\b|html_safe|\.html\(\s*[^)\s\'"]|(echo|<\?=|print)\s.*(%s)' % INPUT),
    ('redirect or request to a variable address', r'(\bredirect\w*\s*\(|Location:|location\.(href|replace|assign)|curl_init\s*\(|CURLOPT_URL|\bfetch\s*\(|requests\.(get|post)\s*\().*(%s|\$\w*(url|link|return|next|back|path)\w*)' % INPUT),
    ('protection turned off', r'SSL_VERIFY(PEER|HOST)\W+(0|false)|verify\s*=\s*False|rejectUnauthorized\W+false|Allow-Origin\W+\*|http_?only\W+false|csrf\w*\W+(false|off|except)|withoutMiddleware|csrf_exempt|\bmd5\s*\(.*passw'),
    ('browser value', INPUT))]
GUARD = re.compile(r'auth|permission|csrf|verif|validat|sanitiz|escape|htmlspecialchars|htmlentities|\be\(|is_?admin|is_?login|logged_?in|basename\(|realpath|in_array\(|allow|throttle|signature|\b(abort|deny|forbid)', re.I)
BAD = ('MISSING', 'CHANGED', 'NEW')


def find_store(start):
    env = os.environ.get('CODE_LOGIC_DIR')
    if env:
        env = os.path.abspath(os.path.expanduser(env))
        return env if os.path.basename(env) == STORE else os.path.join(env, STORE)
    here = os.path.dirname(os.path.abspath(__file__))
    d = os.path.abspath(start)
    while True:
        if os.path.isdir(os.path.join(d, STORE, 'entries')):
            return os.path.join(d, STORE)
        up = os.path.dirname(d)
        if up == d:
            break
        d = up
    return here if os.path.basename(here) == STORE else None


def plain(s):
    s = unicodedata.normalize('NFD', s.lower()).replace('đ', 'd')
    return ''.join(c for c in s if unicodedata.category(c) != 'Mn')


def digest(lines):
    return hashlib.sha256('\n'.join(lines).encode('utf-8', 'replace')).hexdigest()[:20]


def write(path, text):
    tmp = '%s.%d.tmp' % (path, os.getpid())
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(text)
    os.replace(tmp, path)


class Store:
    def __init__(self, path):
        self.dir = path
        self.root = os.path.dirname(path)
        self.lockfile = os.path.join(path, 'lock.json')
        self.lock = {'repos': {}, 'sources': {}}
        if os.path.exists(self.lockfile):
            with open(self.lockfile, encoding='utf-8') as f:
                self.lock = json.load(f)
        self._files, self._repos = {}, {}
        self.load()

    def load(self):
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
            cur = None
            with open(os.path.join(base, name), encoding='utf-8') as f:
                lines = f.read().split('\n')
            for n, line in enumerate(lines, 1):
                m = HEAD.match(line)
                if m:
                    cur = {'id': m.group(1), 'title': m.group(2), 'ref': name, 'lines': [line], 'src': [], 'partial': False, 'keep': ''}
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
                s = SRC.match(line)
                if s:
                    cur['src'].append((s.group(1), int(s.group(2)), int(s.group(3))))
        ids = [e['id'] for e in self.entries]
        dup = sorted(set(i for i in ids if ids.count(i) > 1))
        if dup:
            sys.exit('ERROR: duplicate IDs: ' + ', '.join(dup))

    def read(self, path):
        if path not in self._files:
            full = os.path.join(self.root, path)
            self._files[path] = None
            if os.path.isfile(full):
                with open(full, encoding='utf-8', errors='replace', newline='') as f:
                    self._files[path] = [x.rstrip() for x in f.read().split('\n')]
        return self._files[path]

    def repo(self, path):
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

    def git(self, repo, *args):
        try:
            p = subprocess.run(['git', '-c', 'core.fsmonitor=false', '-c', 'core.quotepath=false', '-C',
                                os.path.join(self.root, repo)] + list(args),
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=90)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return p.stdout.decode('utf-8', 'replace') if p.returncode == 0 else None

    @staticmethod
    def key(eid, src):
        return '%s|%s:%d-%d' % ((eid,) + src[:3])

    def state(self, eid, src):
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
        starts = [i for i, line in enumerate(lines) if digest([line]) == rec['first']]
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

    def put(self, eid, path, a, b):
        first = self.read(path)[a - 1]
        rec = {'hash': digest(self.read(path)[a - 1:b]), 'first': digest([first])}
        if not re.search(r'\w{3}', first):
            rec['weak'] = True
        self.lock['sources'][self.key(eid, (path, a, b))] = rec

    def shift(self, e, s, new):
        """Correct the line numbers of one source inside its own entry."""
        path, a, b = s
        rp = os.path.join(self.dir, 'entries', e['ref'])
        with open(rp, encoding='utf-8') as f:
            t = f.read()
        start = re.search(r'^### %s · ' % re.escape(e['id']), t, re.M).start()
        m = re.compile(r'^#{1,3} ', re.M).search(t, start + 4)
        stop = m.start() if m else len(t)
        body = t[start:stop].replace('`%s:%d-%d`' % s, '`%s:%d-%d`' % (path, new, new + b - a))
        write(rp, t[:start] + body + t[stop:])
        self.put(e['id'], path, new, new + b - a)

    def follow(self, entries):
        """Correct the line numbers of texts that only shifted and have one possible place."""
        done = []
        try:
            for e in entries:
                for s in e['src']:
                    code, _, new, sure = self.state(e['id'], s)
                    if code == 'MOVED' and sure:
                        self.shift(e, s, new)
                        done.append('%s %s:%d-%d -> %d-%d' % ((e['id'],) + s + (new, new + s[2] - s[1])))
            if done:
                self.load()
                self.save()
        except OSError:  # read-only store: reported as MOVED instead
            self.load()
        return done

    def save(self):
        valid = set(self.key(e['id'], s) for e in self.entries for s in e['src'])
        self.lock['sources'] = dict((k, v) for k, v in self.lock['sources'].items() if k in valid)
        write(self.lockfile, json.dumps(self.lock, ensure_ascii=False, indent=1, sort_keys=True) + '\n')

    def bad(self, e):
        return any(self.state(e['id'], s)[0] in BAD for s in e['src'])

    def report(self, e, everything=False):
        for s in e['src']:
            st, why = self.state(e['id'], s)[:2]
            if everything or st != 'OK':
                print(('  [%s] %s:%d-%d %s' % ((st,) + s + (why,))).rstrip())
        if not e['src']:
            print('  [NO SOURCE] nothing ties this entry to code: treat it as unconfirmed')

    def branch_notes(self, repos):
        for r in sorted(x for x in repos if x):
            rec = self.lock['repos'].get(r)
            now = (self.git(r, 'rev-parse', '--abbrev-ref', 'HEAD') or '').strip()
            if rec and now and now != rec['branch']:
                print('NOTE %s: now on branch %s, entries were read on %s' % (r, now, rec['branch']))

    def rel(self, p):
        p = os.path.expanduser(p)
        if not os.path.isabs(p):
            if not os.path.exists(p):  # not below the current directory: take it as relative to the root
                return os.path.normpath(p)
            p = os.path.abspath(p)
        return os.path.relpath(os.path.realpath(p), os.path.realpath(self.root))


def label(e):
    return '%s · %s (%s)%s' % (e['id'], e['title'], e['ref'], ' [PARTIAL]' if e['partial'] else '')


def pick(st, args):
    by = dict((e['id'], e) for e in st.entries)
    miss = [a for a in args if a.upper() not in by]
    if miss:
        sys.exit('No such ID: ' + ', '.join(miss))
    return [by[a.upper()] for a in args]


def cmd_list(st, args):
    ref, only = None, '--partial' in args
    for e in st.entries:
        if only and not e['partial']:
            continue
        if e['ref'] != ref:
            ref = e['ref']
            print(ref)
        print('  %s · %s%s' % (e['id'], e['title'], '  [PARTIAL]' if e['partial'] else ''))
    print('%d entries (%d partial), %d sources, in %s' % (len(st.entries), sum(e['partial'] for e in st.entries), sum(len(e['src']) for e in st.entries), st.dir))
    return 0


CJK = r'\u3005-\u30ff\u3400-\u9fff\uf900-\ufaff\uac00-\ud7af'


def wanted(st, query):
    """The query as a list of alternatives: every part must be matched by one of its equal terms."""
    out, rest = [], plain(query)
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


def cmd_find(st, args):
    words = wanted(st, ' '.join(args))
    rows = []
    for e in st.entries:
        title, text = plain(e['title'] + ' ' + e['id']), plain('\n'.join(e['lines']))
        got = [g for g in words if any(w in text for w in g)]
        if got:
            rows.append((-len(got), e['partial'], -sum(max(10 * (w in title) + min(text.count(w), 5) for w in g) for g in got), e['id'], e))
    rows.sort(key=lambda r: r[:4])
    full = [r for r in rows if -r[0] == len(words)]
    if not full and rows:
        print('No entry has every word. Closest:')
    for r in (full or rows)[:15]:
        print(label(r[4]) + ('  [SOURCE CHANGED]' if st.bad(r[4]) else ''))
    notes = [n for n in st.notes if all(any(w in plain(n[2]) for w in g) for g in words)][:8]
    for name, n, line in notes:
        print('note %s:%d  %s' % (name, n, line.strip()[:220]))
    if not rows and not notes:
        print('Nothing recorded for these words. That does not mean the logic does not exist: research the code.')
        if st.entries:
            print('Entries are written like this: "%s". Try again with words in that language; if the rule turns up, add the pair to terms.md.' % st.entries[0]['title'])
        return 1
    return 0


def followed(st, entries):
    for x in st.follow(entries):
        print('LINES UPDATED ' + x)


def cmd_show(st, args):
    followed(st, pick(st, args))
    for e in pick(st, args):
        print('\n'.join(e['lines']).rstrip() + '\n\nSources now:')
        st.report(e, True)
        repos = set(st.repo(s[0]) for s in e['src'])
        for r in sorted(x for x in repos if x):
            rec = st.lock['repos'].get(r)
            if rec:
                print('  read on %s: branch %s, commit %s' % (r, rec['branch'], rec['commit'][:9]))
        st.branch_notes(repos)
        print()
    return 0


def cmd_file(st, args):
    for a in args:
        m = re.match(r'^(.*?)(?::(\d+))?$', a)
        path, line = st.rel(m.group(1)), int(m.group(2)) if m.group(2) else None
        found = False
        followed(st, [e for e in st.entries if any(s[0] == path for s in e['src'])])
        for e in st.entries:
            for s in e['src']:
                if s[0] == path and (line is None or s[1] <= line <= s[2]):
                    code, why = st.state(e['id'], s)[:2]
                    print(('%s  lines %d-%d [%s] %s' % (label(e), s[1], s[2], code, why)).rstrip())
                    found = True
        if not found:
            print('%s: no entry cites it. That does not mean a change is safe.' % path)
    return 0


def cmd_check(st, args):
    followed(st, st.entries)
    sel = st.entries
    if args:
        ids = set(a.upper() for a in args)
        pre = [st.rel(a).rstrip('/') for a in args]
        sel = [e for e in sel if e['id'] in ids or any(s[0] == p or s[0].startswith(p + '/') for s in e['src'] for p in pre)]
        if not sel:
            sys.exit('No entry matches: ' + ' '.join(args))
    st.branch_notes(set(st.repo(s[0]) for e in sel for s in e['src']))
    bad = moved = loose = 0
    for e in sel:
        codes = [st.state(e['id'], s)[0] for s in e['src']]
        if codes and all(c == 'OK' for c in codes):
            continue
        print(label(e))
        st.report(e)
        if any(c in BAD for c in codes):
            bad += 1
        elif codes:
            moved += 1
        else:
            loose += 1
    print('%d entries, %d sources: %d to RE-READ, %d only moved, %d without source.'
          % (len(sel), sum(len(e['src']) for e in sel), bad, moved, loose))
    return 1 if bad else 0


def cmd_diff(st, args):
    base = None
    if '--base' in args:
        i = args.index('--base')
        if i + 1 >= len(args):
            sys.exit('--base needs a git ref')
        base, args = args[i + 1], args[:i] + args[i + 2:]
    followed(st, st.entries)
    repos = [st.rel(a).rstrip('/') for a in args] or sorted(set(r for r in (st.repo(s[0]) for e in st.entries for s in e['src']) if r))
    need = False
    for r in repos:
        ref = base or st.lock['repos'].get(r, {}).get('commit')
        out = st.git(r, 'diff', '--name-status', '-M', ref, '--') if ref else None
        if out is None:
            print('%s: cannot compare (%s). Pass --base REF, or use check.' % (r, 'commit %s not available' % ref[:12] if ref else 'nothing recorded'))
            need = True
            continue
        join = lambda f: os.path.normpath(os.path.join(r, f))
        files, renamed = [], {}
        for row in out.split('\n'):
            c = row.split('\t')
            if len(c) == 3:
                renamed[join(c[1])] = join(c[2])
                files += [join(c[1]), join(c[2])]
            elif len(c) == 2:
                files.append(join(c[1]))
        extra = st.git(r, 'ls-files', '--others', '--exclude-standard') or ''
        files += [join(f) for f in extra.split('\n') if f and not any(p.startswith('.') for p in f.split('/'))]
        files = [f for f in files if not f.startswith(STORE + '/')]
        print('%s: %d changed files since %s' % (r, len(files), ref[:12]))
        free = []
        for f in files:
            hit = [(e, s) for e in st.entries for s in e['src'] if s[0] == f]
            if not hit:
                free.append(f)
                continue
            print('  ' + f + (' (renamed to %s)' % renamed[f] if f in renamed else ''))
            for e in sorted(set(x[0]['id'] for x in hit)):
                ent = pick(st, [e])[0]
                states = [st.state(e, s) for x, s in hit if x['id'] == e]
                worst = [x for x in states if x[0] in BAD]
                need = need or bool(worst)
                print('    %s [%s] %s' % (label(ent), 'RE-READ' if worst else 'cited lines unchanged', worst[0][1] if worst else ''))
        if free:
            print('  %d changed files that no entry cites:' % len(free))
            for f in free[:10]:
                print('    ' + f)
            if len(free) > 10:
                print('    ... and %d more' % (len(free) - 10))
    return 1 if need else 0


def cmd_accept(st, args):
    moved = args == ['--moved']
    sel = st.entries if moved else pick(st, args)
    count, touched = 0, set()
    for e in sel:
        if SECRET.search('\n'.join(e['lines'])):
            sys.exit('ERROR %s: the entry seems to contain a secret. Remove the value.' % e['id'])
        for s in e['src']:
            code, _, new, _ = st.state(e['id'], s)
            if moved and code != 'MOVED':
                continue
            path, a, b = s
            lines = st.read(path)
            if os.path.isabs(path) or path.startswith('..'):
                sys.exit('ERROR %s: %s must be a path below %s' % (e['id'], path, st.root))
            if lines is None or not 1 <= a <= b <= len(lines):
                sys.exit('ERROR %s: cannot read %s:%d-%d' % ((e['id'],) + s))
            if new:
                st.shift(e, s, new)
            else:
                st.put(e['id'], path, a, b)
            touched.add(st.repo(path))
            count += 1
    st.load()
    for r in (x for x in touched if x):
        # Advance the commit only when every source of the repository matches; otherwise diff would hide older changes.
        if all(st.state(e['id'], s)[0] in ('OK', 'MOVED') for e in st.entries for s in e['src'] if st.repo(s[0]) == r):
            c, b = st.git(r, 'rev-parse', 'HEAD'), st.git(r, 'rev-parse', '--abbrev-ref', 'HEAD')
            if c:
                st.lock['repos'][r] = {'branch': (b or '').strip(), 'commit': c.strip()}
    st.save()
    print('Recorded %d sources.' % count)
    return 0


# --- Scope: what a request may open, and what it touches beyond that ---

DEFINES = re.compile(r"\b(?:function|def|func|fn|class|trait|interface)\s+&?(\w+)|\bdefine\(\s*['\"](\w+)|^\s{0,4}(?:export\s+)?(?:const|let|var)\s+(\w+)\s*=|\b(\w+)\s*[:=]\s*(?:async\s+)?function\b|^\s*(?:const|static)\s+(\w+)\s*=")
KEYED = re.compile(r"^\s*['\"]?([A-Za-z_][\w.-]+)['\"]?\s*(?:=>|:|=)\s")
CONFIG = re.compile(r'(^|/)(config|settings?|conf)(/|\.|_)', re.I)
UNSHARED = ('__construct', '__init__', 'constructor', 'index', 'main', 'before', 'after', 'setUp', 'render', 'handle', 'boot', 'register')


def scope_file(st, session):
    name = re.sub(r'\W', '', session or '')
    if not name or name == 'CLAUDE_SESSION_ID':
        name = 'default' + hashlib.sha256(os.path.realpath(st.dir).encode()).hexdigest()[:12]
    return os.path.join(tempfile.gettempdir(), 'code-mate-%s.scope' % name[:64])


def load_scope(st, session):
    for f in (scope_file(st, session), scope_file(st, '')):
        if os.path.exists(f) and time.time() - os.path.getmtime(f) < 12 * 3600:
            with open(f, encoding='utf-8') as fh:
                return json.load(fh)
    return None


def mark_of(st, line):
    return next((m for m in st.marks if m[0] in line), None)


def place(st, path, lines, i):
    near = [x.strip() for x in lines[i + 1:i + 5] if x.strip()][:2]
    return {'file': path, 'line': i + 1, 'text': lines[i].strip(), 'near': near, 'why': (mark_of(st, lines[i]) or ('', ''))[1]}


def opened(st, path, before, after):
    """Places closed on purpose whose own line, or one of the two lines below it, differs after the change."""
    old, new = before.split('\n'), after.split('\n')
    if old == new:
        return []
    gone = set()
    for tag, a, b, _, _ in difflib.SequenceMatcher(None, [x.strip() for x in old], [x.strip() for x in new], autojunk=False).get_opcodes():
        if tag in ('replace', 'delete'):
            gone.update(range(a, b))
    ends = re.compile(r'\bend(if|foreach|for|while)?\b.*', re.I)
    out = [place(st, path, old, i) for i, line in enumerate(old)
           if mark_of(st, line) and not ends.match(line.strip().lstrip('<?php ').strip())
           and (i in gone or i + 1 in gone and not mark_of(st, old[i + 1]) or i + 2 in gone and not any(mark_of(st, x) for x in old[i + 1:i + 3]))]
    for e in st.entries:
        for s in e['src'] if e['keep'] else []:
            if s[0] == path:
                a = st.state(e['id'], s)[2] or s[1]
                if any(a - 1 <= i <= a - 1 + s[2] - s[1] for i in gone):
                    out.append({'file': path, 'line': a, 'text': '%s · %s' % (e['id'], e['title']), 'near': [], 'why': e['keep'], 'id': e['id']})
    return out


def allowed(scope, p):
    for x in (scope or {}).get('open', []):
        if p.get('id') and x.get('id') == p['id']:
            return True
        if not p.get('id') and x['file'] == p['file'] and x['text'] == p['text'] and (not x['near'] or set(x['near']) & set(p['near'])):
            return True
    return False


def tell(p):
    return '%s:%d  %s' % (p['file'], p['line'], p['text'][:160]) + (' (%s)' % p['why'] if p['why'] else '')


def all_closed(st, repos):
    out, failed = [], []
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
            out += [dict(place(st, f, lines, n - 1), below=lines[n:min([n + 10] + [k - 1 for k in ns if k > n])]) for n in ns if n <= len(lines) and not re.search(r'\bend(if|foreach|for|while)?\b[^\'"]*(//|/\*|#)', lines[n - 1])]
    return out, failed


def here_repos(st, args):
    if args:
        return [st.rel(a).rstrip('/') for a in args]
    r = st.repo(os.path.relpath(os.path.join(os.getcwd(), 'x'), st.root))
    if r and not r.startswith('..'):
        return [r]
    return sorted(set(x for x in (st.repo(s[0]) for e in st.entries for s in e['src']) if x))


def cmd_closed(st, args):
    if not st.marks and not any(e['keep'] for e in st.entries):
        print('Nothing is recorded as closed on purpose: no marks in %s/closed.md, no entry with a `keep:` line.' % STORE)
        return 1
    rows, failed = all_closed(st, here_repos(st, []))
    rows += [{'file': s[0], 'line': s[1], 'text': '%s · %s' % (e['id'], e['title']), 'near': [], 'why': e['keep']} for e in st.entries if e['keep'] for s in e['src'][:1]]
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
    print('%d of %d closed places%s.' % (len(first) + len(second), len(rows), '' if len(first) <= 60 and len(second) <= 40 else ' (list cut: add words)'))
    for r in failed:
        print('%s: could not be searched' % r)
    return 0


def take(args, name):
    """Values after an option, up to the next option."""
    if name not in args:
        return []
    i = args.index(name)
    j = next((k for k in range(i + 1, len(args)) if args[k].startswith('--')), len(args))
    vals = args[i + 1:j]
    del args[i:j]
    return vals


def scope_places(st, names):
    out, wrong = [], []
    for n in names:
        e = next((e for e in st.entries if e['id'] == n.upper() and e['keep']), None)
        if e:
            out.append({'id': e['id'], 'file': e['src'][0][0] if e['src'] else '', 'line': e['src'][0][1] if e['src'] else 0, 'text': '%s · %s' % (e['id'], e['title']), 'near': [], 'why': e['keep']})
            continue
        m = re.match(r'^(.*):(\d+)$', n)
        path = st.rel(m.group(1)) if m else ''
        lines = (st.read(path) or []) if m else []
        i = int(m.group(2)) - 1 if m else -1
        if 0 <= i < len(lines) and mark_of(st, lines[i]):
            out.append(place(st, path, lines, i))
        else:
            wrong.append(n)
    return out, wrong


def cmd_scope(st, args):
    args = list(args)
    session = ' '.join(take(args, '--session'))
    names, files = take(args, '--open'), take(args, '--files')
    if not args and not names and not files:
        sc = load_scope(st, session)
        print('No scope set.' if not sc else 'Request: %s\nMay open: %s\nFiles: %s' % (sc['request'], '; '.join(tell(p) for p in sc['open']) or 'nothing that is closed on purpose', ', '.join(sc['files']) or 'not limited'))
        return 0
    if not args:
        sys.exit('scope needs the request in words')
    places, wrong = scope_places(st, names)
    if wrong:
        sys.exit('Not a closed place (use PATH:LINE as `closed` prints it, or the ID of an entry with keep:): ' + ', '.join(wrong))
    sc = {'request': ' '.join(args), 'open': places, 'files': [st.rel(f).rstrip('/') for f in files]}
    write(scope_file(st, session), json.dumps(sc, ensure_ascii=False))
    print('Scope set: %d closed places may be opened. Everything else stays as it is.' % len(places))
    return 0


def changed_names(path, before, after):
    """Functions, settings and templates changed in this file; other files may use them."""
    old, new = before.split('\n'), after.split('\n')
    touched = set()
    for tag, a, b, _, _ in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag != 'equal':
            touched.update(range(a, max(b, a + 1)))
    names = []
    for i in sorted(touched):
        if i >= len(old):
            continue
        got = [x for m in [DEFINES.search(old[i])] if m for x in m.groups() if x]
        if CONFIG.search(path) and KEYED.match(old[i]):
            got.append(KEYED.match(old[i]).group(1))
        depth = len(old[i]) - len(old[i].lstrip()) if old[i].strip() else 999
        for j in range(i - 1, -1, -1):
            m = re.search(r'\b(?:function|def|func|fn)\s+&?(\w+)', old[j])
            if m and len(old[j]) - len(old[j].lstrip()) < depth:
                got.append(m.group(1))
                break
        names += [x for x in got if x not in names and len(x) > 4 and x not in UNSHARED]
    stem = '/'.join(re.sub(r'\.\w+(\.\w+)?$', '', path).split('/')[-2:])
    if re.search(r'(^|/)(views?|templates?|partials?|components?|layouts?|includes?|shared|common)/', path, re.I) and '/' in stem:
        names.append(stem)
    return names[:8]


def who_uses(st, repo, names, timeout):
    """One search for all names -> {name: [(file, line text)]}, or None when it takes too long"""
    if not names:
        return {}
    try:
        p = subprocess.run(['git', '-c', 'core.fsmonitor=false', '-c', 'core.quotepath=false', '-C', os.path.join(st.root, repo), 'grep', '-nIwF'] + [y for n in names for y in ('-e', n)] +
                           ['--', '.', ':!*.min.js', ':!*/vendor/*', ':!*/node_modules/*'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    found = {n: [] for n in names}
    for row in p.stdout.decode('utf-8', 'replace').split('\n'):
        m = re.match(r'^(.*?):\d+:(.*)$', row)
        for n in names if m else ():
            if n in m.group(2) and re.search(r'(?<!\w)%s(?!\w)' % re.escape(n), m.group(2)):
                found[n].append((os.path.normpath(os.path.join(repo, m.group(1))), m.group(2)))
    return found


def shared(path, names, found):
    """Which of these names other files use -> [(name, [files])]"""
    out = []
    for n in names:
        rows = [x for x in found[n] if x[0] != path and not x[0].startswith(STORE)]
        users = sorted(set(f for f, _ in rows))
        if any(re.search(r'\b(?:function|def|func|fn)\s+&?%s\b' % re.escape(n), text) for _, text in rows):
            continue  # defined in several files: the name alone does not tell who uses this one
        if len(users) > ('/' in n):  # a template used in one place is not shared
            out.append((n, users))
    return out


def uses(n, users):
    return '`%s` is also used by %d other file%s: %s%s' % (n, len(users), '' if len(users) == 1 else 's', ', '.join(users[:5]), ' ...' if len(users) > 5 else '')


def leads(path, before, after):
    """Changed lines that often carry a hole -> [text]. Hints for a reader, not findings. A secret is never printed."""
    if re.search(r'\.min\.(js|css)$|(^|/)(vendor|node_modules)/|\.(lock|svg|map)$', path):
        return []
    old, new = before.split('\n'), after.split('\n')
    out, was, now = [], set(x.strip() for x in old), set(x.strip() for x in new)
    prose = re.search(r'\.(md|txt|rst|csv|css|scss)$', path, re.I)
    for tag, a, b, c, d in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        for i in range(c, d) if tag in ('insert', 'replace') else ():
            t = new[i].strip()
            if not t or t in was:
                continue
            if SECRET.search(t) or ASSIGNED.search(t):
                out.append((0, '%d possible secret (text not shown)' % (i + 1)))
            elif not prose and not re.match(r'(//|#|\*|/\*|<!--)', t):
                kind = next((n for n, (_, rx) in enumerate(LEADS) if rx.search(t)), None)
                if kind is not None:
                    out.append((kind + 1, '%d %s: %s' % (i + 1, LEADS[kind][0], t[:120])))
        for i in range(a, b) if tag in ('delete', 'replace') and not prose else ():
            t = old[i].strip()
            if t and t not in now and GUARD.search(t) and not SECRET.search(t) and not ASSIGNED.search(t) and not re.match(r'(//|#|\*|/\*|<!--)', t):
                out.append((0.5, '%s a check was removed or changed (old line %d): %s' % (min(c + 1, len(new)), i + 1, t[:120])))
    rows = []
    for k in sorted(set(k for k, _ in out)):
        some = [x for q, x in out if q == k]
        rows += ['look: line ' + x for x in some[:3]] + (['look: and lines %s' % ', '.join(x.split()[0] for x in some[3:40]) + (' and %d more' % (len(some) - 40) if len(some) > 40 else '')] if len(some) > 3 else [])
    return rows


def review_base(st, r, base):
    """Commit to compare with: the given one, else HEAD, else where this branch left the default branch if nothing is uncommitted."""
    if not base and not (st.git(r, 'status', '--porcelain', '-uno') or '').strip() and not (st.git(r, 'ls-files', '-o', '--exclude-standard') or '').strip():
        base = next((x for x in ('origin/HEAD', 'origin/main', 'origin/master') if st.git(r, 'rev-parse', '-q', '--verify', x)), None)
    base = base or 'HEAD'
    return base, (st.git(r, 'merge-base', base, 'HEAD') or base).strip()


def cmd_review(st, args):
    args = list(args)
    session, base = ' '.join(take(args, '--session')), (take(args, '--base') or [''])[0]
    sc, bad, seen = load_scope(st, session), 0, 0
    print('Request: ' + sc['request'] if sc else 'No scope set: every opened place is listed.')
    given = base
    for r in here_repos(st, args):
        named, base = review_base(st, r, given)
        out = st.git(r, 'diff', '--name-only', '--no-renames', '--relative', base, '--')
        if named != 'HEAD':
            print('%s: compared with where this branch left %s' % (r, named))
        if out is None:
            print('%s: cannot compare with %s' % (r, named))
            bad += 1
            continue
        added = st.git(r, 'ls-files', '-o', '--exclude-standard')
        if added is None:
            print('%s: new files could not be listed' % r)
        added = set(x for x in (added or '').split('\n') if x)
        files, quiet = [], []
        for f in [x for x in out.split('\n') if x] + sorted(added):
            path = os.path.normpath(os.path.join(r, f))
            if path.startswith(STORE + os.sep):
                continue
            full = os.path.join(st.root, path)
            if os.path.isfile(full):
                with open(full, 'rb') as h:
                    if os.path.getsize(full) > 2000000 or b'\0' in h.read(8000):
                        seen += 1
                        print(path + '\n    not read: binary or over 2 MB')
                        continue
            before = '' if f in added else st.git(r, 'show', '%s:./%s' % (base, f)) or ''
            after = '\n'.join(st.read(path) or [])
            before = '\n'.join(x.rstrip() for x in before.split('\n'))
            seen += 1
            rows = []
            for p in opened(st, path, before, after):
                ok = allowed(sc, p)
                bad += not ok
                rows.append(('opened, in scope: ' if ok else 'OPENED OUTSIDE THE SCOPE: ') + tell(p))
            if sc and sc['files'] and not any(path == x or path.startswith(x + '/') for x in sc['files']):
                rows.append('file outside the scope')
                bad += 1
            names = changed_names(path, before, after) if before else []
            at = len(rows)
            near = [e for e in st.entries if any(s[0] == path for s in e['src'])]
            st.follow(near)
            rows += ['re-read: %s · %s' % (e['id'], e['title']) for e in near if any(s[0] == path and st.state(e['id'], s)[0] in ('CHANGED', 'MISSING') for s in e['src'])]
            rows += leads(path, before, after)
            files.append((path, f in added, names, rows, at))
        names = sorted(set(n for x in files for n in x[2]))
        found = who_uses(st, r, names, 100)
        for path, new, names, rows, at in files:
            rows[at:at] = ['who uses this could not be searched in time: ' + ', '.join(names)] * bool(names) if found is None else ['shared: ' + uses(*x) for x in shared(path, names, found)]
            if rows:
                print(path + (' (new)' if new else '') + ''.join('\n    ' + x for x in rows))
            else:
                quiet.append(path + (' (new)' if new else ''))
        if quiet:
            print('nothing noticed in: %s%s' % (', '.join(quiet[:25]), ' and %d more' % (len(quiet) - 25) if len(quiet) > 25 else ''))
    if os.path.isdir(st.dir):
        st.save()
    print('%d changed files, %d findings outside the scope. `look` lines are leads for the security check, not findings; a file without one still has to be read.' % (seen, bad))
    return 1 if bad else 0


def cmd_init(args):
    root = os.path.abspath(os.path.expanduser(args[0] if args else '.'))
    d = os.path.join(root, STORE)
    old = os.path.isdir(os.path.join(d, 'entries'))
    os.makedirs(os.path.join(d, 'entries'), exist_ok=True)
    copy = os.path.join(d, 'logic.py')
    if os.path.abspath(__file__) != copy:
        shutil.copyfile(os.path.abspath(__file__), copy)
    print('%s %s' % ('Refreshed' if old else 'Created', d))
    return 0


def session_file(data, ext):
    return os.path.join(tempfile.gettempdir(), 'code-mate-%s.%s' % (re.sub(r'\W', '', str(data.get('session_id', '')))[:64], ext))


def hook_touch(data):
    """PostToolUse: note the edited file and say nothing."""
    path = (data.get('tool_input') or {}).get('file_path')
    d = find_store(os.path.dirname(path)) if path and os.path.isabs(path) else None
    if d and os.path.isdir(os.path.join(d, 'entries')) and not os.path.realpath(path).startswith(os.path.realpath(d) + os.sep):
        with open(session_file(data, 'touched'), 'a', encoding='utf-8') as f:
            f.write(json.dumps([d, path]) + '\n')


def ask(reason):
    print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': 'ask', 'permissionDecisionReason': reason}}, ensure_ascii=False))


def hook_before(data):
    """PreToolUse: ask the user before an edit opens something closed on purpose. Silent for every other edit."""
    t = data.get('tool_input') or {}
    if t.get('command') is not None:  # setting a scope that opens something: approve the list once
        words = shlex.split(t['command'])
        i = next(k for k, w in enumerate(words) if w.endswith('logic.py'))
        if words[i + 1] != 'scope':
            return
        rest = [w for w in words[i + 2:]]
        d = find_store(data.get('cwd') or os.getcwd())
        m = re.search(r'(?:^|[;&|]\s*)cd\s+("[^"]+"|\'[^\']+\'|\S+)', t['command'])
        if m:
            os.chdir(os.path.join(data.get('cwd') or '.', os.path.expanduser(m.group(1).strip('"\''))))
            d = find_store(os.getcwd())
        elif data.get('cwd'):
            os.chdir(data['cwd'])
        names = take(rest, '--open')
        if not d or not names:
            return
        st = Store(d)
        take(rest, '--session'), take(rest, '--files')
        places = scope_places(st, names)[0]
        ask('%s\n%s\n%s\n(%d)' % (st.question, ' '.join(rest), '\n'.join('- ' + tell(p) for p in places), len(places)))
        return
    path = t.get('file_path')
    d = find_store(os.path.dirname(path)) if path and os.path.isabs(path) else None
    if not d or not os.path.isfile(path) or not os.path.isdir(os.path.join(d, 'entries')):
        return
    st = Store(d)
    rel = st.rel(path)
    if not st.marks and not any(e['keep'] and any(s[0] == rel for s in e['src']) for e in st.entries):
        return
    with open(path, encoding='utf-8', errors='replace') as f:
        before = f.read()
    after = before
    if 'content' in t:
        after = t['content']
    for x in t.get('edits') or ([t] if 'old_string' in t else []):
        if x.get('old_string'):
            after = after.replace(x['old_string'], x.get('new_string', ''), -1 if x.get('replace_all') else 1)
    sc = load_scope(st, data.get('session_id'))
    rows = [p for p in opened(st, rel, before, after) if not allowed(sc, p)]
    if rows:
        ask('%s\n%s' % (st.question, '\n'.join('- ' + tell(p) for p in rows[:10])) + ('\n(+%d)' % (len(rows) - 10) if len(rows) > 10 else ''))


def hook_stop(data):
    """Stop: one summary for all files edited since the last one. Silent when nothing needs attention."""
    queue, memo = session_file(data, 'touched'), session_file(data, 'json')
    if data.get('stop_hook_active') or not os.path.exists(queue):
        return
    if any(x.get('type') in ('subagent', 'workflow') for x in data.get('background_tasks') or []):
        return  # still being worked on: a later Stop reports it
    with open(queue, encoding='utf-8') as f:
        touched = sorted(set(tuple(json.loads(x)) for x in f if x.strip()))
    os.remove(queue)
    told = {'entries': [], 'files': [], 'shared': []}
    if os.path.exists(memo):
        with open(memo, encoding='utf-8') as f:
            told = dict(told, **json.load(f))
    stale, fresh, common, budget = [], [], [], time.time() + 12
    for d in sorted(set(x[0] for x in touched)):
        st = Store(d)
        files = set(st.rel(p) for x, p in touched if x == d)
        near = [e for e in st.entries if any(s[0] in files for s in e['src'])]
        st.follow(near)
        for e in st.entries:
            name = d + '|' + e['id']
            if any(s[0] in files and st.state(e['id'], s)[0] in ('CHANGED', 'MISSING') for s in e['src']):
                if name not in told['entries']:
                    stale.append((name, '%s · %s' % (e['id'], e['title'])))
            elif name in told['entries'] and not st.bad(e):
                told['entries'].remove(name)  # brought up to date: a later change is news again
        for f in sorted(files):
            repo = st.repo(f)
            if time.time() > budget or not repo or st.read(f) is None:
                continue
            before = st.git(repo, 'show', 'HEAD:./' + os.path.relpath(f, repo))
            if before is None:
                continue  # a new file: nothing used it before
            before = '\n'.join(x.rstrip() for x in before.split('\n'))
            names = changed_names(f, before, '\n'.join(st.read(f)))
            for n, users in shared(f, names, who_uses(st, repo, names, 4) or {x: [] for x in names}):
                name = '%s|%s|%s' % (d, f, n)
                left = [u for u in users if u not in files]
                if left and name not in told['shared']:
                    common.append((name, uses(n, left)))
        cited = set(s[0] for e in st.entries for s in e['src'])
        for f in sorted(files - cited):
            name = d + '|' + f
            if CODE.search(f) and not NOT_LOGIC.search(f) and st.read(f) is not None and name not in told['files']:
                fresh.append((name, f))
    told['entries'] += [x[0] for x in stale]
    told['files'] += [x[0] for x in fresh]
    told['shared'] += [x[0] for x in common]
    with open(memo, 'w', encoding='utf-8') as f:
        json.dump(told, f)
    if not stale and not fresh and not common:
        return
    more = lambda rows, n: '; '.join(x[1] for x in rows[:n]) + (' and %d more' % (len(rows) - n) if len(rows) > n else '')
    text = 'code-mate, once for the edits so far.'
    if common:
        text += ' Shared code was changed: %s. Check that the request meant these places too. If one of them now behaves differently and nobody asked for it, narrow the change to the requested place, or tell the user.' % more(common, 5)
    if stale:
        text += ' Recorded logic whose source lines changed: %s. If the change is finished, use the code-mate:review skill to re-read these entries and bring them up to date.' % more(stale, 8)
    if fresh:
        text += ' Edited files that no entry covers: %s. Record an entry only if this work revealed a business rule that would be costly to guess wrong, marked partial unless its whole flow was traced. Otherwise record nothing.' % more(fresh, 8)
    text += ' If the work is still in progress or waits for the user, leave this for later and just end the turn.'
    print(json.dumps({'hookSpecificOutput': {'hookEventName': 'Stop', 'additionalContext': text}}, ensure_ascii=False))


def cmd_hook(args):
    """Called by hooks.json. Never fails and never blocks an edit."""
    try:
        data = json.load(sys.stdin)
        {'stop': hook_stop, 'before': hook_before}.get(args[0] if args else '', hook_touch)(data)
    except Exception:
        pass
    return 0


def main():
    cmds = {'list': cmd_list, 'find': cmd_find, 'show': cmd_show, 'file': cmd_file, 'check': cmd_check, 'diff': cmd_diff, 'accept': cmd_accept,
            'closed': cmd_closed, 'scope': cmd_scope, 'review': cmd_review}
    name, args = (sys.argv[1] if len(sys.argv) > 1 else ''), sys.argv[2:]
    if name == 'hook':
        return cmd_hook(args)
    if name == 'init':
        return cmd_init(args)
    if name not in cmds or (name in ('find', 'show', 'file', 'accept') and not args):
        print(__doc__)
        return 2
    d = find_store(os.getcwd())
    if name == 'review' and not d:  # works without a store too: git and the security leads need none
        top = subprocess.run(['git', 'rev-parse', '--show-toplevel'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout.decode().strip()
        if top:
            return cmd_review(Store(os.path.join(top, STORE)), args)
    if not d or not os.path.isdir(os.path.join(d, 'entries')):
        print('No %s folder here or above. Nothing has been learned about this codebase yet: use the code-mate:learn skill.' % STORE)
        return 3
    return cmds[name](Store(d), args)


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    sys.exit(main())
