#!/usr/bin/env python3
"""code-mate: keep what was learned about a codebase tied to exact source lines.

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
                               of them, --risk to keep only the risky files, --all for everything at once

A text that only shifted to other lines is found again and its line numbers are corrected by
show, file, check and diff: nobody has to re-read it.
"""
import difflib, hashlib, json, os, re, shlex, shutil, subprocess, sys, tempfile, time, unicodedata

STORE = '.code-logic'
SRC = re.compile(r'^\s*[-*] `([^`]+):(\d+)-(\d+)`(.*)$')
VERIFY = re.compile(r'^\s*verify:\s*(.+)$', re.I)
KEEP = re.compile(r'^\s*keep:\s*(.+)$', re.I)
PARTIAL = re.compile(r'^\s*confidence:\s*partial\b', re.I)
CODE = re.compile(r'\.(php|phtml|py|rb|js|jsx|ts|tsx|mjs|cjs|vue|svelte|go|rs|java|kt|kts|scala|cs|c|cc|cpp|h|hpp|m|swift|dart|ex|exs|pl|lua|sql|sh)$', re.I)
NOT_LOGIC = re.compile(r'(^|/)(tests?|specs?|__tests__|vendor|node_modules|dist|build)/|\.min\.js$|[._-](test|spec)\.\w+$|(^|/)test_[^/]*$', re.I)
HEAD = re.compile(r'^### ([A-Z][A-Z0-9]*-\d+) · (.+)$')
SECRET = re.compile(r'AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY|gh[pousr]_[A-Za-z0-9]{30,}|sk-[A-Za-z0-9_-]{30,}|xox[abprs]-[A-Za-z0-9-]{20,}|AIza[0-9A-Za-z_-]{35}|[sr]k_live_[A-Za-z0-9]{20,}|eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}')
ASSIGNED = re.compile(r'''(passw(?:or)?d|secret|api_?key|access_?key|auth_?token|private_?key)\w*['"\]]*\s*(?:=>|[:=,])\s*(['"])([^'"\s$<>{}]{8,})\2''', re.I)
ENV_ASSIGNED = re.compile(r'^\s*(?:export\s+)?([A-Z0-9_]*(?:PASSWORD|PASSWD|SECRET|API_KEY|ACCESS_KEY|AUTH_TOKEN|PRIVATE_KEY|DB_PASS)[A-Z0-9_]*)\s*=\s*([^\s#\'"]{8,})')
DUMMY_VAL = re.compile(r'(dummy|example|sample|placeholder|changeme|your[_-]|fake|mock|replace[_-]?me|insert[_-]|todo|test[_-]?key|localhost|12345678|password|secret|\*{4,}|x{4,})', re.I)
ENV_REF = re.compile(r'\b(getenv|os\.environ|process\.env|ENV\[|\$_ENV|\$_SERVER|config\(|env\()|\$\{[A-Za-z_]|\$[A-Z_]{2,}')
SENSITIVE_FILE = re.compile(r'(^|/)\.env(\.[^/]+)?$|(^|/)(id_rsa|id_ed25519|credentials\.json|secrets\.json)$|\.(pem|key|p12|pfx)$', re.I)
SAFE_ENV = re.compile(r'\.(example|sample|template|dist)$', re.I)
NOT_SECRET_FILE = re.compile(r'(^|/)(tests?|specs?|__tests__|fixtures?|mocks?|vendor|node_modules|\.git|\.code-logic|dist|build)/|[._-](test|spec|example|sample)\.\w+$|(^|/)test_[^/]*$|\.(md|txt|rst|lock|svg|png|jpg|jpeg|gif|ico|map|min\.js|min\.css)$', re.I)


def is_dummy(val):
    return not val or len(val) < 8 or bool(DUMMY_VAL.search(val)) or len(set(val)) <= 2 or val.startswith(('http://', 'https://'))


def secret_match(line):
    for m in SECRET.finditer(line):
        if not DUMMY_VAL.search(m.group(0)):
            return True
    if ENV_REF.search(line):
        return False
    m = ASSIGNED.search(line)
    if m and not is_dummy(m.group(3)):
        return True
    m = ENV_ASSIGNED.search(line)
    if m and not is_dummy(m.group(2)):
        return True
    return False


def redact_line(line):
    out = SECRET.sub(lambda m: m.group(0) if DUMMY_VAL.search(m.group(0)) else '<REDACTED:len=%d>' % len(m.group(0)), line)
    if ENV_REF.search(out):
        return out
    out = ASSIGNED.sub(lambda m: m.group(0) if is_dummy(m.group(3)) else m.group(0)[:m.start(3) - m.start(0)] + '<REDACTED:len=%d>' % len(m.group(3)) + m.group(2), out)
    out = ENV_ASSIGNED.sub(lambda m: m.group(0) if is_dummy(m.group(2)) else m.group(0)[:m.start(2) - m.start(0)] + '<REDACTED:len=%d>' % len(m.group(2)), out)
    return out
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


def child_stores(root):
    out = []
    try:
        for entry in sorted(os.listdir(root)):
            if entry.startswith('.'):
                continue
            if os.path.isdir(os.path.join(root, entry, STORE, 'entries')):
                out.append(os.path.join(entry, STORE))
    except OSError:
        pass
    return out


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
                    cur = {'id': m.group(1), 'title': m.group(2), 'ref': name, 'lines': [line], 'src': [], 'partial': False, 'keep': '', 'verify': ''}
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
        ids = [e['id'] for e in self.entries]
        dup = sorted(set(i for i in ids if ids.count(i) > 1))
        if dup:
            sys.exit('ERROR: duplicate IDs: ' + ', '.join(dup))
        for e in self.entries:
            e['verified'] = bool(e['verify']) and self.lock.get('verified', {}).get(e['id'], {}).get('mark') == self.mark(e)

    def mark(self, e):
        """What a verification covers: the statements and the recorded code, not line numbers, `keep:` or `confidence:`"""
        text = [' '.join(x.split()) for x in e['lines'] if x.strip() and not SRC.match(x) and not KEEP.match(x) and not PARTIAL.match(x)]
        return digest(text + sorted(set(self.lock['sources'].get(self.key(e['id'], s), {}).get('hash', '') for s in e['src'])))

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
        if 'verified' in self.lock:
            ids = set(e['id'] for e in self.entries)
            self.lock['verified'] = dict((k, v) for k, v in self.lock['verified'].items() if k in ids)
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
            if rec and now and now != rec['branch'].split('/', 1)[-1] and now != rec['branch']:
                print('NOTE %s: now on branch %s, entries were read on %s' % (r, now, rec['branch']))

    def rel(self, p):
        p = os.path.expanduser(p)
        if not os.path.isabs(p):
            if not os.path.exists(p):  # not below the current directory: take it as relative to the root
                return os.path.normpath(p)
            p = os.path.abspath(p)
        return os.path.relpath(os.path.realpath(p), os.path.realpath(self.root))


NO_DEFAULT = 'git does not say which branch of %s is the default one. Tell it once: `git remote set-head origin <branch>`, or without a remote `git config init.defaultBranch <branch>`.'


def lines_at(st, repo, rev, path):
    text = st.git(repo, 'show', '%s:./%s' % (rev, os.path.relpath(path, repo)))
    return [x.rstrip() for x in text.split('\n')] if text is not None else []


def has_text(lines, a, b, text):
    return any(digest(lines[i:i + b - a + 1]) == text for i in range(len(lines) - (b - a)))


