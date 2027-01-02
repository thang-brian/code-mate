"""Run: python3 -m unittest discover -s tests"""
import json, os, shutil, subprocess, sys, tempfile, unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scripts', 'logic.py')
ENTRY = '# Billing\n\n### PAY-01 · Login limit\n- Blocks after 5.\n\nSources:\n- `%s:2-4` — limit\n\n## Notes\n\n| price | see PAY-01 |\n'


class Case(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp())
        self.env = {k: v for k, v in os.environ.items() if k != 'CODE_LOGIC_DIR'}

    def run_(self, *a, cwd=None, stdin=''):
        p = subprocess.run([sys.executable, '-B', SCRIPT] + list(a), cwd=cwd or self.root, env=self.env, input=stdin.encode(),
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return p.returncode, p.stdout.decode()

    def git(self, d, *a):
        subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@t', '-C', d] + list(a), check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def make(self, repo='.'):
        d = os.path.normpath(os.path.join(self.root, repo))
        os.makedirs(d, exist_ok=True)
        self.src = os.path.join(d, 'a.py')
        self.write('import x\ndef limit():\n    n = 5\n    return n\nend = 1\n')
        self.git(d, 'init', '-q'); self.git(d, 'add', '-A'); self.git(d, 'commit', '-qm', 'x')
        self.assertEqual(self.run_('init')[0], 0)
        self.entry = os.path.join(self.root, '.code-logic', 'entries', 'pay.md')
        with open(self.entry, 'w') as f:
            f.write(ENTRY % os.path.normpath(os.path.join(repo, 'a.py')))
        self.assertIn('NEW', self.run_('check')[1])
        self.assertEqual(self.run_('accept', 'PAY-01')[0], 0)
        self.assertEqual(self.run_('check')[0], 0)
        return d

    def write(self, t):
        with open(self.src, 'w') as f:
            f.write(t)

    def test_no_store(self):
        self.assertEqual(self.run_('check')[0], 3)

    def test_change_move_delete(self):
        self.make()
        self.write('# new\nimport x\ndef limit():\n    n = 5\n    return n\nend = 1\n')
        code, out = self.run_('check')
        self.assertEqual(code, 0); self.assertIn('2-4 -> 3-5', out); self.assertNotIn('RE-READ PAY', out)
        self.assertNotIn('LINES UPDATED', self.run_('check')[1])
        with open(self.entry) as f:
            self.assertIn('a.py:3-5`', f.read())
        self.write('# new\nimport x\ndef limit():\n    n = 6\n    return n\nend = 1\n')
        code, out = self.run_('check')
        self.assertEqual(code, 1); self.assertIn('around line 3', out)
        self.run_('accept', '--moved')
        self.assertEqual(self.run_('check')[0], 1, '--moved must not accept a changed block')
        self.assertIn('RE-READ', self.run_('diff')[1])
        os.remove(self.src)
        self.assertIn('MISSING', self.run_('check')[1])
        self.assertNotEqual(self.run_('accept', 'PAY-01')[0], 0)

    def test_many_repos_and_subfolder(self):
        d = self.make('svc')
        self.write('import x\ndef limit():\n    n = 7\n    return n\n')
        self.assertIn('PAY-01', self.run_('file', 'a.py:3', cwd=d)[1])
        self.assertIn('RE-READ', self.run_('diff', '.', cwd=d)[1])

    def test_rename(self):
        d = self.make()
        self.git(d, 'mv', 'a.py', 'b.py')
        self.assertIn('renamed to b.py', self.run_('diff')[1])

    def test_find_without_accents_and_notes(self):
        self.make()
        with open(self.entry, 'a', encoding='utf-8') as f:
            f.write('\n### PAY-09 · Límite de sesión, Đà Nẵng\n- x\n')
        self.assertIn('PAY-09', self.run_('find', 'limite de sesion')[1])
        self.assertIn('PAY-09', self.run_('find', 'da nang')[1])
        self.assertIn('note pay.md', self.run_('find', 'price')[1])
        self.assertEqual(self.run_('find', 'zzz')[0], 1)

    def test_copies_are_not_guessed(self):
        self.make()
        block = 'def limit():\n    n = 5\n    return n\n'
        self.write('# a\n# b\n' + block + '# c\n' + block)
        self.assertIn('2 identical copies', self.run_('check')[1])
        with open(self.entry) as f:
            self.assertIn('a.py:2-4`', f.read())
        self.run_('accept', '--moved')
        with open(self.entry) as f:
            self.assertIn('a.py:3-5`', f.read())

    CLOSED = ('<?php if (false): // [OFF-1] export button ?>\n<a href="<?= link_to(1) ?>">open</a>\n<?php endif; // end [OFF-1] ?>\n<p>x</p>\n'
              '<?php if (false): // [OFF-1] import button ?>\n<b>all</b>\n<i>\n<a href="<?= link_to(1) ?>">open</a>\n<?php endif; ?>\n')

    def closed(self):
        d = self.make()
        self.page = os.path.join(d, 'views', 'page.php')
        os.makedirs(os.path.dirname(self.page))
        for name, text in (('views/page.php', self.CLOSED), ('lib.php', 'function link_to($x) {\n    return $x;\n}\n'), ('views/other.php', '<?= link_to(2) ?>\n')):
            with open(os.path.join(d, name), 'w') as f:
                f.write(text)
        with open(os.path.join(d, '.code-logic', 'closed.md'), 'w') as f:
            f.write('# Closed\n\nquestion: Open it?\n\n- `OFF-1` — not ready\n')
        self.git(d, 'add', '-A'); self.git(d, 'commit', '-qm', 'y')
        return d

    def before(self, old='', new='', session='', **t):
        ev = {'session_id': session or os.path.basename(self.root), 'cwd': self.root, 'tool_input': t or {'file_path': self.page, 'old_string': old, 'new_string': new}}
        code, out = self.run_('hook', 'before', stdin=json.dumps(ev), cwd='/')
        self.assertEqual(code, 0)
        if not out:
            return ''
        out = json.loads(out)['hookSpecificOutput']
        self.assertEqual(out['permissionDecision'], 'ask')
        return out['permissionDecisionReason']

    def test_closed_places(self):
        d = self.closed()
        first, second = '<?php if (false): // [OFF-1] export button ?>', '<?php if (false): // [OFF-1] import button ?>'
        out = self.run_('closed', 'open')[1]
        self.assertIn('2 of 2', out); self.assertIn('ANOTHER', out)
        self.assertEqual(self.before('<p>x</p>', '<p>y</p>'), '', 'other edits are silent')
        self.assertEqual(self.before('<?php endif; // end [OFF-1] ?>', '<?php endif; ?>'), '')
        self.assertIn('export', self.before(first, '<?php if (true): ?>'))
        self.assertIn('import', self.before('<b>all</b>', '<b>everything</b>'), 'the line below a mark counts')
        cmd = 'python3 %s scope "Reopen export" --open views/page.php:1' % SCRIPT
        self.assertIn('page.php:1', self.before(command=cmd)); self.assertNotIn('import', self.before(command=cmd))
        self.assertEqual(self.before(command='python3 %s find x' % SCRIPT), '')
        s = os.path.basename(self.root)
        self.assertNotEqual(self.run_('scope', 'x', '--open', 'views/page.php:4')[0], 0)
        self.assertEqual(self.run_('scope', 'Reopen export', '--open', 'views/page.php:1', '--files', 'views', '--session', s)[0], 0)
        self.assertEqual(self.before(first, '<?php if (true): ?>'), '')
        self.assertIn('import', self.before(second, '<?php if (true): ?>'))
        self.assertIn('import', self.before(file_path=self.page, content='<p>rewritten</p>\n'))
        self.assertIn('export', self.before(first, 'x', session='someoneelse'))
        with open(self.page, 'w') as f:
            f.write(self.CLOSED.replace(first, '<?php if (true): ?>'))
        code, out = self.run_('review', '--session', s)
        self.assertEqual(code, 0, out); self.assertIn('opened, in scope', out)
        with open(self.page, 'w') as f:
            f.write(self.CLOSED.replace('if (false)', 'if (true)'))
        with open(os.path.join(d, 'lib.php'), 'w') as f:
            f.write('function link_to($x) {\n    return $x + 1;\n}\n')
        code, out = self.run_('review', '--session', s)
        self.assertEqual(code, 1); self.assertIn('OUTSIDE THE SCOPE: views/page.php:5', out)
        self.assertIn('file outside the scope', out); self.assertIn('`link_to` is also used by 2 other files', out)
        self.hook('touch', os.path.join(d, 'lib.php'))
        self.assertIn('`link_to`', self.hook('stop'))
        self.hook('touch', os.path.join(d, 'lib.php'))
        self.assertNotIn('`link_to`', self.hook('stop'))

    def test_review_security_leads(self):
        d = self.closed()
        lib = os.path.join(d, 'lib.php')
        with open(lib, 'w') as f:
            f.write('function link_to($x) {\n    require_permission($x);\n    return $x;\n}\n')
        self.git(d, 'add', '-A'); self.git(d, 'commit', '-qm', 'z')
        with open(lib, 'w') as f:
            f.write("function link_to($x) {\n    $price = $_POST['price'];\n    $role = $_COOKIE['role'];\n    readfile($dir . $x);\n    // api_key = 'abcd1234efgh5678'\n    return $x;\n}\n")
        with open(os.path.join(d, 'new.js'), 'w') as f:
            f.write("el.innerHTML = name;\nconst a = 1;\n")
        code, out = self.run_('review')
        self.assertEqual(code, 0, out)
        for x in ('line 2 money or rights', 'line 3 money or rights', 'line 4 file path', 'line 5 possible secret', 'a check was removed', 'new.js (new)', 'line 1 output without'):
            self.assertIn(x, out)
        self.assertNotIn('abcd1234', out); self.assertNotIn('const a', out.split('\ndiff:')[0], 'not a lead')
        with open(self.src) as f:
            t = f.read()
        with open(self.src, 'w') as f:
            f.write(t.replace('n = 5', 'n = 50'))
        self.assertIn('PAY-01 · Login limit (its lines are changed: re-read', self.run_('review')[1])

    def test_review_without_store_and_on_a_branch(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        self.git(d, 'init', '-q')
        with open(os.path.join(d, 'a.py'), 'w') as f:
            f.write('x = 1\n')
        self.git(d, 'add', '-A'); self.git(d, 'commit', '-qm', 'a')
        self.git(d, 'update-ref', 'refs/remotes/origin/main', 'HEAD')
        with open(os.path.join(d, 'a.py'), 'w') as f:
            f.write('os.system(cmd)\n')
        self.git(d, 'commit', '-qam', 'b')
        code, out = self.run_('review', cwd=d)
        self.assertEqual(code, 0, out); self.assertIn('left origin/main', out); self.assertIn('command or code', out)

    def test_large_review_is_planned_in_parts(self):
        d = self.make()
        for i in range(70):
            os.makedirs(os.path.join(d, 'm%d' % (i // 10)), exist_ok=True)
            with open(os.path.join(d, 'm%d' % (i // 10), 'f%d.py' % i), 'w') as f:
                f.write('import os\n' * 15 + 'def f%d():\n    return %d\n' % (i, i))
        with open(os.path.join(d, 'm0', 'login.py'), 'w') as f:
            f.write('def login():\n    return 1\n')
        os.makedirs(os.path.join(d, '.tool'))
        with open(os.path.join(d, '.tool', 'state.json'), 'w') as f:
            f.write('{}')
        out = self.run_('review')[1]
        self.assertIn('LARGE CHANGE: 71 files', out); self.assertIn('risky files only (--risk): 1 files', out); self.assertIn('part 2 (--part 2)', out)
        self.assertNotIn('.tool', out); self.assertNotIn('diff:', out)
        out = self.run_('review', '--part', '1')[1]
        self.assertNotIn('LARGE', out); self.assertIn('of 71 changed files', out)
        self.assertIn('+def login', out, 'a short part is printed at once')
        self.assertIn('1 of 71', self.run_('review', '--risk')[1])
        out = self.run_('review', '--all')[1]
        self.assertNotIn('LARGE', out); self.assertNotIn('+def login', out)
        path = out.split('diff: ')[1].split(' (')[0]
        with open(path) as f:
            self.assertIn('+def login', f.read())
        os.remove(path)
        self.assertNotEqual(self.run_('review', '--part', '99')[0], 0)

    def test_entries_describe_the_default_branch(self):
        d = self.make()
        main = subprocess.check_output(['git', '-C', d, 'branch', '--show-current']).decode().strip()
        self.git(d, 'update-ref', 'refs/remotes/origin/main', 'HEAD')
        self.git(d, 'checkout', '-qb', 'work')
        self.write('import x\ndef limit():\n    n = 9\n    return n\nend = 1\n')
        self.assertIn('this branch changes its lines', self.run_('review')[1])
        code, out = self.run_('accept', 'PAY-01')
        self.assertNotEqual(code, 0); self.assertIn('different on origin/main', out)
        self.hook('touch', self.src)
        self.assertIn('Leave the entries as they are', self.hook('stop'))
        # the default branch moves on: the entry is out of date and is learned from there, without a checkout
        self.git(d, 'stash'); self.git(d, 'checkout', '-q', main)
        self.write('import x\n\n\ndef limit():\n    n = 6\n    return n\nend = 1\n')
        self.git(d, 'commit', '-qam', 'm'); self.git(d, 'update-ref', 'refs/remotes/origin/main', 'HEAD')
        self.git(d, 'checkout', '-q', 'work'); self.git(d, 'stash', 'pop')
        self.assertIn('learn again from the default branch: show PAY-01', self.run_('review')[1])
        out = self.run_('show', 'PAY-01', '--default')[1]
        self.assertIn('a.py on origin/main [CHANGED]', out); self.assertIn('    5      n = 6', out)
        with open(self.entry) as f:
            t = f.read()
        with open(self.entry, 'w') as f:
            f.write(t.replace('a.py:2-4', 'a.py:4-6'))
        self.assertEqual(self.run_('accept', 'PAY-01', '--default')[0], 0)
        out = self.run_('review')[1]
        self.assertIn('this branch changes its lines', out); self.assertNotIn('learn again', out)
        with open(self.src) as f:
            self.assertIn('n = 9', f.read())
        self.assertEqual(self.run_('accept', 'PAY-01', '--here')[0], 0)

    def test_waiting_rules(self):
        d = self.make()
        self.assertNotEqual(self.run_('wait', 'Limit is 9', '--at', 'a.py:2-4')[0], 0, 'on the default branch')
        self.git(d, 'update-ref', 'refs/remotes/origin/main', 'HEAD')
        self.git(d, 'checkout', '-qb', 'work')
        self.write('import x\ndef limit():\n    n = 9\n    return n\nend = 1\n')
        self.assertNotEqual(self.run_('wait', 'x', '--at', 'a.py:2-99')[0], 0)
        self.assertIn('[waiting]', self.run_('wait', 'Limit', 'is 9', '--at', 'a.py:2-4')[1])
        self.assertEqual(self.run_('wait', 'Limit is 9', '--at', 'a.py:2-4')[1].count('Limit is 9'), 1)
        self.assertIn('only on branch work', self.run_('find', 'limit 9')[1])
        self.assertNotIn('WAITING LIST', self.run_('review')[1])
        self.git(d, 'commit', '-qam', 'n')
        self.assertIn('[waiting]', self.run_('wait')[1])
        self.assertIn('already on the default branch', self.run_('wait', 'Other', '--at', 'a.py:5-5')[1])
        self.write('import x\ndef limit():\n    n = 9\n    return n\nend = 8\n')
        self.run_('wait', 'Other', '--at', 'a.py:5-5')
        self.write('import x\ndef limit():\n    n = 9\n    return n\nend = 2\n'); self.git(d, 'commit', '-qam', 'o')
        self.write('import x\ndef limit():\n    n = 9\n    return n\nend = 3\n')
        self.run_('wait', 'Third', '--at', 'a.py:5-5'); self.git(d, 'commit', '-qam', 'p')
        self.write('import x\ndef limit():\n    n = 9\n    return n\nend = 4\n'); self.git(d, 'commit', '-qam', 'q')
        self.git(d, 'update-ref', 'refs/remotes/origin/main', 'HEAD')
        out = self.run_('wait')[1]
        self.assertIn('work) [MERGED]', out); self.assertIn('BRANCH MERGED, text differs', out)
        self.assertIn('3 of 3 rules', self.run_('review')[1])
        self.assertIn('Nothing is waiting', self.run_('wait', '--drop', '1', '2', '3')[1])

    def branch(self, d):
        return subprocess.check_output(['git', '-C', d, 'branch', '--show-current']).decode().strip()

    def test_merge_made_elsewhere_is_noticed(self):
        """Squash merge pushed from another clone: `find` fetches, notices and asks; nothing is recorded by itself."""
        d = self.make(); main = self.branch(d)
        far, other = tempfile.mkdtemp(), tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, far, True); self.addCleanup(shutil.rmtree, other, True)
        self.git(far, 'init', '-q', '--bare', '-b', main)
        self.git(d, 'remote', 'add', 'origin', far); self.git(d, 'push', '-q', 'origin', main)
        self.git(d, 'checkout', '-qb', 'work')
        self.write('import x\ndef limit():\n    n = 9\n    return n\nend = 1\nmore = 2\n')
        self.run_('wait', 'Limit is 9', '--at', 'a.py:2-4'); self.run_('wait', 'More is 2', '--at', 'a.py:6-6')
        # same branch name checked out, edits carried over to the default branch: not merged
        self.git(d, 'stash'); self.git(d, 'checkout', '-q', main); self.git(d, 'stash', 'pop')
        self.assertEqual(self.run_('wait')[1].count('[waiting]'), 2)
        self.git(d, 'checkout', '-q', 'work')
        self.git(d, 'commit', '-qam', 'n'); self.write('import x\ndef limit():\n    n = 9\n    return n\nend = 1\nmore = 3\n'); self.git(d, 'commit', '-qam', 'o')
        self.git(d, 'push', '-q', 'origin', 'work')
        self.assertNotIn('WAITING LIST', self.run_('find', 'limit')[1])
        self.git(other, 'clone', '-q', far, '.'); self.git(other, 'merge', '-q', '--squash', 'origin/work')
        self.git(other, 'commit', '-qm', 'squash'); self.git(other, 'push', '-q', 'origin', main)
        self.assertNotIn('WAITING LIST', self.run_('find', 'limit')[1], 'fetched less than an hour ago')
        self.env['TMPDIR'] = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, self.env['TMPDIR'], True)
        with open(self.entry) as f:
            before = f.read()
        out = self.run_('find', 'limit')[1]
        self.assertIn('2 of 2 rules', out); self.assertIn('ask the user', out)
        out = self.run_('wait')[1]
        self.assertIn('[MERGED]', out); self.assertIn('squash or rebase', out)
        with open(self.entry) as f:
            self.assertEqual(f.read(), before)

    def test_merge_that_is_not_pushed(self):
        d = self.make(); main = self.branch(d)
        self.git(d, 'update-ref', 'refs/remotes/origin/' + main, 'HEAD')
        self.git(d, 'checkout', '-qb', 'work')
        self.write('import x\ndef limit():\n    n = 9\n    return n\nend = 1\n')
        self.run_('wait', 'Limit is 9', '--at', 'a.py:2-4'); self.git(d, 'commit', '-qam', 'n')
        self.git(d, 'checkout', '-q', main); self.git(d, 'merge', '-q', '--no-ff', '-m', 'm', 'work'); self.git(d, 'checkout', '-qb', 'next')
        self.assertIn('[MERGED]', self.run_('wait')[1])

    def test_default_branch_is_found_or_nothing_is_recorded(self):
        d = self.make()
        self.git(d, 'branch', '-m', 'develop'); self.git(d, 'checkout', '-qb', 'work')
        self.git(d, 'config', 'init.defaultBranch', 'none')
        self.write('import x\ndef limit():\n    n = 9\n    return n\nend = 1\n')
        for more in ((), ('--default',)):
            code, out = self.run_('accept', 'PAY-01', *more)
            self.assertNotEqual(code, 0, out); self.assertIn('set-head', out)
        self.assertIn('this branch changes its lines', self.run_('review')[1])
        self.assertIn('set-head', self.run_('wait', 'Limit is 9', '--at', 'a.py:2-4')[1])
        self.git(d, 'config', 'init.defaultBranch', 'develop')
        self.assertIn('different on develop', self.run_('accept', 'PAY-01')[1])
        self.git(d, 'update-ref', 'refs/remotes/up/trunk', 'develop'); self.git(d, 'update-ref', 'refs/remotes/up/main', 'develop')
        self.git(d, 'symbolic-ref', 'refs/remotes/up/HEAD', 'refs/remotes/up/trunk')
        self.assertIn('different on up/trunk', self.run_('accept', 'PAY-01')[1])

    def test_keep_entry(self):
        self.closed()
        with open(self.entry) as f:
            t = f.read()
        with open(self.entry, 'w') as f:
            f.write(t.replace('- Blocks', 'keep: agreed with legal\n- Blocks'))
        self.page = self.src
        self.assertIn('agreed with legal', self.before('    n = 5', '    n = 50'))
        self.assertEqual(self.before('end = 1', 'end = 2'), '')
        self.run_('scope', 'raise limit', '--open', 'PAY-01', '--session', os.path.basename(self.root))
        self.assertEqual(self.before('    n = 5', '    n = 50'), '')

    def test_terms_across_languages(self):
        self.make()
        self.assertIn('terms.md', self.run_('find', 'ログイン制限')[1])
        with open(os.path.join(self.root, '.code-logic', 'terms.md'), 'w', encoding='utf-8') as f:
            f.write('# Terms\n\n- connexion = login = ログイン\n- límite = 制限 = limit\n')
        for q in ('ログイン 制限', 'ログイン制限', 'ログインの制限', 'login limit', 'límite connexion', 'connexion 5'):
            code, out = self.run_('find', q)
            self.assertEqual(code, 0, q); self.assertIn('PAY-01', out, q); self.assertNotIn('Closest', out, q)
        self.assertNotIn('PAY-01', self.run_('find', '退会')[1])

    def test_find_read_prints_rule_and_code_at_once(self):
        self.make()
        out = self.run_('find', 'login', '--read')[1]
        for x in ('Blocks after 5', 'a.py:2-4 [OK]', '    3      n = 5'):
            self.assertIn(x, out)
        self.assertNotIn('end = 1', out)
        self.write('import x\ndef limit():\n    n = 6\n    api_key = "abcd1234efgh"\n    return n\n')
        out = self.run_('find', 'login', '--read')[1]
        self.assertIn('[CHANGED]', out); self.assertNotIn('n = 6', out); self.assertNotIn('abcd1234', out)
        self.assertNotEqual(self.run_('find', '--read')[0], 0)

    def test_review_of_a_small_change_is_one_call(self):
        d = self.make()
        big = os.path.join(d, 'old.py')
        with open(big, 'w') as f:
            f.write('def old_helper():\n    check_permission()\n' + ''.join('    x%d = 1\n' % i for i in range(60)))
        self.git(d, 'add', '-A'); self.git(d, 'commit', '-qm', 'y')
        os.remove(big)
        self.write('import x\ndef limit():\n    n = 9\n    return n\nend = 1\n')
        out = self.run_('review')[1]
        self.assertIn('+    n = 9', out); self.assertIn('Blocks after 5', out)
        self.assertIn('deleted: old.py (', out); self.assertNotIn('x30', out)
        self.assertIn('a check was removed', out); self.assertIn('"old_helper"', out)

    def test_reminder_for_uncovered_files_comes_once(self):
        self.make()
        for i, name in enumerate(('b.py', 'c.py')):
            with open(os.path.join(self.root, name), 'w') as f:
                f.write('x = 1\n' * 20)
            self.hook('touch', os.path.join(self.root, name))
            self.assertEqual(name in self.hook('stop'), i == 0)

    def test_partial(self):
        self.make()
        with open(self.entry, 'a') as f:
            f.write('\n### PAY-02 · Limit again\nconfidence: partial (ask)\n- login limit\n\nSources:\n- `a.py:5-5`\n')
        self.run_('accept', 'PAY-02')
        out = self.run_('list', '--partial')[1]
        self.assertIn('PAY-02', out); self.assertNotIn('PAY-01', out); self.assertIn('(1 partial)', out)
        found = self.run_('find', 'login limit')[1]
        self.assertLess(found.index('PAY-01'), found.index('PAY-02'), 'fully traced entries come first')

    def question(self, text='When is a user locked out? Start: sign-in'):
        with open(self.entry) as f:
            t = f.read()
        with open(self.entry, 'w') as f:
            f.write(t.replace('- Blocks', 'verify: %s\n- Blocks' % text, 1))

    def brief(self, *a):
        code, out = self.run_('verify', *a)
        self.assertEqual(code, 0, out); self.assertIn('questions: ', out)
        path = out.split('questions: ')[1].split(' (')[0]
        with open(path) as f:
            text = f.read()
        os.remove(path)
        return text, out

    def test_verify_keeps_the_answer_back_and_lasts_until_a_change(self):
        self.make()
        self.assertNotIn('VERIFIED', self.run_('list')[1], 'an old store looks as before')
        self.assertIn('Nothing to verify', self.run_('verify')[1])
        self.assertIn('no `verify:` line', self.run_('verify', 'PAY-01')[1])
        self.question('Is it 5 attempts?')
        self.assertIn('gives away', self.run_('verify')[1])
        with open(self.entry) as f:
            t = f.read()
        with open(self.entry, 'w') as f:
            f.write(t.replace('Is it 5 attempts?', 'When is a user locked out? Start: sign-in'))
        self.assertIn('[NOT VERIFIED]', self.run_('find', 'login')[1])
        self.assertIn('no second reader was asked', self.run_('verify', 'PAY-01', '--done')[1])
        text = self.brief()[0]
        self.assertIn('When is a user locked out?', text)
        for x in ('Login limit', 'Blocks', 'a.py', '2-4'):
            self.assertNotIn(x, text)
        self.assertEqual(self.run_('verify', 'PAY-01', '--done')[0], 0)
        self.assertIn('[VERIFIED]', self.run_('list')[1]); self.assertIn('second reader on', self.run_('show', 'PAY-01')[1])
        self.assertIn('Nothing to verify', self.run_('verify')[1]); self.assertIn('nothing changed', self.run_('verify', 'PAY-01')[1])
        self.assertNotEqual(self.run_('verify', 'PAY-01', '--done')[0], 0, 'one question file, one verification')
        # shifted lines and a keep: line leave it verified; another statement or new code does not
        self.write('# new\nimport x\ndef limit():\n    n = 5\n    return n\nend = 1\n')
        self.assertIn('LINES UPDATED', self.run_('check')[1])
        with open(self.entry) as f:
            t = f.read()
        with open(self.entry, 'w') as f:
            f.write(t.replace('verify:', 'keep: agreed\nverify:'))
        self.assertIn('[VERIFIED]', self.run_('list')[1])
        with open(self.entry, 'w') as f:
            f.write(t.replace('Blocks after 5', 'Blocks after 5, not for admins'))
        self.assertIn('[NOT VERIFIED]', self.run_('list')[1])
        with open(self.entry, 'w') as f:
            f.write(t.replace('a.py:3-5', 'a.py:2-4'))
        self.write('import x\ndef limit():\n    n = 6\n    return n\nend = 1\n')
        self.run_('accept', 'PAY-01')
        self.assertIn('[NOT VERIFIED]', self.run_('list')[1])
        self.assertIn('not committed on the default branch', self.run_('verify')[1], 'an edit that is not committed')

    def test_verify_never_records_a_branch(self):
        d = self.make(); self.question(); main = self.branch(d)
        self.git(d, 'config', 'init.defaultBranch', main)
        self.git(d, 'checkout', '-qb', 'work')
        self.write('import x\ndef limit():\n    n = 9\n    return n\nend = 1\n'); self.git(d, 'commit', '-qam', 'n')
        tip = subprocess.check_output(['git', '-C', d, 'rev-parse', main]).decode().strip()
        self.assertIn(tip[:12], self.brief()[0], 'the default branch is read, whatever is checked out')
        self.assertEqual(self.run_('accept', 'PAY-01', '--here')[0], 0)
        self.assertIn('not committed on the default branch', self.run_('verify', 'PAY-01', '--done')[1])
        self.assertIn('[NOT VERIFIED]', self.run_('list')[1]); self.assertIn('Nothing to verify', self.run_('verify')[1])
        # merged after the second reader was asked: that reader saw the older code
        self.git(d, 'checkout', '-q', main); self.git(d, 'merge', '-q', 'work')
        self.assertNotEqual(self.run_('verify', 'PAY-01', '--done')[0], 0)
        self.brief(); self.assertEqual(self.run_('verify', 'PAY-01', '--done')[0], 0)

    def test_verify_in_batches(self):
        self.make()
        with open(self.entry, 'a') as f:
            f.write(''.join('\n### ACC-0%d · Rule\nverify: Who may do it?\n- x\n- `a.py:5-5`\n' % i for i in range(1, 9)))
        self.assertIn('accept ACC-01 first', self.run_('verify')[1])
        self.run_('accept', *['ACC-0%d' % i for i in range(1, 9)])
        text, out = self.brief()
        self.assertEqual(text.count('Who may'), 6); self.assertIn('2 more after these: verify ACC-07 ACC-08', out)

    def hook(self, name, path=None, **more):
        ev = dict({'session_id': os.path.basename(self.root)}, **more)
        if path:
            ev['tool_input'] = {'file_path': path}
        code, out = self.run_('hook', name, stdin=json.dumps(ev), cwd='/')
        self.assertEqual(code, 0)
        return json.loads(out)['hookSpecificOutput']['additionalContext'] if out else ''

    def test_hooks(self):
        self.make()
        self.assertEqual(self.hook('stop'), '')
        for n in (7, 8, 9):  # several edits in one turn
            self.write('import x\ndef limit():\n    n = %d\n    return n\nend = 1\n' % n)
            self.assertEqual(self.hook('touch', self.src), '', 'silent while working')
        self.assertEqual(self.hook('stop', background_tasks=[{'type': 'subagent'}]), '')
        self.assertEqual(self.hook('stop', stop_hook_active=True), '')
        self.assertEqual(self.hook('stop').count('PAY-01'), 1)
        self.hook('touch', self.src)
        self.assertEqual(self.hook('stop'), '', 'not repeated')
        self.run_('accept', 'PAY-01'); self.hook('touch', self.src); self.hook('stop')
        self.write('import x\ndef limit():\n    n = 1\n    return n\nend = 1\n'); self.hook('touch', self.src)
        self.assertIn('PAY-01', self.hook('stop'), 'news again after it was brought up to date')

    def test_search_is_stopped_once_until_the_index_was_asked(self):
        def call(session, tool, **t):
            data = {'session_id': session + os.path.basename(self.root), 'tool_name': tool, 'tool_input': t}
            code, out = self.run_('hook', 'search', stdin=json.dumps(data))
            self.assertEqual(code, 0)
            return out
        bash = 'mcp__remote-devices__device_bash'
        for cmd in ('git log | grep fix', 'grep -n x one.py', 'grep -rn x storage/logs', 'git grep x -- "*.tpl"', 'cat a.py', 'echo "use grep -r"', 'grep -rn x . --include=*.md', 'rg -g "*.twig" x', 'python3 logic.py find grep'):
            self.assertEqual(call('a', bash, command=cmd), '', cmd)
        out = call('a', bash, command='cd /x && git grep -n "buy_count" -- app | head')
        self.assertIn('"deny"', out); self.assertIn('select:mcp__remote-devices__codebase-memory-mcp__list_projects', out); self.assertIn('buy_count', out)
        self.assertEqual(call('a', bash, command='git grep -n buy_count -- app'), '', 'never twice')
        for i, cmd in enumerate(('grep -rn x app', 'rg x', 'find . -name "*.php" | xargs grep -l -r x', 'grep -E "a|b" -r src', 'grep -rn x . --exclude-dir=vendor 2>/dev/null', 'LC_ALL=C git -C /r grep x', 'ls\nrg -t php x')):
            self.assertIn('"deny"', call('c%d' % i, 'Bash', command=cmd), cmd)
        self.assertIn('select:mcp__codebase-memory-mcp__', call('d', 'Grep', pattern='x'))
        self.assertEqual(call('e', 'mcp__codebase-memory-mcp__search_graph', project='p'), '')
        self.assertEqual(call('e', 'Grep', pattern='x'), '')
        call('f', 'mcp__codebase-memory-mcp__list_projects')
        self.assertIn('"deny"', call('f', 'Grep', pattern='x'), 'listing is not asking')

    def test_find_with_nothing_prints_the_index_calls(self):
        self.assertIn('search_graph(project, query="zzz")', self.run_('find', 'zzz')[1])
        self.make()
        out = self.run_('find', 'zzz', '--read')[1]
        self.assertIn('search_graph(project, query="zzz")', out); self.assertIn('confidence: partial', out)

    def test_hook_shift_undo_and_new_files(self):
        self.make()
        self.write('# one\n# two\nimport x\ndef limit():\n    n = 5\n    return n\nend = 1\n')
        self.hook('touch', self.src)
        self.assertEqual(self.hook('stop'), '')
        with open(self.entry) as f:
            self.assertIn('a.py:4-6`', f.read())
        for name in ('b.py', 'readme.md', 'test_b.py', 'small.py'):
            with open(os.path.join(self.root, name), 'w') as f:
                f.write('x = 1\n' * (1 if name == 'small.py' else 20))
            self.hook('touch', os.path.join(self.root, name))
        self.hook('touch', self.entry)
        out = self.hook('stop')
        self.assertIn('b.py.', out); self.assertNotIn('readme', out); self.assertNotIn('test_b', out); self.assertNotIn('small.py', out); self.assertNotIn('pay.md', out)
        self.hook('touch', os.path.join(self.root, 'b.py'))
        self.assertEqual(self.hook('stop'), '')
        self.assertEqual(self.run_('hook', 'stop', stdin='broken'), (0, ''))

    def test_secret_refused_and_not_stored(self):
        self.make()
        with open(os.path.join(self.root, '.code-logic', 'lock.json')) as f:
            lock = f.read()
        self.assertNotIn('def limit', lock)
        with open(self.entry, 'a') as f:
            f.write('\n### PAY-02 · x\n- AKIA' + 'A' * 16 + '\n- `a.py:1-1`\n')
        self.assertIn('secret', self.run_('accept', 'PAY-02')[1])

    def test_antigravity_closed_places(self):
        d = self.closed()
        first, second = '<?php if (false): // [OFF-1] export button ?>', '<?php if (false): // [OFF-1] import button ?>'
        conv = 'agy-conv-' + os.path.basename(self.root)

        def agy_before(tool_name, **args):
            ev = {'conversationId': conv, 'hookEventName': 'PreToolUse', 'cwd': d, 'toolCall': {'name': tool_name, 'args': args}}
            code, out = self.run_('hook', 'before', stdin=json.dumps(ev), cwd='/')
            self.assertEqual(code, 0)
            return json.loads(out)

        self.assertEqual(agy_before('edit_file', Path=self.page, Target='<p>x</p>', Replacement='<p>y</p>'), {})
        res = agy_before('edit_file', Path=self.page, Target=first, Replacement='<?php if (true): ?>')
        self.assertEqual(res['decision'], 'force_ask')
        self.assertIn('export', res['reason'])
        res_edits = agy_before('edit_file', Path=self.page, Edits=[{'Target': second, 'Replacement': '<?php if (true): ?>'}])
        self.assertEqual(res_edits['decision'], 'force_ask')
        self.assertIn('import', res_edits['reason'])
        res_write = agy_before('write_file', Path=self.page, Content='<p>rewritten</p>\n')
        self.assertEqual(res_write['decision'], 'force_ask')
        cmd = 'python3 %s scope "Reopen export" --open views/page.php:1' % SCRIPT
        res_scope = agy_before('run_command', CommandLine=cmd)
        self.assertEqual(res_scope['decision'], 'force_ask')
        self.assertIn('page.php:1', res_scope['reason'])
        self.assertEqual(self.run_('scope', 'Reopen export', '--open', 'views/page.php:1', '--files', 'views', '--session', conv)[0], 0)
        self.assertEqual(agy_before('run_command', CommandLine='git status'), {})
        self.assertEqual(agy_before('run_command', CommandLine='echo "unclosed'), {})
        self.assertEqual(agy_before('edit_file', Path=self.page, Target=first, Replacement='<?php if (true): ?>'), {})

    def test_antigravity_stop_and_touch(self):
        self.make()
        conv = 'agy-stop-' + os.path.basename(self.root)

        def agy_hook(name, tool_name='', args=None, **more):
            ev = dict({'conversationId': conv, 'hookEventName': 'Stop' if name == 'stop' else 'PostToolUse'}, **more)
            if tool_name:
                ev['toolCall'] = {'name': tool_name, 'args': args or {}}
            code, out = self.run_('hook', name, stdin=json.dumps(ev), cwd='/')
            self.assertEqual(code, 0)
            return json.loads(out)

        self.assertEqual(agy_hook('stop', terminationReason='NO_TOOL_CALL', fullyIdle=True, continuationActive=False), {})
        self.write('import x\ndef limit():\n    n = 7\n    return n\nend = 1\n')
        self.assertEqual(agy_hook('touch', 'edit_file', {'Path': self.src}), {})
        self.assertEqual(agy_hook('stop', terminationReason='NO_TOOL_CALL', fullyIdle=True, continuationActive=True), {})
        self.assertEqual(agy_hook('stop', terminationReason='NO_TOOL_CALL', fullyIdle=False, continuationActive=False), {})
        self.assertEqual(agy_hook('stop', terminationReason='USER_CANCELED', fullyIdle=True, continuationActive=False), {})
        res = agy_hook('stop', terminationReason='NO_TOOL_CALL', fullyIdle=True, continuationActive=False)
        self.assertEqual(res['decision'], 'continue')
        self.assertIn('PAY-01', res['reason'])

    def test_antigravity_search_guard(self):
        def call(conv, tool, **args):
            ev = {'conversationId': conv + os.path.basename(self.root), 'hookEventName': 'PreToolUse', 'toolCall': {'name': tool, 'args': args}}
            code, out = self.run_('hook', 'search', stdin=json.dumps(ev))
            self.assertEqual(code, 0)
            return json.loads(out)

        res = call('ag1', 'run_command', CommandLine='cd /x && git grep -n "buy_count" -- app | head')
        self.assertEqual(res['decision'], 'deny')
        self.assertIn('mcp_codebase-memory-mcp_*', res['reason'])
        self.assertIn('buy_count', res['reason'])
        self.assertEqual(call('ag1', 'run_command', CommandLine='git grep -n buy_count -- app'), {})
        res_grep = call('ag2', 'grep_search', Query='buy_count', SearchPath='src')
        self.assertEqual(res_grep['decision'], 'deny')
        self.assertEqual(call('ag3', 'grep_search', Query='x', SearchPath='src', Includes=['*.md']), {})
        self.assertEqual(call('ag4', 'mcp_codebase-memory-mcp_search_graph', project='p'), {})
        self.assertEqual(call('ag4', 'grep_search', Query='x', SearchPath='src'), {})
        self.assertEqual(call('ag5', 'call_mcp_tool', ServerName='codebase-memory-mcp', ToolName='list_projects'), {})
        self.assertEqual(call('ag5', 'grep_search', Query='x', SearchPath='src')['decision'], 'deny')
        self.assertEqual(call('ag6', 'call_mcp_tool', ServerName='codebase-memory-mcp', ToolName='search_graph', Arguments={'query': 'x'}), {})
        self.assertEqual(call('ag6', 'grep_search', Query='x', SearchPath='src'), {})
        self.assertEqual(call('ag7', 'call_mcp_tool', ServerName='other-mcp', ToolName='search_graph'), {})
        self.assertEqual(call('ag7', 'grep_search', Query='x', SearchPath='src')['decision'], 'deny')

    def test_health_summary(self):
        d = self.make()
        code, out = self.run_('health')
        self.assertEqual(code, 0)
        self.assertIn('entries: 1 (1 ok, 0 changed, 0 missing, 0 moved, 0 without source)', out)
        self.assertIn('quality: 0 partial, 0 verified, 0 not verified', out)
        self.assertIn('waiting: 0 rules (0 merged) | files: none', out)

        self.git(d, 'update-ref', 'refs/remotes/origin/main', 'HEAD')
        self.git(d, 'checkout', '-qb', 'work')
        self.write('import x\ndef limit():\n    n = 99\n    return n\nend = 1\n')
        with open(self.entry, 'a') as f:
            f.write('\n### PAY-02 · Partial rule\nconfidence: partial (ask)\nverify: Who can change it?\n- `a.py:2-4`\n')
        with open(os.path.join(self.root, '.code-logic', 'style.md'), 'w') as f:
            f.write('test: pytest\n')
        with open(os.path.join(self.root, '.code-logic', 'closed.md'), 'w') as f:
            f.write('question: Open?\n')
        self.assertEqual(self.run_('wait', 'Branch rule', '--at', 'a.py:2-4')[0], 0)
        code, out = self.run_('health')
        self.assertEqual(code, 0)
        self.assertIn('entries: 2 (0 ok, 2 changed, 0 missing, 0 moved, 0 without source)', out)
        self.assertIn('quality: 1 partial, 0 verified, 1 not verified', out)
        self.assertIn('waiting: 1 rules (0 merged) | files: style.md, closed.md', out)

    def test_nested_store_detection(self):
        parent = tempfile.mkdtemp(prefix='cm-parent-')
        self.addCleanup(lambda: shutil.rmtree(parent, ignore_errors=True))
        for sub in ('repo-a', 'repo-b'):
            p = os.path.join(parent, sub)
            os.makedirs(p)
            self.assertEqual(self.run_('init', p)[0], 0)
        code, out = self.run_('list', cwd=parent)
        self.assertEqual(code, 3)
        self.assertIn('repo-a/.code-logic, repo-b/.code-logic', out)
        self.assertIn('CODE_LOGIC_DIR', out)

        code, out = self.run_('init', parent)
        self.assertEqual(code, 0)
        self.assertIn('Warning: existing stores in subfolders', out)

        repo_c = os.path.join(parent, 'repo-c')
        os.makedirs(repo_c)
        code, out = self.run_('init', repo_c)
        self.assertEqual(code, 0)
        self.assertIn('Warning: an existing store already exists above', out)

    def test_handoff_auto_save_and_long_chat_notice(self):
        d = self.make()
        code, out = self.run_('handoff')
        self.assertEqual(code, 0)
        self.assertIn('No active handoff', out)

        code, out = self.run_('handoff', '--note', 'Wait for PM confirmation')
        self.assertEqual(code, 0)
        self.assertIn('Saved handoff', out)
        code, out = self.run_('handoff')
        self.assertEqual(code, 0)
        self.assertIn('Wait for PM confirmation', out)
        self.assertEqual(self.run_('handoff', '--clear')[0], 0)
        self.assertIn('No active handoff', self.run_('handoff')[1])

        transcript = os.path.join(d, 'transcript.jsonl')
        with open(transcript, 'w') as f:
            f.write('x' * (301 * 1024))
        conv = 'agy-handoff-' + os.path.basename(d)
        self.write('import x\ndef limit():\n    n = 7\n    return n\nend = 1\n')
        touch_ev = {'conversationId': conv, 'hookEventName': 'PostToolUse', 'toolCall': {'name': 'edit_file', 'args': {'Path': self.src}}}
        self.assertEqual(self.run_('hook', 'touch', stdin=json.dumps(touch_ev), cwd='/')[0], 0)
        stop_ev = {'conversationId': conv, 'hookEventName': 'Stop', 'terminationReason': 'NO_TOOL_CALL', 'fullyIdle': True,
                   'continuationActive': False, 'transcriptPath': transcript, 'lastUserInput': 'Update limit to 7'}
        code, out = self.run_('hook', 'stop', stdin=json.dumps(stop_ev), cwd='/')
        self.assertEqual(code, 0)
        res = json.loads(out)
        self.assertEqual(res['decision'], 'continue')
        self.assertIn('getting long', res['reason'])
        self.assertIn('handoff', res['reason'])

        code, hout = self.run_('handoff')
        self.assertEqual(code, 0)
        self.assertIn('Update limit to 7', hout)
        self.assertIn('a.py', hout)
        self.assertIn('PAY-01', hout)

        self.write('import x\ndef limit():\n    n = 8\n    return n\nend = 1\n')
        self.assertEqual(self.run_('hook', 'touch', stdin=json.dumps(touch_ev), cwd='/')[0], 0)
        code, out2 = self.run_('hook', 'stop', stdin=json.dumps(stop_ev), cwd='/')
        self.assertEqual(code, 0)
        self.assertNotIn('getting long', json.loads(out2).get('reason', ''))
        self.run_('handoff', '--clear')

    def test_secret_guard_redaction_and_dummy_filter(self):
        d = self.make()
        cfg = os.path.join(d, 'config.py')
        with open(cfg, 'w') as f:
            f.write('API_KEY = "your_api_key_here"\nPASSWORD = "dummy_12345678"\nREAL_ENV = os.environ.get("API_KEY")\n')
        env_ex = os.path.join(d, '.env.example')
        with open(env_ex, 'w') as f:
            f.write('API_KEY=your_api_key_here\n')
        env_real = os.path.join(d, '.env')
        with open(env_real, 'w') as f:
            f.write('DB_PASSWORD=SuperSecretProd999!\n')

        # Clean dummy/env file + .env.example should be silent on read
        self.assertEqual(json.loads(self.run_('hook', 'read', stdin=json.dumps({'conversationId': 'c1', 'toolCall': {'name': 'read_file', 'args': {'Path': cfg}}}))[1]), {})
        self.assertEqual(json.loads(self.run_('hook', 'read', stdin=json.dumps({'conversationId': 'c1', 'toolCall': {'name': 'read_file', 'args': {'Path': env_ex}}}))[1]), {})

        # Real .env must prompt for permission
        res_env = json.loads(self.run_('hook', 'read', stdin=json.dumps({'conversationId': 'c1', 'toolCall': {'name': 'read_file', 'args': {'Path': env_real}}}))[1])
        self.assertEqual(res_env['decision'], 'force_ask')
        self.assertIn('.env', res_env['reason'])
        self.assertNotIn('SuperSecretProd999!', res_env['reason'])

        # Real secret in code triggers redacted ask on both Antigravity and Claude Code
        raw_secret = 'AKIAIOSFODNN7REALKEY'
        raw_pw = '9f8e7d6c5b4a3210fedcba'
        with open(cfg, 'a') as f:
            f.write('AWS = "%s"\npassword = "%s"\n' % (raw_secret, raw_pw))
        res_agy = json.loads(self.run_('hook', 'read', stdin=json.dumps({'conversationId': 'c1', 'toolCall': {'name': 'read_file', 'args': {'Path': cfg}}}))[1])
        self.assertEqual(res_agy['decision'], 'force_ask')
        self.assertIn('<REDACTED:len=20>', res_agy['reason'])
        self.assertIn('<REDACTED:len=22>', res_agy['reason'])
        self.assertNotIn(raw_secret, res_agy['reason'])
        self.assertNotIn(raw_pw, res_agy['reason'])

        res_claude = json.loads(self.run_('hook', 'read', stdin=json.dumps({'session_id': 's1', 'tool_name': 'Read', 'tool_input': {'file_path': cfg}}))[1])
        self.assertEqual(res_claude['hookSpecificOutput']['permissionDecision'], 'ask')
        self.assertNotIn(raw_secret, res_claude['hookSpecificOutput']['permissionDecisionReason'])

        # Antigravity view_file uses AbsolutePath
        res_view_ex = json.loads(self.run_('hook', 'read', stdin=json.dumps({'conversationId': 'c1', 'toolCall': {'name': 'view_file', 'args': {'AbsolutePath': env_ex}}}))[1])
        self.assertEqual(res_view_ex, {})
        res_view_env = json.loads(self.run_('hook', 'read', stdin=json.dumps({'conversationId': 'c1', 'toolCall': {'name': 'view_file', 'args': {'AbsolutePath': env_real}}}))[1])
        self.assertEqual(res_view_env['decision'], 'force_ask')
        self.assertIn('.env', res_view_env['reason'])
        self.assertNotIn('SuperSecretProd999!', res_view_env['reason'])
        res_view_cfg = json.loads(self.run_('hook', 'read', stdin=json.dumps({'conversationId': 'c1', 'toolCall': {'name': 'view_file', 'args': {'AbsolutePath': cfg}}}))[1])
        self.assertEqual(res_view_cfg['decision'], 'force_ask')
        self.assertIn('<REDACTED:len=20>', res_view_cfg['reason'])
        self.assertNotIn(raw_secret, res_view_cfg['reason'])
        self.assertNotIn(raw_pw, res_view_cfg['reason'])

        # hook_before catches new hardcoded secrets even in a brand new file
        new_file = os.path.join(d, 'new_secret.py')
        res_write = json.loads(self.run_('hook', 'before', stdin=json.dumps({'conversationId': 'c1', 'toolCall': {'name': 'write_file', 'args': {'Path': new_file, 'Content': 'api_key = "%s"\n' % raw_pw}}}))[1])
        self.assertEqual(res_write['decision'], 'force_ask')
        self.assertIn('<REDACTED:len=22>', res_write['reason'])
        self.assertNotIn(raw_pw, res_write['reason'])

        # logic.py secrets skips .env with notice, ignores tests/, redacts hits, exits 1
        tfile = os.path.join(d, 'tests', 'test_fake.py')
        os.makedirs(os.path.dirname(tfile))
        with open(tfile, 'w') as f:
            f.write('AWS = "%s"\n' % raw_secret)
        code, out = self.run_('secrets', d)
        self.assertEqual(code, 1)
        self.assertIn('skipped sensitive file', out)
        self.assertIn('<REDACTED:len=20>', out)
        self.assertNotIn(raw_secret, out)
        self.assertNotIn(raw_pw, out)
        self.assertNotIn('test_fake.py', out)

    def test_antigravity_marketplace_packaging(self):
        repo = os.path.dirname(os.path.dirname(os.path.abspath(SCRIPT)))
        agy_manifest_path = os.path.join(repo, '.antigravity-plugin', 'plugin.json')
        self.assertTrue(os.path.isfile(agy_manifest_path))
        self.assertFalse(os.path.exists(os.path.join(repo, 'plugin.json')))
        self.assertTrue(os.path.isfile(os.path.join(repo, '.antigravity-plugin', 'README.md')))

        manifests = {}
        for rel in ('.antigravity-plugin/plugin.json', 'hooks.json', 'hooks/hooks.json', '.claude-plugin/plugin.json', '.claude-plugin/marketplace.json'):
            with open(os.path.join(repo, rel), encoding='utf-8') as f:
                manifests[rel] = json.load(f)

        agy = manifests['.antigravity-plugin/plugin.json']
        for key in ('$schema', 'license', 'homepage', 'keywords', 'description', 'logo', 'suggestedPrompts'):
            self.assertIn(key, agy)
        self.assertLessEqual(len(agy['description']), 160)
        self.assertLessEqual(len(agy['suggestedPrompts']), 3)
        self.assertTrue(os.path.isfile(os.path.join(repo, agy['logo'])))

        claude_agents = manifests['.claude-plugin/plugin.json'].get('agents', [])
        self.assertIn('./agents/claude/reader.md', claude_agents)
        self.assertTrue(os.path.isfile(os.path.join(repo, 'agents', 'claude', 'reader.md')))

        self.assertTrue(os.stat(SCRIPT).st_mode & 0o111)

        hooks_cfg = manifests['hooks.json']['code-mate']
        self.assertTrue(hooks_cfg.get('enabled'))
        search_matcher = hooks_cfg['PreToolUse'][0]['matcher']
        self.assertIn('call_mcp_tool', search_matcher)
        cmds = []
        for event in ('PreToolUse', 'PostToolUse'):
            for entry in hooks_cfg.get(event, []):
                for h in entry.get('hooks', []):
                    cmds.append(h['command'])
        for h in hooks_cfg.get('Stop', []):
            cmds.append(h['command'])
        for cmd in cmds:
            for bad in ('command -v', '$(', 'case ', 'printf', '/dev/null'):
                self.assertNotIn(bad, cmd, 'POSIX-only syntax in hooks.json command: %s' % cmd)

        with open(os.path.join(repo, 'skills', 'change', 'SKILL.md'), encoding='utf-8') as f:
            fm = f.read().split('---', 2)[1]
        self.assertIn('user-invocable: false', fm)
        self.assertIn('disable-slash-command: true', fm)

    def test_init_zipapp_runs_standalone(self):
        self.make()
        copy = os.path.join(self.root, '.code-logic', 'logic.py')
        self.assertTrue(os.path.isfile(copy))
        self.assertTrue(os.stat(copy).st_mode & 0o111)
        for args, expected in (
            (('check',), '0 to RE-READ'),
            (('find', 'limit'), 'PAY-01'),
            (('health',), 'entries: 1 (1 ok'),
        ):
            p = subprocess.run(
                [sys.executable, '-B', copy] + list(args),
                cwd=self.root,
                env=self.env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
            self.assertEqual(p.returncode, 0, p.stdout.decode())
            self.assertIn(expected, p.stdout.decode())
        # Refreshing from the zipapp copy itself must succeed
        other = tempfile.mkdtemp()
        try:
            p = subprocess.run(
                [sys.executable, '-B', copy, 'init', other],
                cwd=other,
                env=self.env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
            self.assertEqual(p.returncode, 0, p.stdout.decode())
            self.assertTrue(os.path.isfile(os.path.join(other, '.code-logic', 'logic.py')))
        finally:
            shutil.rmtree(other, ignore_errors=True)

    def test_v017_find_context_doctor_and_secret_ignore(self):
        self.make()
        # Natural-language prompt with words absent from store still finds PAY-01 as full match
        code, out = self.run_('find', 'sửa lỗi login limit')
        self.assertEqual(code, 0, out)
        self.assertIn('PAY-01', out)
        self.assertNotIn('Closest:', out)
        # context command
        code, out = self.run_('context', 'login limit')
        self.assertEqual(code, 0, out)
        self.assertIn('PAY-01', out)
        # doctor reports up-to-date zipapp copy
        code, out = self.run_('doctor')
        self.assertEqual(code, 0, out)
        self.assertIn('up to date (0.17.0)', out)
        # secrets-ignore allowlist works via CLI
        with open(os.path.join(self.root, 'cfg.py'), 'w', encoding='utf-8') as f:
            f.write("api_key = 'z9X8c7V6b5N4m3K2'  # code-mate:ignore-secret\n")
            f.write("DB_PASSWORD=IGNORED_TOKEN_999\n")
        with open(os.path.join(self.root, '.code-logic', 'secrets-ignore'), 'w', encoding='utf-8') as f:
            f.write("IGNORED_TOKEN_999\n")
        code, out = self.run_('secrets', 'cfg.py')
        self.assertEqual(code, 0, out)
        self.assertIn('No hardcoded secrets found', out)


if __name__ == '__main__':
    unittest.main()
