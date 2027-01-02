"""Core knowledge-store CLI commands: init, list, find, show, file, check, health, diff, accept, verify, wait."""
from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
import time
import zipapp
import zipfile
from typing import Dict, List, Optional, Sequence, Set

from .constants import BAD, NEXT, NO_DEFAULT, RECORD, SRC, STORE, VERIFY
from .git_ops import DefaultBranch, has_text, lines_at, remind, waiting
from .models import EntryDict
from .secrets import ASSIGNED, SECRET, redact_line, secret_match
from .store import Store, child_stores, digest, find_store, followed, label, pick, plain, take, wanted, write


def print_code(st: Store, e: EntryDict, room: int = 160) -> None:
    """The cited lines as they are in the checked-out files, long lines and secrets cut."""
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


def next_calls(query: Sequence[str]) -> None:
    print(NEXT % ' '.join(query).replace('"', "'"))


def cmd_list(st: Store, args: Sequence[str]) -> int:
    ref: Optional[str] = None
    only = '--partial' in args
    for e in st.entries:
        if only and not e['partial']:
            continue
        if e['ref'] != ref:
            ref = e['ref']
            print(ref)
        t = ''
        from .store import tags
        tv = tags(e)
        if tv:
            t = ' ' + tv
        print('  %s · %s%s' % (e['id'], e['title'], t))
    asked = [e for e in st.entries if e['verify']]
    if asked:
        print('%d of %d entries with a `verify:` line are verified' % (sum(bool(e.get('verified')) for e in asked), len(asked)))
    print('%d entries (%d partial), %d sources, in %s' % (len(st.entries), sum(e['partial'] for e in st.entries), sum(len(e['src']) for e in st.entries), st.dir))
    return 0


def cmd_find(st: Store, args: Sequence[str]) -> int:
    full_text = '--read' in args
    terms_args = [a for a in args if a != '--read']
    if not terms_args:
        sys.exit('find needs words')
    words = wanted(st, ' '.join(terms_args))
    rows = []
    for e in st.entries:
        title, text = plain(e['title'] + ' ' + e['id']), plain('\n'.join(e['lines']))
        got = [g for g in words if any(w in text for w in g)]
        if got:
            score = -sum(max(10 * (w in title) + min(text.count(w), 5) for w in g) for g in got)
            rows.append((-len(got), e['partial'], score, e['id'], e))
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
        next_calls(terms_args)
        print(RECORD)
        return 1
    return 0


def cmd_show(st: Store, args: Sequence[str]) -> int:
    base = DefaultBranch(st) if '--default' in args else None
    id_args = [a for a in args if a != '--default']
    followed(st, pick(st, id_args))
    for e in pick(st, id_args):
        print('\n'.join(e['lines']).rstrip() + '\n\nSources now:')
        st.report(e, True)
        if e.get('verified'):
            rec = st.lock['verified'][e['id']]
            print('  verified by a second reader on %s%s' % (rec['date'], ''.join(', %s at %s' % (r, c[:9]) for r, c in sorted(rec['on'].items()))))
        elif e['verify']:
            print('  NOT VERIFIED: no second reader has checked this version')
        repos = set(st.repo(s[0]) for s in e['src'])
        for r in sorted(x for x in repos if x):
            rec = st.lock['repos'].get(r)
            if rec:
                print('  read on %s: branch %s, commit %s' % (r, rec['branch'], rec['commit'][:9]))
        st.branch_notes(sorted(repos, key=lambda x: x or ''))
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


def cmd_file(st: Store, args: Sequence[str]) -> int:
    for a in args:
        m = re.match(r'^(.*?)(?::(\d+))?$', a)
        assert m is not None
        path = st.rel(m.group(1))
        line = int(m.group(2)) if m.group(2) else None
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