class DefaultBranch(Store):
    """The same entries and lock, but files are read from the default branch. Nothing is checked out."""
    def __init__(self, st):
        self.__dict__ = dict(st.__dict__)
        self.here, self._files, self._refs, self._names, self._tips = st, {}, {}, {}, {}

    def name(self, repo):
        """(remote or '', branch) of the default branch, found from git; None when git does not tell"""
        if repo not in self._names:
            has = lambda x: self.git(repo, 'rev-parse', '-q', '--verify', x) is not None
            local = (self.git(repo, 'for-each-ref', '--format=%(refname:lstrip=2)', 'refs/heads') or '').split()
            far = (self.git(repo, 'for-each-ref', '--format=%(refname:lstrip=2)', 'refs/remotes') or '').split()
            remotes = sorted(set(x.split('/')[0] for x in far), key=lambda x: (x != 'origin', x))
            found = None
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

    def tip(self, repo):
        """Ref with the newest code of the default branch: the local branch when it has merges that are not pushed yet"""
        if repo not in self._tips:
            remote, branch = self.name(repo) or ('', '')
            ref = '%s/%s' % (remote, branch) if remote else branch
            if remote:
                ids = [(self.git(repo, 'rev-parse', '-q', '--verify', x) or '').strip() for x in ('refs/heads/' + branch, ref)]
                if ids[0] and ids[0] != ids[1] and self.git(repo, 'merge-base', '--is-ancestor', ids[1], ids[0]) is not None:
                    ref = branch
            self._tips[repo] = ref or None
        return self._tips[repo]

    def ref(self, repo):
        """Where to read the default branch, or None when it is checked out or unknown (see `aside`)."""
        if repo not in self._refs:
            name = self.name(repo)
            now = (self.git(repo, 'branch', '--show-current') or '').strip()
            self._refs[repo] = self.tip(repo) if name and now != name[1] else None
        return self._refs[repo]

    def unknown(self, path):
        repo = self.repo(path)
        return bool(repo) and not self.name(repo)

    def aside(self, path):
        """The checked-out code is not the default branch, or nobody can tell: it must not become an entry"""
        return bool(self.ref_of(path)) or self.unknown(path)

    def committed(self, path):
        """Lines on the default branch as committed, also while it is checked out with other edits"""
        repo = self.repo(path)
        return lines_at(self, repo, self.tip(repo), path) if repo and self.tip(repo) else []

    def ref_of(self, path):
        repo = self.repo(path)
        return self.ref(repo) if repo else None

    def read(self, path):
        ref = self.ref_of(path)
        if not ref:
            return self.here.read(path)
        if path not in self._files:
            text = self.git(self.repo(path), 'show', '%s:./%s' % (ref, os.path.relpath(path, self.repo(path))))
            self._files[path] = None if text is None else [x.rstrip() for x in text.split('\n')]
        return self._files[path]

    def standing(self, e, path=None):
        """'old': the default branch no longer matches the entry; 'branch': only the checked-out branch differs;
        'edit': the default branch is checked out and its code differs; 'ok'"""
        src = [s for s in e['src'] if path in (None, s[0])]
        if any(self.state(e['id'], s)[0] in BAD for s in src):
            return 'old' if any(self.ref_of(s[0]) for s in src) else 'branch' if any(self.unknown(s[0]) for s in src) else 'edit'
        return 'branch' if any(self.here.state(e['id'], s)[0] in BAD for s in src) else 'ok'


def tags(e):
    return (' [PARTIAL]' if e['partial'] else '') + (' [VERIFIED]' if e['verified'] else ' [NOT VERIFIED]' if e['verify'] else '')


def label(e):
    return '%s · %s (%s)%s' % (e['id'], e['title'], e['ref'], tags(e))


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
        print('  %s · %s%s' % (e['id'], e['title'], tags(e) and ' ' + tags(e)))
    asked = [e for e in st.entries if e['verify']]
    if asked:
        print('%d of %d entries with a `verify:` line are verified' % (sum(e['verified'] for e in asked), len(asked)))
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


WAITING = re.compile(r'^- `(.+):(\d+)-(\d+)` on (\S+) \((\w+), (\w+)\): (.+)$')


def landed(st, main, row):
    """'' = still only on its branch, else why the rule can be looked at. Merge, squash and rebase, wherever they were made."""
    f, a, b, branch, commit, text = row
    r = st.repo(f)
    ref = main.tip(r) if r else None
    if not ref:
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


def waiting(st, fetch=False):
    """[{line, rule, where, branch, now}] now: '' = still waiting, else why it can be looked at"""
    path, out = os.path.join(st.dir, 'waiting.md'), []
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
        out.append({'line': m.group(0), 'rule': m.group(7), 'where': '%s:%d-%d' % (f, a, b), 'branch': branch, 'now': now,
                    'note': NO_DEFAULT % st.repo(f) if main.unknown(f) else ''})
    return out


def fetch_default(st, repo, name):
    """A merge made on a website is only visible after a fetch. At most once an hour, never asks for a password, failure is silent."""
    if not name or not name[0]:
        return
    full = os.path.realpath(os.path.join(st.root, repo))
    stamp = os.path.join(tempfile.gettempdir(), 'code-mate-%s.fetch' % hashlib.sha256(full.encode()).hexdigest()[:16])
    try:
        if os.path.exists(stamp) and time.time() - os.path.getmtime(stamp) < 3600:
            return
        write(stamp, '')
        subprocess.run(['git', '-c', 'gc.auto=0', '-c', 'maintenance.auto=false', '-C', full, 'fetch', '--quiet', '--no-tags', '--no-recurse-submodules', name[0], name[1]],
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10,
                       env=dict(os.environ, GIT_TERMINAL_PROMPT='0'), start_new_session=True)
    except (OSError, subprocess.TimeoutExpired):
        pass


def remind(rows):
    ready = sum(1 for x in rows if x['now'])
    if ready:
        print('WAITING LIST: %d of %d rules seem to be merged now (`wait` lists them). Finish the task first, then ask the user ONCE in this conversation '
              'whether to record them. Record none of them before a yes.' % (ready, len(rows)))


def cmd_wait(st, args):
    args, path = list(args), os.path.join(st.dir, 'waiting.md')
    at, drop = take(args, '--at'), take(args, '--drop')
    rows = waiting(st)
    if drop:
        if any(not n.isdigit() or not 1 <= int(n) <= len(rows) for n in drop):
            sys.exit('There are %d waiting rules' % len(rows))
        rows = [x for i, x in enumerate(rows, 1) if str(i) not in drop]
    elif at:
        m = re.match(r'^(.+):(\d+)-(\d+)$', at[0])
        f = st.rel(m.group(1)) if m else ''
        lines, a, b = (st.read(f) or []) if m else [], int(m.group(2)) if m else 0, int(m.group(3)) if m else 0
        rule = ' '.join(' '.join(args).split())
        if not rule or not 1 <= a <= b <= len(lines):
            sys.exit('wait needs the rule in words and --at PATH:START-END')
        if SECRET.search(rule):
            sys.exit('ERROR: the rule seems to contain a secret. Remove the value.')
        main = DefaultBranch(st)
        if not main.aside(f):
            sys.exit('The default branch is checked out: record an entry instead.')
        if has_text(main.committed(f), a, b, digest(lines[a - 1:b])):
            sys.exit('These lines are already on the default branch. Cite the lines that this branch changed. If the rule is true there too, record an entry instead.')
        r = st.repo(f)
        branch = (st.git(r, 'branch', '--show-current') or '').strip() or 'HEAD'
        line = '- `%s:%d-%d` on %s (%s, %s): %s' % (f, a, b, branch, (st.git(r, 'rev-parse', '--short=9', 'HEAD') or 'none').strip(), digest(lines[a - 1:b]), rule)
        rows = [x for x in rows if x['rule'] != rule] + [{'line': line, 'rule': rule, 'where': '%s:%d-%d' % (f, a, b), 'branch': branch, 'now': '', 'note': NO_DEFAULT % r if main.unknown(f) else ''}]
    if drop or at:
        write(path, '# Waiting for the merge\n\nRules that exist only on a branch. Written by `logic.py wait`.\n\n' + ''.join(x['line'] + '\n' for x in rows))
    for i, x in enumerate(rows, 1):
        print('%d. %s  (%s, %s) [%s]' % (i, x['rule'], x['where'], x['branch'], x['now'] or 'waiting'))
    for note in sorted(set(x['note'] for x in rows if x['note'])):
        print(note)
    if not rows:
        print('Nothing is waiting.')
    elif any(x['now'] for x in rows):
        print('Ask the user before recording. After a yes, for those not marked [waiting]: read the code on the default branch, record the rule as an entry, then wait --drop N.')
    return 0


def print_code(st, e, room=160):
    """The cited lines as they are in the checked-out files, long lines and secrets cut"""
    for s in e['src']:
        code, why = st.state(e['id'], s)[:2]
        lines = st.read(s[0]) or []
        print(('\n%s:%d-%d [%s] %s' % (s + (code, why))).rstrip())
        for n in range(s[1], min(len(lines), s[2], s[1] + max(room, 0) - 1) + 1) if code == 'OK' else ():
            y = lines[n - 1]
            print('%5d  %s' % (n, '(line hidden: possible secret)' if SECRET.search(y) or ASSIGNED.search(y) else y[:300]))
        if code == 'OK' and room < s[2] - s[1] + 1:
            print('       ... (cut: open the file for the rest)')
        room -= s[2] - s[1] + 1 if code == 'OK' else 0
    if not e['src']:
        print('[NO SOURCE] nothing ties this entry to code: treat it as unconfirmed')


