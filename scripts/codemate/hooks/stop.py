"""Stop hook: summarize stale/shared/uncovered edits and auto-save session handoffs."""
from __future__ import annotations

import json
import os
import time
from typing import Any, Dict, List, Tuple

from ..constants import CODE, NOT_LOGIC
from ..git_ops import DefaultBranch
from ..handoff import LONG_CHAT, git_root_and_branch, save_handoff
from ..review import changed_names, shared, uses, who_uses
from ..scope import load_scope
from ..store import Store
from .adapter import hook_session, is_agy, is_codex, session_file, silent_response


def edited(st: Store, path: str) -> int:
    """How many lines differ from the last commit: a small edit is not worth a reminder."""
    repo = st.repo(path)
    old = (st.git(repo, 'show', 'HEAD:./' + os.path.relpath(path, repo)) or '') if repo else ''
    was = set(x.strip() for x in old.split('\n'))
    return sum(1 for x in st.read(path) or [] if x.strip() and x.strip() not in was)


def hook_stop(data: Dict[str, Any]) -> None:
    """Stop: one summary for all files edited since the last one. Silent when nothing needs attention."""
    agy = is_agy(data)
    queue = session_file(data, 'touched')
    memo = session_file(data, 'json')
    stopped_early = (
        data.get('stop_hook_active')
        or data.get('continuationActive')
        or data.get('fullyIdle') is False
        or (agy and data.get('terminationReason') not in (None, '', 'NO_TOOL_CALL'))
    )
    transcript = data.get('transcript_path') or data.get('transcriptPath')
    tsize = os.path.getsize(transcript) if transcript and os.path.isfile(transcript) else 0
    req = (data.get('lastUserInput') or '')[:200]
    if stopped_early or not os.path.exists(queue):
        if not stopped_early and tsize >= LONG_CHAT and data.get('cwd'):
            top, branch = git_root_and_branch(data['cwd'])
            save_handoff(top, branch, request=req)
        silent_response(agy)
        return
    if any(x.get('type') in ('subagent', 'workflow') for x in data.get('background_tasks') or []):
        silent_response(agy)
        return  # still being worked on: a later Stop reports it
    with open(queue, encoding='utf-8') as f:
        touched = sorted(set(tuple(json.loads(x)) for x in f if x.strip()))
    os.remove(queue)
    told: Dict[str, Any] = {'entries': [], 'files': [], 'shared': []}
    if os.path.exists(memo):
        with open(memo, encoding='utf-8') as f:
            told = dict(told, **json.load(f))
    stale: List[Tuple[str, str]] = []
    fresh: List[Tuple[str, str]] = []
    common: List[Tuple[str, str]] = []
    ahead: List[Tuple[str, str]] = []
    budget = time.time() + 12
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
                    (ahead if any(s[0] in files and main.aside(s[0]) for s in e['src']) else stale).append(
                        (name, '%s · %s' % (e['id'], e['title']))
                    )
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
            names = changed_names(f, before, '\n'.join(st.read(f) or []))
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
        save_handoff(
            top,
            branch,
            request=req,
            scope=sc.get('request', ''),
            files=sorted(files),
            alerts=[x[1] for x in (common + ahead + stale)[:10]],
        )
    if fresh and not (stale or ahead or common):
        if told.get('nudged'):  # on its own this reminder comes once in a session
            fresh = []
        told['nudged'] = True
    told['entries'] += [x[0] for x in stale + ahead]
    told['files'] += [x[0] for x in fresh]
    told['shared'] += [x[0] for x in common]
    if (stale or ahead or fresh or common) and tsize >= LONG_CHAT and not told.get('long_chat'):
        told['long_chat'] = True
        long_note = (
            ' This conversation is getting long (%d KB); a handoff was auto-saved for this branch — '
            'open a fresh chat and run `logic.py handoff` to continue cheaply.' % (tsize // 1024)
        )
    else:
        long_note = ''
    with open(memo, 'w', encoding='utf-8') as f:
        json.dump(told, f)
    if not stale and not ahead and not fresh and not common:
        silent_response(agy)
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
    elif is_codex(data):
        print(json.dumps({'decision': 'block', 'reason': text}, ensure_ascii=False))
    else:
        print(json.dumps({'hookSpecificOutput': {'hookEventName': 'Stop', 'additionalContext': text}}, ensure_ascii=False))
