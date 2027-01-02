"""Secret detection, redaction, and the `secrets` CLI command."""
from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Sequence, Tuple

SECRET = re.compile(
    r'AKIA[0-9A-Z]{16}'
    r'|-----BEGIN [A-Z ]*PRIVATE KEY'
    r'|gh[pousr]_[A-Za-z0-9]{30,}'
    r'|sk-[A-Za-z0-9_-]{30,}'
    r'|xox[abprs]-[A-Za-z0-9-]{20,}'
    r'|AIza[0-9A-Za-z_-]{35}'
    r'|[sr]k_live_[A-Za-z0-9]{20,}'
    r'|eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}'
)
ASSIGNED = re.compile(
    r'''(passw(?:or)?d|secret|api_?key|access_?key|auth_?token|private_?key)\w*['"\]]*\s*(?:=>|[:=,])\s*(['"])([^'"\s$<>{}]{8,})\2''',
    re.I,
)
ENV_ASSIGNED = re.compile(
    r'^\s*(?:export\s+)?([A-Z0-9_]*(?:PASSWORD|PASSWD|SECRET|API_KEY|ACCESS_KEY|AUTH_TOKEN|PRIVATE_KEY|DB_PASS)[A-Z0-9_]*)\s*=\s*([^\s#\'"]{8,})'
)
DUMMY_VAL = re.compile(
    r'(dummy|example|sample|placeholder|changeme|your[_-]|fake|mock|replace[_-]?me|insert[_-]|todo|test[_-]?key|localhost|12345678|password|secret|\*{4,}|x{4,})',
    re.I,
)
ENV_REF = re.compile(r'\b(getenv|os\.environ|process\.env|ENV\[|\$_ENV|\$_SERVER|config\(|env\()|\$\{[A-Za-z_]|\$[A-Z_]{2,}')
SENSITIVE_FILE = re.compile(
    r'(^|/)\.env(\.[^/]+)?$|(^|/)(id_rsa|id_ed25519|credentials\.json|secrets\.json)$|\.(pem|key|p12|pfx)$',
    re.I,
)
SAFE_ENV = re.compile(r'\.(example|sample|template|dist)$', re.I)
NOT_SECRET_FILE = re.compile(
    r'(^|/)(tests?|specs?|__tests__|fixtures?|mocks?|vendor|node_modules|\.git|\.code-logic|dist|build)/'
    r'|[._-](test|spec|example|sample)\.\w+$'
    r'|(^|/)test_[^/]*$'
    r'|\.(md|txt|rst|lock|svg|png|jpg|jpeg|gif|ico|map|min\.js|min\.css)$',
    re.I,
)
IGNORE_MARKER = re.compile(r'code-mate:\s*ignore-secret\b', re.I)
_IGNORE_CACHE: Dict[str, Tuple[float, List[Tuple[bool, Any]]]] = {}


def load_secret_ignores(start_path: str) -> List[Tuple[bool, Any]]:
    """Load .code-logic/secrets-ignore rules walking up from start_path (standalone, no Store import)."""
    cur = os.path.abspath(start_path or '.')
    if os.path.isfile(cur):
        cur = os.path.dirname(cur)
    ignore_path = ''
    while True:
        cand = os.path.join(cur, '.code-logic', 'secrets-ignore')
        if os.path.isfile(cand):
            ignore_path = cand
            break
        up = os.path.dirname(cur)
        if up == cur:
            break
        cur = up
    if not ignore_path:
        return []
    try:
        mtime = os.path.getmtime(ignore_path)
    except OSError:
        return []
    cached = _IGNORE_CACHE.get(ignore_path)
    if cached and cached[0] == mtime:
        return cached[1]
    rules: List[Tuple[bool, Any]] = []
    try:
        with open(ignore_path, encoding='utf-8', errors='replace') as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith('#'):
                    continue
                if line.startswith('re:'):
                    try:
                        rules.append((True, re.compile(line[3:].strip())))
                    except re.error:
                        continue
                else:
                    rules.append((False, line))
    except OSError:
        return []
    _IGNORE_CACHE[ignore_path] = (mtime, rules)
    return rules


def is_dummy(val: str) -> bool:
    return (
        not val
        or len(val) < 8
        or bool(DUMMY_VAL.search(val))
        or len(set(val)) <= 2
        or val.startswith(('http://', 'https://'))
    )


def secret_match(line: str, extra_ignore: Sequence[Tuple[bool, Any]] = ()) -> bool:
    if IGNORE_MARKER.search(line):
        return False
    for is_re, pat in extra_ignore:
        if (pat.search(line) if is_re else pat in line):
            return False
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


def redact_line(line: str) -> str:
    out = SECRET.sub(
        lambda m: m.group(0) if DUMMY_VAL.search(m.group(0)) else '<REDACTED:len=%d>' % len(m.group(0)),
        line,
    )
    if ENV_REF.search(out):
        return out
    out = ASSIGNED.sub(
        lambda m: m.group(0)
        if is_dummy(m.group(3))
        else m.group(0)[:m.start(3) - m.start(0)] + '<REDACTED:len=%d>' % len(m.group(3)) + m.group(2),
        out,
    )
    out = ENV_ASSIGNED.sub(
        lambda m: m.group(0)
        if is_dummy(m.group(2))
        else m.group(0)[:m.start(2) - m.start(0)] + '<REDACTED:len=%d>' % len(m.group(2)),
        out,
    )
    return out


def cmd_secrets(root: str, args: Sequence[str]) -> int:
    show_all = '--all' in args
    include_env = '--include-env' in args
    targets = [os.path.abspath(os.path.expanduser(a)) for a in args if a not in ('--all', '--include-env')] or [
        os.path.abspath(root)
    ]
    skip_dirs = {'.git', 'vendor', 'node_modules', '.code-logic', 'dist', 'build', '__pycache__'}
    high: List[str] = []
    low: List[str] = []
    skipped_env: List[str] = []

    def scan_file(fpath: str, base: str, ignores: Sequence[Tuple[bool, Any]]) -> None:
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
                    if secret_match(line, extra_ignore=ignores):
                        (low if is_low else high).append('%s:%d  %s' % (rel, i, redact_line(line).strip()[:120]))
        except OSError:
            pass

    for t in targets:
        ignores = load_secret_ignores(t)
        if os.path.isfile(t):
            scan_file(t, os.path.dirname(t), ignores)
        elif os.path.isdir(t):
            for dp, dn, fn in os.walk(t):
                dn[:] = sorted(d for d in dn if d not in skip_dirs)
                for name in sorted(fn):
                    scan_file(os.path.join(dp, name), t, ignores)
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