def cmd_check(st: Store, args: Sequence[str]) -> int:
    followed(st, st.entries)
    sel = st.entries
    if args:
        ids = set(a.upper() for a in args)
        pre = [st.rel(a).rstrip('/') for a in args]
        sel = [e for e in sel if e['id'] in ids or any(s[0] == p or s[0].startswith(p + '/') for s in e['src'] for p in pre)]
        if not sel:
            sys.exit('No entry matches: ' + ' '.join(args))
    st.branch_notes(sorted(set(st.repo(s[0]) for e in sel for s in e['src']), key=lambda x: x or ''))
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
    print('%d entries, %d sources: %d to RE-READ, %d only moved, %d without source.' % (len(sel), sum(len(e['src']) for e in sel), bad, moved, loose))
    return 1 if bad else 0


def cmd_health(st: Store, args: Sequence[str]) -> int:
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
    verified = sum(1 for e in st.entries if e.get('verified'))
    unverified = sum(1 for e in st.entries if e['verify'] and not e.get('verified'))
    w = waiting(st, fetch=False)
    merged = sum(1 for x in w if x['now'])
    files = [f for f in ('style.md', 'closed.md', 'terms.md', 'map.md') if os.path.exists(os.path.join(st.dir, f))]
    print('store: %s' % st.dir)
    print('entries: %d (%d ok, %d changed, %d missing, %d moved, %d without source)' % (len(st.entries), ok, changed, missing, moved, no_source))
    print('quality: %d partial, %d verified, %d not verified' % (partial, verified, unverified))
    print('waiting: %d rules (%d merged) | files: %s' % (len(w), merged, ', '.join(files) if files else 'none'))
    return 0


def cmd_diff(st: Store, args: Sequence[str]) -> int:
    arg_list = list(args)
    base: Optional[str] = None
    if '--base' in arg_list:
        i = arg_list.index('--base')
        if i + 1 >= len(arg_list):
            sys.exit('--base needs a git ref')
        base, arg_list = arg_list[i + 1], arg_list[:i] + arg_list[i + 2:]
    followed(st, st.entries)
    repos = [st.rel(a).rstrip('/') for a in arg_list] or sorted(set(r for r in (st.repo(s[0]) for e in st.entries for s in e['src']) if r))
    need = False
    for r in repos:
        ref = base or st.lock['repos'].get(r, {}).get('commit')
        out = st.git(r, 'diff', '--name-status', '-M', ref, '--') if ref else None
        if out is None:
            print('%s: cannot compare (%s). Pass --base REF, or use check.' % (r, 'commit %s not available' % ref[:12] if ref else 'nothing recorded'))
            need = True
            continue
        join = lambda f: os.path.normpath(os.path.join(r, f))
        files: List[str] = []
        renamed: Dict[str, str] = {}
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
        free: List[str] = []
        for f in files:
            hit = [(e, s) for e in st.entries for s in e['src'] if s[0] == f]
            if not hit:
                free.append(f)
                continue
            print('  ' + f + (' (renamed to %s)' % renamed[f] if f in renamed else ''))
            for e_id in sorted(set(x[0]['id'] for x in hit)):
                ent = pick(st, [e_id])[0]
                states = [st.state(e_id, s) for x, s in hit if x['id'] == e_id]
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


def cmd_accept(st: Store, args: Sequence[str]) -> int:
    moved = list(args) == ['--moved']
    here = '--here' in args
    there = '--default' in args
    id_args = [a for a in args if a not in ('--here', '--default')]
    main = DefaultBranch(st)
    if there:
        st = main
    sel = st.entries if moved else pick(st, id_args)
    count = 0
    touched: Set[Optional[str]] = set()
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
                sys.exit(
                    '%s: nothing was recorded for this entry. %s Only if the user confirms that the checked-out code is what entries should describe: accept %s --here'
                    % (e['id'], NO_DEFAULT % main.repo(path), e['id'])
                )
            if not (moved or here or there) and main.ref_of(path):
                if not has_text(main.read(path) or [], a, b, digest(lines[a - 1:b])):
                    sys.exit(
                        '%s: %s:%d-%d is different on %s, and entries describe that branch. Nothing was recorded for this entry. Read it with `show %s --default`, correct the entry, then `accept %s --default`. '
                        'If the rule exists only on this branch, take it out of the entries and use `wait` until it is merged.'
                        % (e['id'], path, a, b, main.ref_of(path), e['id'], e['id'])
                    )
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
            c = st.git(r, 'rev-parse', ref or 'HEAD')
            b_name = ref or st.git(r, 'rev-parse', '--abbrev-ref', 'HEAD')
            if c:
                st.lock['repos'][r] = {'branch': (b_name or '').strip(), 'commit': c.strip()}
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


