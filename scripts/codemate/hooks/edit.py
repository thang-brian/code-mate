"""PreToolUse and PostToolUse edit hooks: secret guard, closed-place guard, and touch tracking."""
from __future__ import annotations

import json
import os
import re
import shlex
from typing import Any, Dict, List, Optional, Tuple

from ..scope import allowed, load_scope, opened, scope_places, tell
from ..secrets import NOT_SECRET_FILE, load_secret_ignores, redact_line, secret_match
from ..store import Store, find_store, take
from .adapter import ask, hook_cmd, hook_path, hook_session, hook_tool, is_agy, is_codex, session_file, silent_response


def _extract_patch(tool: str, t: Dict[str, Any]) -> Optional[str]:
    if (
        tool == 'apply_patch'
        or any(k in t for k in ('patch', 'raw_input'))
        or (isinstance(t.get('input'), str) and '*** Begin Patch' in t['input'])
    ):
        val = t.get('patch') or t.get('input') or t.get('raw_input')
        return val if isinstance(val, str) else None
    return None


def _parse_apply_patch(patch_text: str, cwd: str) -> List[Tuple[str, str, List[str]]]:
    ops: List[Tuple[str, str, List[str]]] = []
    cur_path: Optional[str] = None
    cur_action: Optional[str] = None
    cur_body: List[str] = []

    def flush() -> None:
        if cur_path is not None and cur_action is not None:
            abs_path = cur_path if os.path.isabs(cur_path) else os.path.abspath(os.path.join(cwd, cur_path))
            ops.append((abs_path, cur_action, cur_body[:]))

    for line in patch_text.splitlines():
        if line.startswith(('*** Begin Patch', '*** End Patch', '*** End of File')):
            continue
        if line.startswith('*** Update File: '):
            flush()
            cur_path = line[len('*** Update File: '):].strip()
            cur_action = 'update'
            cur_body = []
        elif line.startswith('*** Add File: '):
            flush()
            cur_path = line[len('*** Add File: '):].strip()
            cur_action = 'add'
            cur_body = []
        elif line.startswith('*** Delete File: '):
            flush()
            cur_path = line[len('*** Delete File: '):].strip()
            cur_action = 'delete'
            cur_body = []
        elif line.startswith('*** Move to: '):
            target = line[len('*** Move to: '):].strip()
            if cur_path is not None and target:
                cur_path = target
        elif cur_action is not None:
            cur_body.append(line)
    flush()
    return ops


def _apply_patch_hunks(before: str, body: List[str]) -> str:
    after = before
    hunks: List[List[str]] = []
    cur: List[str] = []
    for line in body:
        if line.startswith('@@'):
            if cur:
                hunks.append(cur)
                cur = []
            continue
        if line.startswith((' ', '+', '-')):
            cur.append(line)
    if cur:
        hunks.append(cur)
    if not hunks:
        return after

    for hunk in hunks:
        old_lines = [ln[1:] for ln in hunk if ln.startswith((' ', '-'))]
        new_lines = [ln[1:] for ln in hunk if ln.startswith((' ', '+'))]
        old_block = '\n'.join(old_lines)
        new_block = '\n'.join(new_lines)
        if old_block and old_block in after:
            after = after.replace(old_block, new_block, 1)
        else:
            removed = [ln[1:] for ln in hunk if ln.startswith('-')]
            added = [ln[1:] for ln in hunk if ln.startswith('+')]
            lines = after.splitlines()
            for r in removed:
                if r in lines:
                    lines.remove(r)
            lines.extend(added)
            after = '\n'.join(lines) + ('\n' if after.endswith('\n') or added else '')
    return after


def _record_touch(data: Dict[str, Any], path: str) -> None:
    d = find_store(os.path.dirname(path)) if path and os.path.isabs(path) else None
    if d and os.path.isdir(os.path.join(d, 'entries')) and not os.path.realpath(path).startswith(os.path.realpath(d) + os.sep):
        with open(session_file(data, 'touched'), 'a', encoding='utf-8') as f:
            f.write(json.dumps([d, path]) + '\n')


