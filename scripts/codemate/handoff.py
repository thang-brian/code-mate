"""Session handoff persistence in /tmp and the `handoff` CLI command."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
import time
from typing import Optional, Sequence, Tuple

from .models import HandoffDict

LONG_CHAT = 300 * 1024
HANDOFF_TTL = 24 * 3600


def git_root_and_branch(path: str) -> Tuple[str, str]:
    target = os.path.abspath(path or '.')
    if os.path.isfile(target):
        target = os.path.dirname(target)
    top = subprocess.run(
        ['git', '-C', target, 'rev-parse', '--show-toplevel'],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ).stdout.decode().strip()
    if not top:
        return target, ''
    branch = subprocess.run(
        ['git', '-C', top, 'rev-parse', '--abbrev-ref', 'HEAD'],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ).stdout.decode().strip()
    return top, branch


def handoff_file(root: str, branch: str = '') -> str:
    key = os.path.realpath(root) + '|' + (branch or '')
    return os.path.join(tempfile.gettempdir(), 'code-mate-handoff-%s.json' % hashlib.sha256(key.encode()).hexdigest()[:16])


def load_handoff(root: str, branch: str = '') -> Optional[HandoffDict]:
    path = handoff_file(root, branch)
    if not os.path.exists(path) or time.time() - os.path.getmtime(path) >= HANDOFF_TTL:
        return None
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return None


def save_handoff(
    root: str,
    branch: str = '',
    request: str = '',
    scope: str = '',
    files: Optional[Sequence[str]] = None,
    alerts: Optional[Sequence[str]] = None,
    note: str = '',
) -> None:
    cur: HandoffDict = load_handoff(root, branch) or {
        'root': os.path.realpath(root),
        'branch': branch,
        'request': '',
        'scope': '',
        'files': [],
        'alerts': [],
        'notes': [],
    }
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


def cmd_handoff(root: str, args: Sequence[str]) -> int:
    top, branch = git_root_and_branch(root)
    if '--clear' in args:
        path = handoff_file(top, branch)
        if os.path.exists(path):
            os.remove(path)
        print('Cleared handoff.')
        return 0
    note = ''
    if '--note' in args:
        i = list(args).index('--note')
        note = ' '.join(args[i + 1:]).strip()
    elif args:
        note = ' '.join(args).strip()
    if note:
        out = subprocess.run(
            ['git', '-C', top, 'status', '--porcelain'],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ).stdout.decode()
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