def commits(st: Store, main: DefaultBranch, repos: Sequence[Optional[str]]) -> Dict[str, str]:
    """Commit of the default branch for each repository; one without a known default branch is left out."""
    rows = ((r, (st.git(r, 'rev-parse', '-q', '--verify', main.ref(r) or 'HEAD') or '').strip()) for r in repos if r and main.name(r))
    return dict(x for x in rows if x[1])


def unproven(st: Store, main: DefaultBranch, e: EntryDict, at: Dict[str, str]) -> str:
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


def cmd_verify(st: Store, args: Sequence[str]) -> int:
    done = '--done' in args
    again = '--again' in args
    id_args = [a.upper() for a in args if a not in ('--done', '--again')]
    if done and not id_args:
        sys.exit('verify --done needs the IDs')
    followed(st, pick(st, id_args) if id_args else [e for e in st.entries if e['verify']])
    main = DefaultBranch(st)
    seen = st.lock.setdefault('verified', {})
    sel = pick(st, list(dict.fromkeys(id_args))) if id_args else [e for e in st.entries if e['verify'] and (again or not e.get('verified'))]
    if done:
        for e in sel:
            asked = seen.get(e['id'], {}).get('asked')
            if asked is None:
                sys.exit('%s: no second reader was asked since the last verification. Run `verify %s` first. Nothing was recorded.' % (e['id'], e['id']))
            repos = set(st.repo(s[0]) for s in e['src'])
            at = dict(commits(st, main, list(repos - set(asked))), **asked)  # the commits that were read
            why = unproven(st, main, e, at)
            if why:
                sys.exit('%s: %s. Nothing was recorded.' % (e['id'], why))
            e['on'] = dict((r, at[r]) for r in repos if r)
        for e in sel:
            seen[e['id']] = {'mark': st.mark(e), 'on': e['on'], 'date': time.strftime('%Y-%m-%d')}
        st.save()
        print('Verified: ' + ', '.join(e['id'] for e in sel))
        return 0
    at = commits(st, main, sorted(set(x for x in (st.repo(s[0]) for e in st.entries for s in e['src']) if x))) if sel else {}
    ready: List[EntryDict] = []
    for e in sel:
        why = 'verified, and nothing changed since' if e.get('verified') and not again else unproven(st, main, e, at)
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
    print(
        '1. Start one `code-mate:reader` subagent with model sonnet (Claude Code) or one `research` subagent with model flash (Antigravity), with only this prompt: "Read %s and follow it." No entry, no summary. If neither is available or cannot reach the code: any fresh read-only subagent, never a fork.\n'
        '2. Compare. For all that one says and the other does not, open the lines: the code decides, not the majority. Correct the entry, put what stays open under "Not confirmed", accept it.\n'
        '3. verify %s --done, without the IDs that were not answered. Tell the user in one line what the check changed.\n'
        'No subagents here: do not play the second reader yourself. Leave it NOT VERIFIED and say so once.' % (path, ' '.join(e['id'] for e in now))
    )
    if later:
        print('%d more after these: verify %s' % (len(later), ' '.join(e['id'] for e in later)))
    return 0


