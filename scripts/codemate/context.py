"""Compact context loader for short 1-2 sentence prompts (works with or without .code-logic/)."""
from __future__ import annotations

import os
import subprocess
from typing import List, Sequence

from .constants import INDEX_TOOLS, NEXT, STORE
from .handoff import git_root_and_branch, load_handoff
from .store import Store, find_store, label, plain, rank_entries, take, wanted


def _dirty_files(top: str) -> List[str]:
    try:
        out = subprocess.run(
            ['git', '-C', top, 'status', '--porcelain'],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=5,
        ).stdout.decode('utf-8', 'replace')
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [line[3:].strip().split(' -> ')[-1] for line in out.splitlines() if len(line) > 3]


def _style_test_cmd(store_dir: str) -> str:
    style = os.path.join(store_dir, 'style.md')
    if not os.path.isfile(style):
        return ''
    try:
        with open(style, encoding='utf-8', errors='replace') as f:
            for line in f:
                s = line.strip()
                if s.lower().startswith('test:'):
                    return s[5:].strip()
    except OSError:
        return ''
    return ''


def _print_closed_warnings(st: Store, query: str) -> None:
    if not st.marks and not any(e['keep'] for e in st.entries):
        return
    words = wanted(st, query)
    if not words:
        return
    hit = lambda text: any(any(w in plain(text) for w in g) for g in words)
    keep_hits = [
        '%s · %s (%s)' % (e['id'], e['title'], e['keep'])
        for e in st.entries
        if e['keep'] and hit(e['title'] + ' ' + e['keep'])
    ]
    mark_hits = [
        '%s (%s)' % (m[0], m[1]) if m[1] else m[0]
        for m in st.marks
        if hit(m[0] + ' ' + m[1])
    ]
    if st.marks and not mark_hits:
        from .scope import all_closed
        from .store import here_repos
        rows, _ = all_closed(st, here_repos(st, []))
        for p in rows:
            if hit(p['text'] + ' ' + p['file']):
                mark_hits.append('%s:%d  %s' % (p['file'], p['line'], p['text'][:80]))
                if len(mark_hits) >= 3:
                    break
    warnings = (keep_hits + mark_hits)[:3]
    for w in warnings:
        print('closed warning: %s' % w)


def cmd_context(root: str, args: Sequence[str]) -> int:
    arg_list = list(args)
    take(arg_list, '--session')
    query = ' '.join(arg_list).strip()
    top, branch = git_root_and_branch(root)
    dirty = _dirty_files(top)
    dirty_str = '%d' % len(dirty)
    if dirty:
        more = ' +%d' % (len(dirty) - 5) if len(dirty) > 5 else ''
        dirty_str += ' (%s%s)' % (', '.join(dirty[:5]), more)
    print('repo: %s | branch: %s | dirty: %s' % (top, branch or '(no git branch)', dirty_str))

    handoff = load_handoff(top, branch)
    if handoff:
        parts: List[str] = []
        if handoff.get('request'):
            parts.append('request=%s' % handoff['request'][:120])
        if handoff.get('scope'):
            parts.append('scope=%s' % handoff['scope'][:120])
        notes = handoff.get('notes') or []
        if notes:
            parts.append('note=%s' % notes[-1][:120])
        if parts:
            print('handoff: %s' % ' | '.join(parts))

    d = find_store(root)
    if not d or not os.path.isdir(os.path.join(d, 'entries')):
        print('store: none (zero-store mode — run /code-mate:learn to build %s/)' % STORE)
        if query:
            print(NEXT % query.replace('"', "'"))
        return 0

    st = Store(d)
    print('store: %s (%d entries)' % (d, len(st.entries)))
    test_cmd = _style_test_cmd(d)
    if test_cmd:
        print('test_cmd: %s' % test_cmd)

    if query:
        q_plain = plain(query)
        matched_terms = [
            ' = '.join(g)
            for g in st.terms
            if any(term and term in q_plain for term in g)
        ]
        if matched_terms:
            print('terms: %s' % '; '.join(matched_terms[:5]))

        from .git_ops import remind, waiting
        late = waiting(st, fetch=False)
        _, full, rows = rank_entries(st, query, extra_texts=[x['rule'] for x in late])
        top_entries = (full or rows)[:3]
        if top_entries:
            for r in top_entries:
                e = r[4]
                flag = '  [SOURCE CHANGED]' if st.bad(e) else ''
                print('rule: %s%s' % (label(e), flag))
        else:
            print('rules: none matched')
        _print_closed_warnings(st, query)
        remind(late)
    else:
        from .git_ops import remind, waiting
        remind(waiting(st, fetch=False))
    return 0