def hook_touch(data: Dict[str, Any]) -> None:
    """PostToolUse: note the edited file and say nothing."""
    tool, t = hook_tool(data)
    patch = _extract_patch(tool, t)
    if patch is not None:
        cwd = data.get('cwd') or os.getcwd()
        for path, _, _ in _parse_apply_patch(patch, cwd):
            _record_touch(data, path)
    else:
        path = hook_path(t)
        if path:
            _record_touch(data, path)
    silent_response(is_agy(data))


def _handle_scope_cmd(data: Dict[str, Any], cmd: str, agy: bool, codex: bool = False) -> None:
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
    ask(
        '%s\n%s\n%s\n(%d)' % (st.question, ' '.join(rest), '\n'.join('- ' + tell(p) for p in places), len(places)),
        agy=agy,
        codex=codex,
    )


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


def _check_edit(data: Dict[str, Any], path: str, before: str, after: str, agy: bool, codex: bool) -> bool:
    if path and not NOT_SECRET_FILE.search(path):
        was = set(before.splitlines())
        ignores = load_secret_ignores(path)
        hits = [(i + 1, redact_line(ln).strip()[:120]) for i, ln in enumerate(after.splitlines()) if ln not in was and secret_match(ln, extra_ignore=ignores)]
        if hits:
            ask(
                'code-mate: edit would write a possible hardcoded secret to %s (values redacted — use env/secret manager instead):\n%s'
                % (os.path.basename(path), '\n'.join('- line %d: %s' % h for h in hits[:5])),
                agy=agy,
                codex=codex,
            )
            return True
    d = find_store(os.path.dirname(path)) if path and os.path.isabs(path) else None
    if not d or not os.path.isfile(path) or not os.path.isdir(os.path.join(d, 'entries')):
        return False
    st = Store(d)
    rel = st.rel(path)
    if not st.marks and not any(e['keep'] and any(s[0] == rel for s in e['src']) for e in st.entries):
        return False
    sc = load_scope(st, hook_session(data))
    rows = [p for p in opened(st, rel, before, after) if not allowed(sc, p)]
    if rows:
        extra = '\n(+%d)' % (len(rows) - 10) if len(rows) > 10 else ''
        ask('%s\n%s%s' % (st.question, '\n'.join('- ' + tell(p) for p in rows[:10]), extra), agy=agy, codex=codex)
        return True
    return False


def hook_before(data: Dict[str, Any]) -> None:
    """PreToolUse: ask the user before an edit opens something closed on purpose. Silent for every other edit."""
    tool, t = hook_tool(data)
    agy = is_agy(data)
    codex = is_codex(data)
    cmd = hook_cmd(t)
    if cmd is not None:  # setting a scope that opens something: approve the list once
        _handle_scope_cmd(data, cmd, agy, codex=codex)
        return
    patch = _extract_patch(tool, t)
    if patch is not None:
        cwd = data.get('cwd') or os.getcwd()
        for path, action, body in _parse_apply_patch(patch, cwd):
            before = ''
            if os.path.isfile(path):
                with open(path, encoding='utf-8', errors='replace') as f:
                    before = f.read()
            if action == 'add':
                before = ''
                after = '\n'.join(ln[1:] if ln.startswith('+') else ln for ln in body)
            elif action == 'delete':
                after = ''
            else:
                after = _apply_patch_hunks(before, body)
            if _check_edit(data, path, before, after, agy, codex):
                return
        silent_response(agy)
        return
    path = hook_path(t)
    before = ''
    if path and os.path.isfile(path):
        with open(path, encoding='utf-8', errors='replace') as f:
            before = f.read()
    after = _simulate_edit(t, before)
    if not (path and _check_edit(data, path, before, after, agy, codex)):
        silent_response(agy)