INDEX_TOOLS = 'codebase-memory-mcp__'
NEXT = ('Next, the code index, not grep: list_projects; this repository not listed -> index_repository(repo_path=<its path on the computer>); '
        'then search_graph(project, query="%s") or search_code(project, pattern="<word>").\n'
        'Tools end in ' + INDEX_TOOLS + '<name> (Claude Code, or ToolSearch "+codebase-memory") or mcp_codebase-memory-mcp_<name> (Antigravity).')
RECORD = ('If this finds a cause or a rule, record it before answering: on the default branch a short entry with `confidence: partial (ask)`, '
          'then accept ID and add these words to terms.md; on another branch `wait`.')


def next_calls(query):
    print(NEXT % ' '.join(query).replace('"', "'"))


def cmd_find(st, args):
    full_text, args = '--read' in args, [a for a in args if a != '--read']
    if not args:
        sys.exit('find needs words')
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
    top = [r[4] for r in full[:2]] if full_text else []
    if top:
        followed(st, top)
        top = pick(st, [e['id'] for e in top])
        for e in top:
            print(label(e) + '\n' + '\n'.join(x for x in e['lines'][1:] if x.strip() and not SRC.match(x) and not VERIFY.match(x)))
            print_code(st, e)
            print()
        if len(full) > len(top):
            print('More entries (show ID):')
    for r in (full or rows)[len(top):15]:
        print(label(r[4]) + ('  [SOURCE CHANGED]' if st.bad(r[4]) else ''))
    notes = [n for n in st.notes if all(any(w in plain(n[2]) for w in g) for g in words)][:8]
    for name, n, line in notes:
        print('note %s:%d  %s' % (name, n, line.strip()[:220]))
    late = waiting(st, True)
    soon = [x for x in late if all(any(w in plain(x['rule']) for w in g) for g in words)][:5]
    for x in soon:
        print('%s %s: %s (%s)' % ('waiting list, seems merged from' if x['now'] else 'only on branch', x['branch'], x['rule'], x['where']))
    remind(late)
    if not rows and not notes and not soon:
        print('Nothing recorded for these words. That does not mean the logic does not exist: research the code.')
        if st.entries:
            print('Entries are written like this: "%s". Words in that language may find one.' % st.entries[0]['title'])
        next_calls(args)
        print(RECORD)
        return 1
    return 0


def followed(st, entries):
    for x in st.follow(entries):
        print('LINES UPDATED ' + x)


def cmd_show(st, args):
    base = DefaultBranch(st) if '--default' in args else None
    args = [a for a in args if a != '--default']
    followed(st, pick(st, args))
    for e in pick(st, args):
        print('\n'.join(e['lines']).rstrip() + '\n\nSources now:')
        st.report(e, True)
        if e['verified']:
            rec = st.lock['verified'][e['id']]
            print('  verified by a second reader on %s%s' % (rec['date'], ''.join(', %s at %s' % (r, c[:9]) for r, c in sorted(rec['on'].items()))))
        elif e['verify']:
            print('  NOT VERIFIED: no second reader has checked this version')
        repos = set(st.repo(s[0]) for s in e['src'])
        for r in sorted(x for x in repos if x):
            rec = st.lock['repos'].get(r)
            if rec:
                print('  read on %s: branch %s, commit %s' % (r, rec['branch'], rec['commit'][:9]))
        st.branch_notes(repos)
        for s in e['src'] if base else ():
            lines, ref = base.read(s[0]), base.ref_of(s[0]) or 'the checked-out branch'
            code, why, new, _ = base.state(e['id'], s)
            near = re.search(r'around line (\d+)', why)
            a = new or (int(near.group(1)) if near else s[1])
            print('\n%s on %s [%s]%s' % (s[0], ref, code, '' if lines else ' not there'))
            for n in range(max(1, a - 8), min(len(lines), a + min(s[2] - s[1], 80) + 8) + 1) if lines and code not in ('OK', 'MOVED') else ():
                y = lines[n - 1]
                print('%5d  %s' % (n, redact_line(y)[:300] if secret_match(y) else y[:300]))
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


def cmd_health(st, args):
    followed(st, st.entries)
    ok = changed = missing = moved = no_source = 0
    for e in st.entries:
        codes = [st.state(e['id'], s)[0] for s in e['src']]
        if not codes:
            no_source += 1
        elif 'MISSING' in codes:
            missing += 1
        elif 'CHANGED' in codes or 'NEW' in codes:
            changed += 1
        elif 'MOVED' in codes:
            moved += 1
        else:
            ok += 1
    partial = sum(1 for e in st.entries if e['partial'])
    verified = sum(1 for e in st.entries if e['verified'])
    unverified = sum(1 for e in st.entries if e['verify'] and not e['verified'])
    w = waiting(st, fetch=False)
    merged = sum(1 for x in w if x['now'])
    files = [f for f in ('style.md', 'closed.md', 'terms.md', 'map.md') if os.path.exists(os.path.join(st.dir, f))]
    print('store: %s' % st.dir)
    print('entries: %d (%d ok, %d changed, %d missing, %d moved, %d without source)' % (len(st.entries), ok, changed, missing, moved, no_source))
    print('quality: %d partial, %d verified, %d not verified' % (partial, verified, unverified))
    print('waiting: %d rules (%d merged) | files: %s' % (len(w), merged, ', '.join(files) if files else 'none'))
    return 0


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
    moved, here, there = args == ['--moved'], '--here' in args, '--default' in args
    args = [a for a in args if a not in ('--here', '--default')]
    main = DefaultBranch(st)
    if there:
        st, now = main, st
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
            if not (moved or here) and main.unknown(path):
                sys.exit('%s: nothing was recorded for this entry. %s Only if the user confirms that the checked-out code is what entries should describe: accept %s --here' % (e['id'], NO_DEFAULT % main.repo(path), e['id']))
            if not (moved or here or there) and main.ref_of(path):
                if not has_text(main.read(path) or [], a, b, digest(lines[a - 1:b])):
                    sys.exit('%s: %s:%d-%d is different on %s, and entries describe that branch. Nothing was recorded for this entry. Read it with `show %s --default`, correct the entry, then `accept %s --default`. '
                             'If the rule exists only on this branch, take it out of the entries and use `wait` until it is merged.' % (e['id'], path, a, b, main.ref_of(path), e['id'], e['id']))
            if new:
                st.shift(e, s, new)
            else:
                st.put(e['id'], path, a, b)
            touched.add(st.repo(path))
            count += 1
    st.load()
    view = st if here or there else DefaultBranch(st)
    for r in (x for x in touched if x):
        # Advance the commit only when every source of the repository matches; otherwise diff would hide older changes.
        if all(view.state(e['id'], s)[0] in ('OK', 'MOVED') for e in st.entries for s in e['src'] if st.repo(s[0]) == r):
            ref = None if here else main.ref(r)
            c, b = st.git(r, 'rev-parse', ref or 'HEAD'), ref or st.git(r, 'rev-parse', '--abbrev-ref', 'HEAD')
            if c:
                st.lock['repos'][r] = {'branch': (b or '').strip(), 'commit': c.strip()}
    st.save()
    print('Recorded %d sources.' % count)
    return 0


BRIEF = """# Questions about this codebase

Answer each question from the code alone. Change no files. Do not open any `%s` folder, run `logic.py` or use a code-mate skill:
they hold an earlier answer, and yours is only useful if it is independent.

Follow the whole path for each question: entry points, conditions, every writer and reader of the data, and what the user gets.
Then look for what breaks your answer: another way in, a session or value kept from before, an admin tool, a job, a webhook, an older API.
The starting points named in a question are not a complete list.

## Code to read

%s

## Questions

%s

## Answer

For each ID, at most 10 lines: the rule, then each condition and exception, with `path:line`. Say what you could not check. Never print a password, key or token.
"""
AT_COMMIT = """

Read exactly these commits: `git -C <folder> show <commit>:./<path> | cat -n` and `git -C <folder> grep -n <text> <commit>`. Files on disk and a code
index can show another branch: use them to find places, not as proof."""
BATCH = 6


