"""PreToolUse and PostToolUse edit hooks: secret guard, closed-place guard, and touch tracking."""
from __future__ import annotations

import json
import os
import re
import shlex
from typing import Any, Dict

from ..scope import allowed, load_scope, opened, scope_places, tell
from ..secrets import NOT_SECRET_FILE, redact_line, secret_match
from ..store import Store, find_store, take
from .adapter import ask, hook_cmd, hook_path, hook_session, hook_tool, is_agy, session_file, silent_response


def hook_touch(data: Dict[str, Any]) -> None:
    """PostToolUse: note the edited file and say nothing."""
    path = hook_path(hook_tool(data)[1])
    d = find_store(os.path.dirname(path)) if path and os.path.isabs(path) else None
    if d and os.path.isdir(os.path.join(d, 'entries')) and not os.path.realpath(path).startswith(os.path.realpath(d) + os.sep):
        with open(session_file(data, 'touched'), 'a', encoding='utf-8') as f:
            f.write(json.dumps([d, path]) + '\n')
    silent_response(is_agy(data))


def _handle_scope_cmd(data: Dict[str, Any], cmd: str, agy: bool) -> None:
    if 'logic.py' not in cmd or 'scope' not in cmd:
        silent_response(agy)
        return
    try:
        words = shlex.split(cmd)
    except ValueError:
        silent_response(agy)
        return
    i = next((k for k, w in enumerate(words) if w.replace('\\', '/').endswith('logic.py')), None)
    if i is None or i + 1 >= len(words) or words[i + 1] != 'scope':
        silent_response(agy)
        return
    rest = [w for w in words[i + 2:]]
    cwd = data.get('cwd') or os.getcwd()
    m = re.search(r'(?:^|[;&|]\s*)cd\s+("[^"]+"|\'[^\']+\'|\S+)', cmd)
    if m:
        cwd = os.path.abspath(os.path.join(cwd, os.path.expanduser(m.group(1).strip('"\''))))
    d = find_store(cwd)
    names = take(rest, '--open')
    if not d or not names:
        silent_response(agy)
        return
    st = Store(d)
    take(rest, '--session')
    take(rest, '--files')
    places = scope_places(st, names, cwd=cwd)[0]
    ask('%s\n%s\n%s\n(%d)' % (st.question, ' '.join(rest), '\n'.join('- ' + tell(p) for p in places), len(places)), agy=agy)


def _simulate_edit(t: Dict[str, Any], before: str) -> str:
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
    return after


def hook_before(data: Dict[str, Any]) -> None:
    """PreToolUse: ask the user before an edit opens something closed on purpose. Silent for every other edit."""
    _, t = hook_tool(data)
    agy = is_agy(data)
    cmd = hook_cmd(t)
    if cmd is not None:  # setting a scope that opens something: approve the list once
        _handle_scope_cmd(data, cmd, agy)
        return
    path = hook_path(t)
    before = ''
    if path and os.path.isfile(path):
        with open(path, encoding='utf-8', errors='replace') as f:
            before = f.read()
    after = _simulate_edit(t, before)
    if path and not NOT_SECRET_FILE.search(path):
        was = set(before.splitlines())
        hits = [(i + 1, redact_line(ln).strip()[:120]) for i, ln in enumerate(after.splitlines()) if ln not in was and secret_match(ln)]
        if hits:
            ask(
                'code-mate: edit would write a possible hardcoded secret to %s (values redacted — use env/secret manager instead):\n%s'
                % (os.path.basename(path), '\n'.join('- line %d: %s' % h for h in hits[:5])),
                agy=agy,
            )
            return
    d = find_store(os.path.dirname(path)) if path and os.path.isabs(path) else None
    if not d or not os.path.isfile(path) or not os.path.isdir(os.path.join(d, 'entries')):
        silent_response(agy)
        return
    st = Store(d)
    rel = st.rel(path)
    if not st.marks and not any(e['keep'] and any(s[0] == rel for s in e['src']) for e in st.entries):
        silent_response(agy)
        return
    sc = load_scope(st, hook_session(data))
    rows = [p for p in opened(st, rel, before, after) if not allowed(sc, p)]
    if rows:
        extra = '\n(+%d)' % (len(rows) - 10) if len(rows) > 10 else ''
        ask('%s\n%s%s' % (st.question, '\n'.join('- ' + tell(p) for p in rows[:10]), extra), agy=agy)
    else:
        silent_response(agy)