def cmd_wait(st: Store, args: Sequence[str]) -> int:
    arg_list = list(args)
    path = os.path.join(st.dir, 'waiting.md')
    at, drop = take(arg_list, '--at'), take(arg_list, '--drop')
    rows = waiting(st)
    if drop:
        if any(not n.isdigit() or not 1 <= int(n) <= len(rows) for n in drop):
            sys.exit('There are %d waiting rules' % len(rows))
        rows = [x for i, x in enumerate(rows, 1) if str(i) not in drop]
    elif at:
        m = re.match(r'^(.+):(\d+)-(\d+)$', at[0])
        f = st.rel(m.group(1)) if m else ''
        lines = (st.read(f) or []) if m else []
        a = int(m.group(2)) if m else 0
        b = int(m.group(3)) if m else 0
        rule = ' '.join(' '.join(arg_list).split())
        if not rule or not 1 <= a <= b <= len(lines):
            sys.exit('wait needs the rule in words and --at PATH:START-END')
        if SECRET.search(rule):
            sys.exit('ERROR: the rule seems to contain a secret. Remove the value.')
        main = DefaultBranch(st)
        if not main.aside(f):
            sys.exit('The default branch is checked out: record an entry instead.')
        if has_text(main.committed(f), a, b, digest(lines[a - 1:b])):
            sys.exit('These lines are already on the default branch. Cite the lines that this branch changed. If the rule is true there too, record an entry instead.')
        r = st.repo(f) or '.'
        branch = (st.git(r, 'branch', '--show-current') or '').strip() or 'HEAD'
        line = '- `%s:%d-%d` on %s (%s, %s): %s' % (
            f, a, b, branch, (st.git(r, 'rev-parse', '--short=9', 'HEAD') or 'none').strip(), digest(lines[a - 1:b]), rule,
        )
        rows = [x for x in rows if x['rule'] != rule] + [{
            'line': line,
            'rule': rule,
            'where': '%s:%d-%d' % (f, a, b),
            'branch': branch,
            'now': '',
            'note': NO_DEFAULT % r if main.unknown(f) else '',
        }]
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


def _build_zipapp(target: str) -> None:
    """Package the codemate package into a single self-contained executable Python zipapp."""
    pkg_dir = os.path.dirname(os.path.abspath(__file__))
    with tempfile.TemporaryDirectory(prefix='code-mate-zipapp-') as stage:
        dst_pkg = os.path.join(stage, 'codemate')
        shutil.copytree(
            pkg_dir,
            dst_pkg,
            ignore=shutil.ignore_patterns('__pycache__', '*.pyc', '*.pyo'),
        )
        with open(os.path.join(stage, '__main__.py'), 'w', encoding='utf-8') as f:
            f.write(
                'import sys\n'
                'from codemate.cli import main\n'
                'for _s in (sys.stdout, sys.stderr):\n'
                '    if hasattr(_s, "reconfigure"):\n'
                '        _s.reconfigure(encoding="utf-8", errors="replace")\n'
                'sys.exit(main())\n'
            )
        tmp_out = '%s.%d.tmp' % (target, os.getpid())
        zipapp.create_archive(stage, target=tmp_out, interpreter='/usr/bin/env python3', compressed=True)
        os.chmod(tmp_out, 0o755)
        os.replace(tmp_out, target)


def cmd_init(args: Sequence[str]) -> int:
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
    running = os.path.abspath(sys.argv[0]) if sys.argv and sys.argv[0] else ''
    if running != os.path.abspath(copy):
        if running and os.path.isfile(running) and zipfile.is_zipfile(running):
            tmp_out = '%s.%d.tmp' % (copy, os.getpid())
            shutil.copyfile(running, tmp_out)
            os.chmod(tmp_out, 0o755)
            os.replace(tmp_out, copy)
        else:
            _build_zipapp(copy)
    print('%s %s' % ('Refreshed' if old else 'Created', d))
    return 0