def commits(st, main, repos):
    """Commit of the default branch for each repository; one without a known default branch is left out"""
    rows = ((r, (st.git(r, 'rev-parse', '-q', '--verify', main.ref(r) or 'HEAD') or '').strip()) for r in repos if r and main.name(r))
    return dict(x for x in rows if x[1])


def unproven(st, main, e, at):
    """Why this entry cannot be verified at these commits, or ''. Code of an unmerged branch or an uncommitted edit never passes."""
    if not e['verify']:
        return 'no `verify:` line with a question'
    if not e['src']:
        return 'no source'
    for s in e['src']:
        r, rec = st.repo(s[0]), st.lock['sources'].get(st.key(e['id'], s))
        if not rec:
            return '%s:%d-%d is not recorded: accept %s first' % (s + (e['id'],))
        if r and not main.name(r):
            return NO_DEFAULT % r
        lines = (lines_at(st, r, at[r], s[0]) if r in at else []) if r else st.read(s[0]) or []
        if not has_text(lines, s[1], s[2], rec['hash']):
            return '%s:%d-%d as recorded is not committed on the default branch%s' % (s + (' (%s)' % at[r][:9] if r in at else '',))
    return ''


def cmd_verify(st, args):
    done, again = '--done' in args, '--again' in args
    args = [a.upper() for a in args if a not in ('--done', '--again')]
    if done and not args:
        sys.exit('verify --done needs the IDs')
    followed(st, pick(st, args) if args else [e for e in st.entries if e['verify']])
    main, seen = DefaultBranch(st), st.lock.setdefault('verified', {})
    sel = pick(st, list(dict.fromkeys(args))) if args else [e for e in st.entries if e['verify'] and (again or not e['verified'])]
    if done:
        for e in sel:
            asked = seen.get(e['id'], {}).get('asked')
            if asked is None:
                sys.exit('%s: no second reader was asked since the last verification. Run `verify %s` first. Nothing was recorded.' % (e['id'], e['id']))
            repos = set(st.repo(s[0]) for s in e['src'])
            at = dict(commits(st, main, repos - set(asked)), **asked)  # the commits that were read
            why = unproven(st, main, e, at)
            if why:
                sys.exit('%s: %s. Nothing was recorded.' % (e['id'], why))
            e['on'] = dict((r, at[r]) for r in repos if r)
        for e in sel:
            seen[e['id']] = {'mark': st.mark(e), 'on': e['on'], 'date': time.strftime('%Y-%m-%d')}
        st.save()
        print('Verified: ' + ', '.join(e['id'] for e in sel))
        return 0
    at, ready = commits(st, main, sorted(set(x for x in (st.repo(s[0]) for e in st.entries for s in e['src']) if x))) if sel else {}, []
    for e in sel:
        why = 'verified, and nothing changed since' if e['verified'] and not again else unproven(st, main, e, at)
        body = '\n'.join(x for x in e['lines'] if not VERIFY.match(x) and not SRC.match(x))
        told = [n for n in re.findall(r'(?<![\w/.-])\d+(?![\w/-])', e['verify']) if re.search(r'(?<!\w)%s(?!\w)' % n, body)]
        if not why and told:
            why = 'the question gives away a value of the answer (%s): ask openly' % ', '.join(told)
        if why:
            print('%s left out: %s' % (e['id'], why))
        else:
            ready.append(e)
    now, later = ready[:BATCH], ready[BATCH:]
    if not now:
        print('Nothing to verify.')
        return 0
    where = '\n'.join('- `%s` at commit `%s`' % (os.path.normpath(os.path.join(st.root, r)), c[:12]) for r, c in sorted(at.items()))
    fd, path = tempfile.mkstemp('.md', 'code-mate-verify-')
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        f.write(BRIEF % (STORE, where + AT_COMMIT if where else '- `%s`' % st.root, '\n'.join('- **%s**: %s' % (e['id'], e['verify']) for e in now)))
    for e in now:
        seen[e['id']] = dict(seen.get(e['id'], {}), asked=at)
    st.save()
    print('questions: %s (%s)' % (path, ', '.join(e['id'] for e in now)))
    print('1. Start one `code-mate:reader` subagent with model sonnet (Claude Code) or one `research` subagent with model flash (Antigravity), with only this prompt: "Read %s and follow it." No entry, no summary. If neither is available or cannot reach the code: any fresh read-only subagent, never a fork.\n'
          '2. Compare. For all that one says and the other does not, open the lines: the code decides, not the majority. Correct the entry, put what stays open under "Not confirmed", accept it.\n'
          '3. verify %s --done, without the IDs that were not answered. Tell the user in one line what the check changed.\n'
          'No subagents here: do not play the second reader yourself. Leave it NOT VERIFIED and say so once.' % (path, ' '.join(e['id'] for e in now)))
    if later:
        print('%d more after these: verify %s' % (len(later), ' '.join(e['id'] for e in later)))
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
    if not base and not (st.git(r, 'status', '--porcelain', '-uno') or '').strip() and not new_files(st, r):
        base = '/'.join(x for x in DefaultBranch(st).name(r) or () if x)  # the remote one: commits not pushed yet are part of the review
    base = base or 'HEAD'
    return base, (st.git(r, 'merge-base', base, 'HEAD') or base).strip()


LARGE_FILES, LARGE_LINES, PART_LINES, PART_FILES = 60, 1500, 800, 60
SENSITIVE = re.compile(r'pay|bill|invoice|price|order|checkout|subscri|auth|login|sign_?in|session|account|password|admin|permission|role|upload|download|webhook|callback|migrat|cron|batch|jobs?/|routes?\b|middleware', re.I)
NO_REVIEW = re.compile(r'\.min\.(js|css)$|(^|/)(vendor|node_modules)/|\.(lock|svg|map)$', re.I)


def new_files(st, r):
    """Files git does not track yet, without the state that tools keep in hidden folders; None if they cannot be listed"""
    out = st.git(r, 'ls-files', '-o', '--exclude-standard')
    return None if out is None else set(x for x in out.split('\n') if x and not re.search(r'(^|/)\.(?!github/|gitlab/|circleci/|husky/)[^/]+/', x))


def changed_files(st, r, base, session_scope, main):
    """Every changed file with what the script can say about it."""
    out = st.git(r, 'diff', '--name-only', '--no-renames', '--relative', base, '--')
    if out is None:
        return None
    added = new_files(st, r)
    if added is None:
        print('%s: new files could not be listed' % r)
        added = set()
    files, sc = [], session_scope
    for f in sorted(set(x for x in out.split('\n') if x) | added):
        path = os.path.normpath(os.path.join(r, f))
        if path.startswith(STORE + os.sep):
            continue
        x = {'path': path, 'repo': r, 'file': f, 'base': base, 'new': f in added, 'names': [], 'opened': [], 'rows': [], 'rules': {}, 'shared': [], 'lines': 0, 'bad': 0, 'skip': '', 'gone': 0}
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
        x['lines'] = sum(max(b - a, d - c) for tag, a, b, c, d in difflib.SequenceMatcher(None, before.split('\n'), after.split('\n'), autojunk=False).get_opcodes() if tag != 'equal')
        if not os.path.exists(full) and x['lines'] > 40:
            x['gone'], x['lines'] = x['lines'], 1  # deleted: its text is not printed, so it does not count
        x['names'] = changed_names(path, before, after) if before else []
        near = [e for e in st.entries if any(s[0] == path for s in e['src'])]
        st.follow(near)
        x['rules'] = dict((e['id'], main.standing(e, path)) for e in st.entries if any(s[0] == path for s in e['src']))
        x['rows'] += leads(path, before, after)
    names = sorted(set(n for x in files for n in x['names']))
    found = who_uses(st, r, names, 100)
    for x in files:
        if found is None and x['names']:
            x['rows'].insert(0, 'who uses this could not be searched in time: ' + ', '.join(x['names']))
        elif found is not None:
            x['shared'] = shared(x['path'], x['names'], found)
            for n, users in x['shared']:
                for e in st.entries:  # a recorded rule elsewhere that uses the changed code
                    if '/' not in n and not n.isupper() and e['id'] not in x['rules'] and any(s[0] in users and any(re.search(r'(?<!\w)%s(?!\w)' % re.escape(n), y) for y in (st.read(s[0]) or [])[s[1] - 1:s[2]]) for s in e['src']):
                        x['rules'][e['id']] = 'uses ' + n
    return files


def risky(x):
    return bool(x['opened'] or x['shared'] or x['rules'] or SENSITIVE.search(x['path']) or any(not re.match(r'look: (and )?lines?\b[^:]*(browser value:|$)', y) for y in x['rows']))


def in_parts(files):
    """Neighbouring files together, a few parts of about the same size."""
    size = max(PART_LINES, -(-sum(x['lines'] for x in files) // 5))
    most = max(PART_FILES, -(-len(files) // 5))
    parts = [[]]
    for x in files:
        if parts[-1] and (sum(y['lines'] for y in parts[-1]) + x['lines'] > size or len(parts[-1]) >= most):
            parts.append([])
        parts[-1].append(x)
    return parts


INLINE = 12000  # characters: what fits is printed at once, a second call would read the whole conversation again


def print_diff(st, files, session, name):
    """The diff of these files, long lines cut and secrets hidden: printed when short, else in a temporary file"""
    text = []
    for key in sorted(set((x['repo'], x['base']) for x in files)):
        old = [x['file'] for x in files if (x['repo'], x['base']) == key and not x['new'] and not x['gone']]
        for i in range(0, len(old), 100):
            text.append(st.git(key[0], 'diff', '-U3', '--no-color', '--no-ext-diff', '--no-renames', '--relative', key[1], '--', *old[i:i + 100]) or '')
    for x in files:
        if x['new']:
            text.append('new file: %s\n' % x['path'] + '\n'.join('+' + y for y in st.read(x['path']) or []) + '\n')
    lines = []
    for y in ''.join(text).split('\n'):
        if y.startswith(('index ', 'old mode', 'new mode')) or re.match(r'--- (a/|/dev/null)', y):
            continue
        lines.append(redact_line(y)[:400] if secret_match(y) else y if len(y) <= 400 else y[:400] + ' ... (cut)')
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


def common_dir(paths):
    dirs = {}
    for p in paths:
        d = '/'.join(os.path.dirname(p).split('/')[:6]) or '.'
        dirs[d] = dirs.get(d, 0) + 1
    top = sorted(dirs, key=lambda d: -dirs[d])
    return ', '.join('%s (%d)' % (d, dirs[d]) for d in top[:4]) + (' and %d more folders' % (len(top) - 4) if len(top) > 4 else '')


def show_plan(files, chosen, parts, risk):
    n = lambda xs: '%d files, %d changed lines' % (len(xs), sum(x['lines'] for x in xs))
    print('LARGE CHANGE: %s. This is a plan, not the review. Agree on the extent with the user first.' % n(files))
    danger = [x for x in files if risky(x)]
    if not risk:
        print('risky files only (--risk): %s, in %d parts' % (n(danger), len(in_parts(danger)) if danger else 0))
    for i, part in enumerate(parts, 1):
        print('part %d (%s--part %d): %s, %d risky: %s' % (i, '--risk ' if risk else '', i, n(part), sum(1 for x in part if x in danger), common_dir([x['path'] for x in part])))
    for x in files:
        if x['bad']:
            print('opened or outside the scope: %s, %s' % (x['path'], '; '.join(re.sub(r'^.*?: \S+?(:\d+)  .*', r'line\1', y).replace('line:', 'line ') for y in x['opened'] if not y.startswith('opened, in scope'))))
    where = dict((x['path'], i) for i, part in enumerate(parts, 1) for x in part)
    cross = {}
    for x in chosen:
        for name, users in x['shared']:
            other = sorted(set(where[u] for u in users if where.get(u, where[x['path']]) != where[x['path']]))
            if other:
                cross.setdefault(name, 'part %d -> %s' % (where[x['path']], ', '.join(map(str, other))))
    if cross:
        print('changed in one part and used in another: ' + '; '.join('`%s` %s' % y for y in list(cross.items())[:20]) + (' and %d more' % (len(cross) - 20) if len(cross) > 20 else ''))


def cmd_review(st, args):
    args = list(args)
    session, base = ' '.join(take(args, '--session')), (take(args, '--base') or [''])[0]
    number = (take(args, '--part') or [''])[0]
    flags = [a for a in args if a in ('--risk', '--all')]
    args = [a for a in args if a not in flags]
    risk, sc, files, bad = '--risk' in flags, load_scope(st, session), [], 0
    print('Request: ' + sc['request'] if sc else 'No scope set: every opened place is listed.')
    main = DefaultBranch(st)
    for r in here_repos(st, args):
        named, start = review_base(st, r, base)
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
    quiet, trace, rules = [], [], {}
    title = dict((e['id'], e['title']) for e in st.entries)
    for x in chosen if number or risk else files:
        for i, how in x['rules'].items():
            if rules.get(i) != 'old':
                rules[i] = how if how in ('old', 'branch', 'edit') else rules.get(i, how)
        rows = x['opened'] + ['rule %s · %s%s' % (i, title[i], {'ok': '', 'branch': ' (this branch changes its lines)', 'edit': ' (its lines are changed: re-read, then accept)', 'old': ' (OUT OF DATE: learn it again)'}.get(how, ' (%s)' % how)) for i, how in x['rules'].items()] + ['shared: ' + uses(*y) for y in x['shared']] + x['rows'] + (['not read: ' + x['skip']] if x['skip'] else [])
        trace += [n for n in x['names'] if '/' not in n and n not in trace]
        if rows:
            print(x['path'] + (' (new)' if x['new'] else '') + ''.join('\n    ' + y for y in rows))
        else:
            quiet.append(x['path'] + (' (new)' if x['new'] else ''))
    if quiet:
        print('nothing noticed in: %s%s' % (', '.join(quiet[:25]), ' and %d more' % (len(quiet) - 25) if len(quiet) > 25 else ''))
    if trace:
        print('callers, one index query: MATCH (a)-[:CALLS]->(b) WHERE b.name IN [%s] RETURN b.name, a.name, a.file_path LIMIT 200%s' % (', '.join('"%s"' % n for n in trace[:60]), ' (and %d more names)' % (len(trace) - 60) if len(trace) > 60 else ''))
    old = [i for i in rules if rules[i] == 'old']
    if old:
        print('learn again from the default branch: show %s --default, correct, accept ... --default' % ' '.join(old))
    known = [e for e in st.entries if e['id'] in rules and e['id'] not in old]
    text = '\n'.join(label(e) + '\n' + '\n'.join(y for y in e['lines'][1:] if y.strip() and not SRC.match(y) and not VERIFY.match(y)) for e in known)
    if known:
        print('what is known about this code:\n' + text if len(text) <= INLINE // 2 else 'what is known about this code: show ' + ' '.join(e['id'] for e in known))
    elif rules:
        print('every known rule here is out of date')
    remind(waiting(st, True))
    if chosen:
        print_diff(st, chosen, session, '-part' + number if number else '')
    if len(chosen) < len(read):
        print('%d of %d changed files are in this selection.' % (len(chosen), len(read)))
    print('%d changed files, %d findings outside the scope. `look` lines are leads for the security check, not findings; a file without one still has to be read.' % (len(files), bad))
    return 1 if bad else 0


def cmd_init(args):
    root = os.path.abspath(os.path.expanduser(args[0] if args else '.'))
    d = os.path.join(root, STORE)
    old = os.path.isdir(os.path.join(d, 'entries'))
    if not old:
        kids = child_stores(root)
        if kids:
            print('Warning: existing stores in subfolders (%s). Avoid nested stores: run inside a subfolder, or merge them here and remove the subfolder stores.' % ', '.join(kids))
        up = os.path.dirname(root)
        parent = find_store(up) if up != root else None
        if parent and os.path.realpath(parent) != os.path.realpath(d):
            print('Warning: an existing store already exists above at %s. A nested store here will shadow it for edits inside this folder.' % parent)
    os.makedirs(os.path.join(d, 'entries'), exist_ok=True)
    copy = os.path.join(d, 'logic.py')
    if os.path.abspath(__file__) != copy:
        shutil.copyfile(os.path.abspath(__file__), copy)
    print('%s %s' % ('Refreshed' if old else 'Created', d))
    return 0


def is_agy(data):
    return any(k in data for k in ('conversationId', 'toolCall', 'hookEventName', 'continuationActive'))


def hook_tool(data):
    if 'tool_name' in data or 'tool_input' in data:
        return data.get('tool_name', ''), data.get('tool_input') or {}
    call = data.get('toolCall') or {}
    return call.get('name', ''), call.get('args') or {}


def hook_path(t):
    return t.get('file_path') or t.get('Path') or t.get('TargetFile') or t.get('AbsolutePath')


def hook_cmd(t):
    return t.get('command') if t.get('command') is not None else t.get('CommandLine')


def hook_session(data):
    return data.get('session_id') or data.get('conversationId') or ''


LONG_CHAT = 300 * 1024
HANDOFF_TTL = 24 * 3600


def git_root_and_branch(path):
    target = os.path.abspath(path or '.')
    if os.path.isfile(target):
        target = os.path.dirname(target)
    top = subprocess.run(['git', '-C', target, 'rev-parse', '--show-toplevel'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout.decode().strip()
    if not top:
        return target, ''
    branch = subprocess.run(['git', '-C', top, 'rev-parse', '--abbrev-ref', 'HEAD'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout.decode().strip()
    return top, branch


def handoff_file(root, branch=''):
    key = os.path.realpath(root) + '|' + (branch or '')
    return os.path.join(tempfile.gettempdir(), 'code-mate-handoff-%s.json' % hashlib.sha256(key.encode()).hexdigest()[:16])


def load_handoff(root, branch=''):
    path = handoff_file(root, branch)
    if not os.path.exists(path) or time.time() - os.path.getmtime(path) >= HANDOFF_TTL:
        return None
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return None


def save_handoff(root, branch='', request='', scope='', files=None, alerts=None, note=''):
    cur = load_handoff(root, branch) or {'root': os.path.realpath(root), 'branch': branch, 'request': '', 'scope': '', 'files': [], 'alerts': [], 'notes': []}
    if request:
        cur['request'] = request
    if scope:
        cur['scope'] = scope
    if files:
        cur['files'] = sorted(set(cur.get('files', []) + list(files)))[:30]
    if alerts:
        seen = set(cur.get('alerts', []))
        cur['alerts'] = (cur.get('alerts', []) + [a for a in alerts if a not in seen])[:10]
    if note:
        cur['notes'] = (cur.get('notes', []) + [note])[-10:]
    cur['updated'] = time.time()
    with open(handoff_file(root, branch), 'w', encoding='utf-8') as f:
        json.dump(cur, f, ensure_ascii=False)


def cmd_handoff(root, args):
    top, branch = git_root_and_branch(root)
    if '--clear' in args:
        path = handoff_file(top, branch)
        if os.path.exists(path):
            os.remove(path)
        print('Cleared handoff.')
        return 0
    note = ''
    if '--note' in args:
        i = args.index('--note')
        note = ' '.join(args[i + 1:]).strip()
    elif args:
        note = ' '.join(args).strip()
    if note:
        out = subprocess.run(['git', '-C', top, 'status', '--porcelain'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout.decode()
        mod = [line[3:].strip().split(' -> ')[-1] for line in out.splitlines() if len(line) > 3][:30]
        save_handoff(top, branch, files=mod, note=note)
        print('Saved handoff for %s.' % (branch or top))
        return 0
    h = load_handoff(top, branch)
    if not h:
        print('No active handoff for this branch.')
        return 0
    print('handoff: %s (%s)' % (h.get('branch') or '(no git branch)', h.get('root', top)))
    if h.get('request'):
        print('request: %s' % h['request'])
    if h.get('scope'):
        print('scope: %s' % h['scope'])
    if h.get('files'):
        print('files: %s' % ', '.join(h['files']))
    if h.get('alerts'):
        print('alerts: %s' % '; '.join(h['alerts']))
    if h.get('notes'):
        print('notes: %s' % ' | '.join(h['notes']))
    return 0


def session_file(data, ext):
    return os.path.join(tempfile.gettempdir(), 'code-mate-%s.%s' % (re.sub(r'\W', '', str(hook_session(data)))[:64], ext))


def hook_touch(data):
    """PostToolUse: note the edited file and say nothing."""
    path = hook_path(hook_tool(data)[1])
    d = find_store(os.path.dirname(path)) if path and os.path.isabs(path) else None
    if d and os.path.isdir(os.path.join(d, 'entries')) and not os.path.realpath(path).startswith(os.path.realpath(d) + os.sep):
        with open(session_file(data, 'touched'), 'a', encoding='utf-8') as f:
            f.write(json.dumps([d, path]) + '\n')
    if is_agy(data):
        print('{}')


def ask(reason, agy=False):
    if agy:
        print(json.dumps({'decision': 'force_ask', 'reason': reason}, ensure_ascii=False))
    else:
        print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': 'ask', 'permissionDecisionReason': reason}}, ensure_ascii=False))


def hook_before(data):
    """PreToolUse: ask the user before an edit opens something closed on purpose. Silent for every other edit."""
    _, t = hook_tool(data)
    agy = is_agy(data)
    silent = lambda: print('{}') if agy else None
    cmd = hook_cmd(t)
    if cmd is not None:  # setting a scope that opens something: approve the list once
        if 'logic.py' not in cmd or 'scope' not in cmd:
            silent()
            return
        try:
            words = shlex.split(cmd)
        except ValueError:
            silent()
            return
        i = next((k for k, w in enumerate(words) if w.replace('\\', '/').endswith('logic.py')), None)
        if i is None or i + 1 >= len(words) or words[i + 1] != 'scope':
            silent()
            return
        rest = [w for w in words[i + 2:]]
        d = find_store(data.get('cwd') or os.getcwd())
        m = re.search(r'(?:^|[;&|]\s*)cd\s+("[^"]+"|\'[^\']+\'|\S+)', cmd)
        if m:
            os.chdir(os.path.join(data.get('cwd') or '.', os.path.expanduser(m.group(1).strip('"\''))))
            d = find_store(os.getcwd())
        elif data.get('cwd'):
            os.chdir(data['cwd'])
        names = take(rest, '--open')
        if not d or not names:
            silent()
            return
        st = Store(d)
        take(rest, '--session'), take(rest, '--files')
        places = scope_places(st, names)[0]
        ask('%s\n%s\n%s\n(%d)' % (st.question, ' '.join(rest), '\n'.join('- ' + tell(p) for p in places), len(places)), agy=agy)
        return
    path = hook_path(t)
    before = ''
    if path and os.path.isfile(path):
        with open(path, encoding='utf-8', errors='replace') as f:
            before = f.read()
    after = before
    if 'content' in t:
        after = t['content']
    elif 'Content' in t:
        after = (before + t['Content']) if t.get('Append') else t['Content']
    elif 'CodeContent' in t:
        after = (before + t['CodeContent']) if t.get('Append') else t['CodeContent']
    for x in t.get('edits') or ([t] if 'old_string' in t else []):
        if x.get('old_string'):
            after = after.replace(x['old_string'], x.get('new_string', ''), -1 if x.get('replace_all') else 1)
    for x in t.get('Edits') or ([t] if 'Target' in t else []):
        if x.get('Target'):
            after = after.replace(x['Target'], x.get('Replacement', ''))
    for x in t.get('ReplacementChunks') or ([t] if 'TargetContent' in t else []):
        if x.get('TargetContent'):
            after = after.replace(x['TargetContent'], x.get('ReplacementContent', ''), -1 if x.get('AllowMultiple') else 1)
    if path and not NOT_SECRET_FILE.search(path):
        was = set(before.splitlines())
        hits = [(i + 1, redact_line(ln).strip()[:120]) for i, ln in enumerate(after.splitlines()) if ln not in was and secret_match(ln)]
        if hits:
            ask('code-mate: edit would write a possible hardcoded secret to %s (values redacted — use env/secret manager instead):\n%s'
                % (os.path.basename(path), '\n'.join('- line %d: %s' % h for h in hits[:5])), agy=agy)
            return
    d = find_store(os.path.dirname(path)) if path and os.path.isabs(path) else None
    if not d or not os.path.isfile(path) or not os.path.isdir(os.path.join(d, 'entries')):
        silent()
        return
    st = Store(d)
    rel = st.rel(path)
    if not st.marks and not any(e['keep'] and any(s[0] == rel for s in e['src']) for e in st.entries):
        silent()
        return
    sc = load_scope(st, hook_session(data))
    rows = [p for p in opened(st, rel, before, after) if not allowed(sc, p)]
    if rows:
        ask('%s\n%s' % (st.question, '\n'.join('- ' + tell(p) for p in rows[:10])) + ('\n(+%d)' % (len(rows) - 10) if len(rows) > 10 else ''), agy=agy)
    else:
        silent()


def edited(st, path):
    """How many lines differ from the last commit: a small edit is not worth a reminder"""
    repo = st.repo(path)
    old = (st.git(repo, 'show', 'HEAD:./' + os.path.relpath(path, repo)) or '') if repo else ''
    was = set(x.strip() for x in old.split('\n'))
    return sum(1 for x in st.read(path) or [] if x.strip() and x.strip() not in was)


def hook_stop(data):
    """Stop: one summary for all files edited since the last one. Silent when nothing needs attention."""
    agy = is_agy(data)
    silent = lambda: print('{}') if agy else None
    queue, memo = session_file(data, 'touched'), session_file(data, 'json')
    stopped_early = (data.get('stop_hook_active') or data.get('continuationActive')
                     or data.get('fullyIdle') is False
                     or (agy and data.get('terminationReason') not in (None, '', 'NO_TOOL_CALL')))
    transcript = data.get('transcript_path') or data.get('transcriptPath')
    tsize = os.path.getsize(transcript) if transcript and os.path.isfile(transcript) else 0
    req = (data.get('lastUserInput') or '')[:200]
    if stopped_early or not os.path.exists(queue):
        if not stopped_early and tsize >= LONG_CHAT and data.get('cwd'):
            top, branch = git_root_and_branch(data['cwd'])
            save_handoff(top, branch, request=req)
        silent()
        return
    if any(x.get('type') in ('subagent', 'workflow') for x in data.get('background_tasks') or []):
        silent()
        return  # still being worked on: a later Stop reports it
    with open(queue, encoding='utf-8') as f:
        touched = sorted(set(tuple(json.loads(x)) for x in f if x.strip()))
    os.remove(queue)
    told = {'entries': [], 'files': [], 'shared': []}
    if os.path.exists(memo):
        with open(memo, encoding='utf-8') as f:
            told = dict(told, **json.load(f))
    stale, fresh, common, ahead, budget = [], [], [], [], time.time() + 12
    for d in sorted(set(x[0] for x in touched)):
        st = Store(d)
        main = DefaultBranch(st)
        files = set(st.rel(p) for x, p in touched if x == d)
        near = [e for e in st.entries if any(s[0] in files for s in e['src'])]
        st.follow(near)
        for e in st.entries:
            name = d + '|' + e['id']
            if any(s[0] in files and st.state(e['id'], s)[0] in ('CHANGED', 'MISSING') for s in e['src']):
                if name not in told['entries']:
                    (ahead if any(s[0] in files and main.aside(s[0]) for s in e['src']) else stale).append((name, '%s · %s' % (e['id'], e['title'])))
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
            if CODE.search(f) and not NOT_LOGIC.search(f) and st.read(f) is not None and name not in told['files'] and not main.aside(f) and edited(st, f) >= 15:
                fresh.append((name, f))
        top, branch = git_root_and_branch(st.root)
        sc = load_scope(st, hook_session(data)) or {}
        save_handoff(top, branch, request=req, scope=sc.get('request', ''), files=sorted(files), alerts=[x[1] for x in (common + ahead + stale)[:10]])
    if fresh and not (stale or ahead or common):
        if told.get('nudged'):  # on its own this reminder comes once in a session
            fresh = []
        told['nudged'] = True
    told['entries'] += [x[0] for x in stale + ahead]
    told['files'] += [x[0] for x in fresh]
    told['shared'] += [x[0] for x in common]
    if (stale or ahead or fresh or common) and tsize >= LONG_CHAT and not told.get('long_chat'):
        told['long_chat'] = True
        long_note = ' This conversation is getting long (%d KB); a handoff was auto-saved for this branch — open a fresh chat and run `logic.py handoff` to continue cheaply.' % (tsize // 1024)
    else:
        long_note = ''
    with open(memo, 'w', encoding='utf-8') as f:
        json.dump(told, f)
    if not stale and not ahead and not fresh and not common:
        silent()
        return
    more = lambda rows, n: '; '.join(x[1] for x in rows[:n]) + (' and %d more' % (len(rows) - n) if len(rows) > n else '')
    text = 'code-mate, once for the edits so far.'
    if common:
        text += ' Shared code was changed: %s. Check that the request meant these places too. If one of them now behaves differently and nobody asked for it, narrow the change to the requested place, or tell the user.' % more(common, 5)
    if ahead:
        text += ' This branch changes code that recorded rules describe: %s. Make sure that the request meant to change them. Leave the entries as they are: they describe the default branch until this is merged.' % more(ahead, 8)
    if stale:
        text += ' Recorded logic whose source lines changed: %s. If the change is finished, use the `review` (`code-mate:review`) skill to re-read these entries and bring them up to date.' % more(stale, 8)
    if fresh:
        text += ' Edited files that no entry covers: %s. Record an entry only if this work revealed a business rule that would be costly to guess wrong, marked partial unless its whole flow was traced. Otherwise record nothing.' % more(fresh, 8)
    text += long_note + ' If the work is still in progress or waits for the user, leave this for later and just end the turn.'
    if agy:
        print(json.dumps({'decision': 'continue', 'reason': text}, ensure_ascii=False))
    else:
        print(json.dumps({'hookSpecificOutput': {'hookEventName': 'Stop', 'additionalContext': text}}, ensure_ascii=False))


INDEX_QUERY_TOOLS = ('search_graph', 'search_code', 'query_graph', 'trace_path', 'get_code_snippet', 'get_architecture', 'detect_changes')
QUERIES = re.compile(r'codebase-memory-mcp_+(' + '|'.join(INDEX_QUERY_TOOLS) + r')$')
NOT_INDEXED = re.compile(r'(^|/)(\.code-logic|\.claude|\.agents?|\.gemini|node_modules|vendor|logs?|tmp)(/|$)|\.(log|txt|md|json|ya?ml|xml|csv|env|ini|conf|html?|tpl|twig|ejs|hbs|lock)\b', re.I)


TAKES_VALUE = re.compile(r'^(-[ABCmgtTf]|--(include|exclude|exclude-dir|glob|type|max-count|context))$')


def commands(line):
    """The words of each simple command in a shell line"""
    lex = shlex.shlex(line.replace('\\\n', ' ').replace('\n', ' ; '), posix=True, punctuation_chars=';&|()<>')
    lex.whitespace_split = True
    words = []
    try:
        for w in lex:
            if w and not w.strip(';&|()'):
                yield words
                words = []
            else:
                words.append(w)
    except ValueError:
        return  # quoting that cannot be followed: let it run
    yield words


def searched(words):
    """The pattern, if these words search many files the index may know. Reading a pipe or one named file is not that."""
    while words and (words[0] in ('xargs', 'time', 'sudo') or words[0].startswith('-') or re.match(r'\w+=', words[0])):
        words = words[1:]
    if words[:1] == ['git']:
        rest = words[1:]
        while rest[:1] in (['-C'], ['-c']):
            rest = rest[2:]
        if rest[:1] != ['grep']:
            return None
        args = rest[1:]
    elif words and words[0] in ('rg', 'ag', 'ack'):
        args = words[1:]
    elif words and words[0] in ('grep', 'egrep', 'fgrep') and any(re.match(r'-[A-Za-z]*[rR]|--(dereference-)?recursive$', w) for w in words):
        args = words[1:]
    else:
        return None
    found, where, i = None, [], 0
    while i < len(args):
        w = args[i]
        if w in ('<', '>', '>>', '>&'):
            break
        if w in ('-e', '--regexp'):
            found, i = found or ''.join(args[i + 1:i + 2]), i + 2
            continue
        if TAKES_VALUE.match(w):
            where += [] if w.startswith('--exclude') else args[i + 1:i + 2]
            i += 2
            continue
        if w.startswith(('--include=', '--glob=')):
            where.append(w.split('=', 1)[1])
        elif not w.startswith('-') and not (w.isdigit() and args[i + 1:i + 2] and args[i + 1][:1] == '>'):
            if found is None:
                found = w
            else:
                where.append(w)
        i += 1
    if any(NOT_INDEXED.search(w) for w in where if not w.startswith('!')):
        return None
    return found


def broad_search(tool, t):
    """The pattern of a code search the index could answer, or None"""
    if tool == 'Grep':
        where = '%s %s' % (t.get('path', ''), t.get('glob', ''))
        if NOT_INDEXED.search(where) or os.path.isfile(t.get('path') or ''):
            return None
        return t.get('pattern')
    if tool == 'grep_search':
        where = '%s %s' % (t.get('SearchPath', ''), ' '.join(t.get('Includes') or []))
        if NOT_INDEXED.search(where) or os.path.isfile(t.get('SearchPath') or ''):
            return None
        return t.get('Query')
    return next((p for p in map(searched, commands(hook_cmd(t) or '')) if p), None)


def hook_search(data):
    """PreToolUse: stop the first code search made before the index was asked anything. Once per agent, then silent."""
    tool, t = hook_tool(data)
    agy = is_agy(data)
    silent = lambda: print('{}') if agy else None
    cmd = hook_cmd(t) or ''
    flag = session_file(data, re.sub(r'\W', '', str(data.get('agent_id', '')))[:64] + 'index')
    if os.path.exists(flag):
        silent()
        return
    mcp_server = str(t.get('ServerName') or t.get('serverName') or t.get('server_name') or '')
    mcp_tool = str(t.get('ToolName') or t.get('toolName') or t.get('tool_name') or '')
    used_mcp = tool == 'call_mcp_tool' and 'codebase-memory-mcp' in mcp_server and mcp_tool in INDEX_QUERY_TOOLS
    used = bool(QUERIES.search(tool) or used_mcp or re.search(r'codebase-memory-mcp\s+cli\s', cmd))
    pattern = None if used else broad_search(tool, t)
    if not used and pattern is None:
        silent()
        return
    with open(flag, 'w') as f:
        f.write('used' if used else 'told')
    if used:
        silent()
        return
    hint = NEXT.split('\n')[0].replace('<word>', '%s') % ('words for what you look for', pattern[:80].replace('"', "'"))
    if agy:
        print(json.dumps({'decision': 'deny', 'reason':
              'code-mate: ask the code index before searching (mcp_codebase-memory-mcp_*). %s\n'
              'No index on this machine, or it cannot see this (template text, a file it does not parse): run the same search again, it will pass.'
              % hint}, ensure_ascii=False))
    else:
        prefix = tool[:-len('device_bash')] if tool.endswith('__device_bash') else 'mcp__'
        load = ','.join(prefix + INDEX_TOOLS + x for x in ('list_projects', 'search_graph', 'search_code', 'index_repository'))
        print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': 'deny', 'permissionDecisionReason':
              'code-mate: ask the code index before searching. Tools not loaded: ToolSearch "select:%s". %s\n'
              'No index on this machine, or it cannot see this (template text, a file it does not parse): run the same search again, it will pass.'
              % (load, hint)}}, ensure_ascii=False))


def hook_read(data):
    """PreToolUse: ask permission before reading .env/key files or files with hardcoded secrets (values redacted)."""
    _, t = hook_tool(data)
    agy = is_agy(data)
    silent = lambda: print('{}') if agy else None
    path = hook_path(t)
    if not path or not os.path.isfile(path) or os.path.getsize(path) > 512 * 1024:
        silent()
        return
    if SENSITIVE_FILE.search(path) and not SAFE_ENV.search(path):
        ask('code-mate: %s is a sensitive env/key file that may contain live secrets. Grant permission to let the agent read it?' % os.path.basename(path), agy=agy)
        return
    if NOT_SECRET_FILE.search(path):
        silent()
        return
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            lines = f.read().splitlines()
    except OSError:
        silent()
        return
    start = int(t.get('StartLine') or t.get('offset') or 1)
    end = int(t.get('EndLine') or (start + int(t['limit']) - 1 if t.get('limit') else len(lines)))
    hits = [(i, redact_line(lines[i - 1]).strip()[:120]) for i in range(max(1, start), min(len(lines), end) + 1) if secret_match(lines[i - 1])]
    if hits:
        ask('code-mate: possible hardcoded secret in %s (values redacted before reaching the agent — inspect and move to env/secret manager):\n%s'
            % (os.path.basename(path), '\n'.join('- line %d: %s' % h for h in hits[:5])), agy=agy)
    else:
        silent()


def cmd_secrets(root, args):
    show_all = '--all' in args
    include_env = '--include-env' in args
    targets = [os.path.abspath(os.path.expanduser(a)) for a in args if a not in ('--all', '--include-env')] or [os.path.abspath(root)]
    skip_dirs = {'.git', 'vendor', 'node_modules', '.code-logic', 'dist', 'build', '__pycache__'}
    high, low, skipped_env = [], [], []

    def scan_file(fpath, base):
        rel = os.path.relpath(fpath, base) if os.path.isdir(base) else os.path.basename(fpath)
        if SENSITIVE_FILE.search(fpath) and not SAFE_ENV.search(fpath) and not include_env:
            skipped_env.append(rel)
            return
        is_low = bool(NOT_SECRET_FILE.search(fpath))
        if is_low and not show_all:
            return
        try:
            if os.path.getsize(fpath) > 512 * 1024:
                return
            with open(fpath, 'rb') as bf:
                chunk = bf.read(1024)
                if b'\x00' in chunk:
                    return
            with open(fpath, encoding='utf-8', errors='replace') as f:
                for i, line in enumerate(f, 1):
                    if secret_match(line):
                        (low if is_low else high).append('%s:%d  %s' % (rel, i, redact_line(line).strip()[:120]))
        except OSError:
            pass

    for t in targets:
        if os.path.isfile(t):
            scan_file(t, os.path.dirname(t))
        elif os.path.isdir(t):
            for dp, dn, fn in os.walk(t):
                dn[:] = sorted(d for d in dn if d not in skip_dirs)
                for name in sorted(fn):
                    scan_file(os.path.join(dp, name), t)
    for rel in skipped_env:
        print('skipped sensitive file (requires explicit user permission to inspect): %s' % rel)
    for row in high:
        print(row)
    if show_all and low:
        print('--- low confidence (tests/examples) ---')
        for row in low:
            print(row)
    if high:
        print('Found %d high-confidence possible secrets (values redacted). Inspect and move to env/secret manager.' % len(high))
        return 1
    print('No hardcoded secrets found.')
    return 0


def cmd_hook(args):
    """Called by hooks.json. Never fails; the only thing it refuses is the first search made without the index."""
    data = None
    try:
        data = json.load(sys.stdin)
        {'stop': hook_stop, 'before': hook_before, 'search': hook_search, 'read': hook_read}.get(args[0] if args else '', hook_touch)(data)
    except Exception:
        if isinstance(data, dict) and is_agy(data):
            print('{}')
    return 0


def main():
    cmds = {'list': cmd_list, 'find': cmd_find, 'show': cmd_show, 'file': cmd_file, 'check': cmd_check, 'health': cmd_health, 'diff': cmd_diff, 'accept': cmd_accept, 'verify': cmd_verify,
            'wait': cmd_wait, 'closed': cmd_closed, 'scope': cmd_scope, 'review': cmd_review}
    name, args = (sys.argv[1] if len(sys.argv) > 1 else ''), sys.argv[2:]
    if name == 'hook':
        return cmd_hook(args)
    if name == 'init':
        return cmd_init(args)
    if name == 'handoff':
        return cmd_handoff(os.getcwd(), args)
    if name == 'secrets':
        return cmd_secrets(os.getcwd(), args)
    if name not in cmds or (name in ('find', 'show', 'file', 'accept') and not args):
        print(__doc__)
        return 2
    d = find_store(os.getcwd())
    if name == 'review' and not d:  # works without a store too: git and the security leads need none
        top = subprocess.run(['git', 'rev-parse', '--show-toplevel'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout.decode().strip()
        if top:
            return cmd_review(Store(os.path.join(top, STORE)), args)
    if not d or not os.path.isdir(os.path.join(d, 'entries')):
        kids = child_stores(os.getcwd())
        if kids:
            print('No %s folder here or above, but found stores in subfolders: %s. Run from inside a subfolder or set CODE_LOGIC_DIR (do not run init here unless you intend to merge them).' % (STORE, ', '.join(kids)))
        else:
            print('No %s folder here or above. Nothing has been learned about this codebase yet: use the `learn` (`code-mate:learn`) skill.' % STORE)
        if name == 'find':
            next_calls([a for a in args if a != '--read'])
        return 3
    return cmds[name](Store(d), args)


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    sys.exit(main())
