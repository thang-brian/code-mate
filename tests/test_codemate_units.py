"""Direct unit tests for codemate package modules."""
from __future__ import annotations

import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

SCRIPTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scripts')
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

from codemate import hooks, review, secrets, store  # noqa: E402
from codemate.hooks import edit as edit_hook, search as search_hook, stop as stop_hook  # noqa: E402


class SecretsUnitTests(unittest.TestCase):
    def test_secret_match_filters_dummy_and_env(self) -> None:
        self.assertFalse(secrets.secret_match("api_key = 'your_dummy_key_here'"))
        self.assertFalse(secrets.secret_match("password = os.environ.get('DB_PASS')"))
        self.assertFalse(secrets.secret_match("DB_PASSWORD=changeme123"))
        self.assertTrue(secrets.secret_match("api_key = 'z9X8c7V6b5N4m3K2'"))
        self.assertTrue(secrets.secret_match("DB_PASSWORD=ProdRealP4ss987!"))

    def test_redact_line_masks_real_secret_only(self) -> None:
        redacted = secrets.redact_line("DB_PASSWORD=ProdRealP4ss987!")
        self.assertIn('<REDACTED:len=16>', redacted)
        self.assertNotIn('ProdRealP4ss987!', redacted)
        dummy = "api_key = 'example_value_123'"
        self.assertEqual(secrets.redact_line(dummy), dummy)


class ReviewLeadsUnitTests(unittest.TestCase):
    def test_leads_uses_unified_secret_filter(self) -> None:
        before = "x = 1\n"
        after = (
            "x = 1\n"
            "api_key = 'example_placeholder_key'\n"
            "token = os.environ['API_TOKEN']\n"
            "DB_PASSWORD=ProdRealP4ss987!\n"
        )
        rows = review.leads('app.py', before, after)
        secret_rows = [r for r in rows if 'possible secret' in r]
        self.assertEqual(secret_rows, ['look: line 4 possible secret (text not shown)'])


class StoreUnitTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = os.path.realpath(tempfile.mkdtemp())
        self.store_dir = os.path.join(self.root, '.code-logic')
        os.makedirs(os.path.join(self.store_dir, 'entries'))

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def test_line_hashes_cached_and_batched_follow(self) -> None:
        src_path = os.path.join(self.root, 'mod.py')
        with open(src_path, 'w', encoding='utf-8') as f:
            f.write("def alpha():\n    return 1\n\ndef beta():\n    return 2\n")
        entry_path = os.path.join(self.store_dir, 'entries', 'rules.md')
        with open(entry_path, 'w', encoding='utf-8') as f:
            f.write(
                "### R-01 · Alpha rule\n"
                "- Returns 1.\n"
                "- `mod.py:1-2`\n\n"
                "### R-02 · Beta rule\n"
                "- Returns 2.\n"
                "- `mod.py:4-5`\n"
            )
        st = store.Store(self.store_dir)
        st.put('R-01', 'mod.py', 1, 2)
        st.put('R-02', 'mod.py', 4, 5)
        st.save()

        # Shift both functions down by 2 lines.
        with open(src_path, 'w', encoding='utf-8') as f:
            f.write("# header\n\ndef alpha():\n    return 1\n\ndef beta():\n    return 2\n")
        st2 = store.Store(self.store_dir)
        done = st2.follow(st2.entries)
        self.assertEqual(
            done,
            ['R-01 mod.py:1-2 -> 3-4', 'R-02 mod.py:4-5 -> 6-7'],
        )
        # Subsequent state check uses cached line_hashes.
        st2._files.pop('mod.py', None)
        st2._line_hashes.pop('mod.py', None)
        self.assertEqual(st2.state('R-01', ('mod.py', 3, 4))[0], 'OK')
        st2.line_hashes('mod.py')
        self.assertIn('mod.py', st2._line_hashes)


class HookUnitTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = os.path.realpath(tempfile.mkdtemp())
        self.store_dir = os.path.join(self.root, '.code-logic')
        os.makedirs(os.path.join(self.store_dir, 'entries'))
        self.target = os.path.join(self.root, 'app.php')
        with open(self.target, 'w', encoding='utf-8') as f:
            f.write("// CLOSED\n$a = 1;\n")
        with open(os.path.join(self.store_dir, 'closed.md'), 'w', encoding='utf-8') as f:
            f.write("- `CLOSED` — do not reopen\n")

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def test_hook_before_does_not_mutate_cwd(self) -> None:
        orig_cwd = os.getcwd()
        payload = {
            'cwd': orig_cwd,
            'tool_name': 'Bash',
            'tool_input': {
                'command': 'cd %s && python3 scripts/logic.py scope "reopen" --open app.php:1' % self.root,
            },
        }
        buf = io.StringIO()
        with mock.patch('sys.stdout', buf):
            edit_hook.hook_before(payload)
        self.assertEqual(os.getcwd(), orig_cwd)
        out = json.loads(buf.getvalue())
        self.assertEqual(out['hookSpecificOutput']['permissionDecision'], 'ask')

    def test_cmd_hook_debug_logs_traceback_and_returns_zero(self) -> None:
        err = io.StringIO()
        out = io.StringIO()
        with mock.patch.dict(os.environ, {'CODE_MATE_DEBUG': '1'}), \
             mock.patch('sys.stdin', io.StringIO('{bad json')), \
             mock.patch('sys.stderr', err), \
             mock.patch('sys.stdout', out):
            code = hooks.cmd_hook(['read'])
        self.assertEqual(code, 0)
        self.assertIn('JSONDecodeError', err.getvalue())


class CodexHookUnitTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = os.path.realpath(tempfile.mkdtemp())
        self.store_dir = os.path.join(self.root, '.code-logic')
        os.makedirs(os.path.join(self.store_dir, 'entries'))
        self.target = os.path.join(self.root, 'app.php')
        with open(self.target, 'w', encoding='utf-8') as f:
            f.write("// CLOSED\n$a = 1;\n")
        self.other = os.path.join(self.root, 'helper.py')
        with open(self.other, 'w', encoding='utf-8') as f:
            f.write("def run():\n    return 1\n")
        with open(os.path.join(self.store_dir, 'closed.md'), 'w', encoding='utf-8') as f:
            f.write("- `CLOSED` — do not reopen\n")
        with open(os.path.join(self.store_dir, 'entries', 'rules.md'), 'w', encoding='utf-8') as f:
            f.write("### R-01 · Closed rule\n- Keep closed.\n- `app.php:1-2`\n")
        st = store.Store(self.store_dir)
        st.put('R-01', 'app.php', 1, 2)
        st.save()
        self.sid = 'codex-unit-' + os.path.basename(self.root)

    def tearDown(self) -> None:
        for ext in ('touched', 'json', 'index'):
            p = os.path.join(tempfile.gettempdir(), 'code-mate-%s.%s' % (self.sid.replace('-', '')[:64], ext))
            if os.path.exists(p):
                os.remove(p)
        shutil.rmtree(self.root, ignore_errors=True)

    def test_codex_apply_patch_secret_guard(self) -> None:
        patch = (
            "*** Begin Patch\n"
            "*** Add File: cfg.py\n"
            "+DB_PASSWORD=ProdRealP4ss987!\n"
            "*** End Patch\n"
        )
        payload = {
            'session_id': self.sid,
            'cwd': self.root,
            'tool_name': 'apply_patch',
            'tool_input': {'patch': patch},
        }
        buf = io.StringIO()
        with mock.patch('sys.stdout', buf):
            edit_hook.hook_before(payload)
        out = json.loads(buf.getvalue())
        self.assertEqual(out['hookSpecificOutput']['permissionDecision'], 'deny')
        reason = out['hookSpecificOutput']['permissionDecisionReason']
        self.assertIn('<REDACTED:len=16>', reason)
        self.assertNotIn('ProdRealP4ss987!', reason)

    def test_codex_apply_patch_closed_place_guard(self) -> None:
        patch = (
            "*** Begin Patch\n"
            "*** Update File: app.php\n"
            "@@\n"
            "-// CLOSED\n"
            " $a = 1;\n"
            "*** End Patch\n"
        )
        payload = {
            'session_id': self.sid,
            'cwd': self.root,
            'tool_name': 'apply_patch',
            'tool_input': {'patch': patch},
        }
        buf = io.StringIO()
        with mock.patch('sys.stdout', buf):
            edit_hook.hook_before(payload)
        out = json.loads(buf.getvalue())
        self.assertEqual(out['hookSpecificOutput']['permissionDecision'], 'deny')
        self.assertIn('CLOSED', out['hookSpecificOutput']['permissionDecisionReason'])

    def test_codex_apply_patch_touch_and_stop(self) -> None:
        patch = (
            "*** Begin Patch\n"
            "*** Update File: app.php\n"
            "@@\n"
            "-// CLOSED\n"
            " $a = 1;\n"
            "*** Update File: helper.py\n"
            "@@\n"
            "-    return 1\n"
            "+    return 2\n"
            "*** End Patch\n"
        )
        touch_payload = {
            'session_id': self.sid,
            'cwd': self.root,
            'tool_name': 'apply_patch',
            'tool_input': {'patch': patch},
        }
        edit_hook.hook_touch(touch_payload)
        touched_file = os.path.join(tempfile.gettempdir(), 'code-mate-%s.touched' % self.sid.replace('-', '')[:64])
        with open(touched_file, encoding='utf-8') as f:
            rows = [json.loads(line) for line in f if line.strip()]
        self.assertEqual({r[1] for r in rows}, {self.target, self.other})

        # Modify app.php so hook_stop sees the cited entry as changed.
        with open(self.target, 'w', encoding='utf-8') as f:
            f.write("$a = 1;\n")
        stop_payload = {
            'session_id': self.sid,
            'turn_id': 'turn-1',
            'cwd': self.root,
        }
        buf = io.StringIO()
        with mock.patch('sys.stdout', buf):
            stop_hook.hook_stop(stop_payload)
        out = json.loads(buf.getvalue())
        self.assertEqual(set(out.keys()), {'decision', 'reason'})
        self.assertEqual(out['decision'], 'block')
        self.assertIn('R-01', out['reason'])

    def test_codex_search_guard_exec_command(self) -> None:
        payload = {
            'session_id': self.sid,
            'cwd': self.root,
            'tool_name': 'exec_command',
            'tool_input': {'cmd': 'rg foo src/'},
        }
        buf1 = io.StringIO()
        with mock.patch('sys.stdout', buf1):
            search_hook.hook_search(payload)
        out1 = json.loads(buf1.getvalue())
        self.assertEqual(out1['hookSpecificOutput']['permissionDecision'], 'deny')
        self.assertNotIn('ToolSearch', out1['hookSpecificOutput']['permissionDecisionReason'])

        buf2 = io.StringIO()
        with mock.patch('sys.stdout', buf2):
            search_hook.hook_search(payload)
        self.assertEqual(buf2.getvalue(), '')

    def test_codex_scope_cmd(self) -> None:
        payload = {
            'session_id': self.sid,
            'cwd': self.root,
            'tool_name': 'exec_command',
            'tool_input': {
                'cmd': 'python3 scripts/logic.py scope "reopen" --open app.php:1',
            },
        }
        buf = io.StringIO()
        with mock.patch('sys.stdout', buf):
            edit_hook.hook_before(payload)
        out = json.loads(buf.getvalue())
        self.assertEqual(out['hookSpecificOutput']['permissionDecision'], 'deny')
        self.assertIn('app.php:1', out['hookSpecificOutput']['permissionDecisionReason'])


class V017UnitTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = os.path.realpath(tempfile.mkdtemp())
        self.store_dir = os.path.join(self.root, '.code-logic')
        os.makedirs(os.path.join(self.store_dir, 'entries'))

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def test_corpus_driven_ranking_ignores_zero_df_and_uses_idf_and_bigram(self) -> None:
        with open(os.path.join(self.store_dir, 'entries', 'rules.md'), 'w', encoding='utf-8') as f:
            f.write(
                "### PAY-01 · Login limit\n"
                "- Blocks user after 5 failed login attempts.\n\n"
                "### PAY-02 · Coupon refund\n"
                "- Blocks user from refunding an expired coupon.\n\n"
                "### PAY-03 · Account blocks\n"
                "- Blocks user account for policy violation.\n"
            )
        st = store.Store(self.store_dir)
        active, full, rows = store.rank_entries(st, 'sửa lỗi login limit')
        self.assertEqual(len(full), 1)
        self.assertEqual(full[0][4]['id'], 'PAY-01')
        # Rare term 'coupon' must outrank common term 'blocks'
        _, _, rows_idf = store.rank_entries(st, 'blocks coupon')
        self.assertEqual(rows_idf[0][4]['id'], 'PAY-02')
        # Nonexistent terms return empty active_words and rows
        active_none, full_none, rows_none = store.rank_entries(st, 'nonexistentwordxyz')
        self.assertEqual((active_none, full_none, rows_none), ([], [], []))

    def test_secret_allowlist_inline_and_file(self) -> None:
        ignore_file = os.path.join(self.store_dir, 'secrets-ignore')
        with open(ignore_file, 'w', encoding='utf-8') as f:
            f.write("# comment\nALLOW_TOKEN_XYZ\nre:api_key\\s*=\\s*'safe_[a-z0-9]+'\n")
        ignores = secrets.load_secret_ignores(self.root)
        self.assertFalse(secrets.secret_match("api_key = 'z9X8c7V6b5N4m3K2'  # code-mate:ignore-secret"))
        self.assertFalse(secrets.secret_match("DB_PASSWORD=ALLOW_TOKEN_XYZ_999", extra_ignore=ignores))
        self.assertFalse(secrets.secret_match("api_key = 'safe_12345678'", extra_ignore=ignores))
        self.assertTrue(secrets.secret_match("DB_PASSWORD=ProdRealP4ss987!", extra_ignore=ignores))
        # review.leads honors extra_ignore & inline marker
        rows = review.leads(
            'app.py',
            'x = 1\n',
            "x = 1\nDB_PASSWORD=ALLOW_TOKEN_XYZ_999\napi_key = 'z9X8c7V6b5N4m3K2' # code-mate:ignore-secret\n",
            extra_ignore=ignores,
        )
        self.assertEqual([r for r in rows if 'possible secret' in r], [])

    def test_changed_names_modern_methods_and_arrows(self) -> None:
        before_ts = (
            "class Billing {\n"
            "  public async calculateTotal(items: number[]) {\n"
            "    if (items.length === 0) {\n"
            "      return 0;\n"
            "    }\n"
            "    return items.reduce((a, b) => a + b, 0);\n"
            "  }\n"
            "}\n"
            "export const applyDiscount = (x: number) => x * 0.9;\n"
        )
        after_ts = before_ts.replace('x * 0.9', 'x * 0.8').replace('return 0;', 'return -1;')
        names_ts = review.changed_names('billing.ts', before_ts, after_ts)
        self.assertIn('calculateTotal', names_ts)
        self.assertIn('applyDiscount', names_ts)
        self.assertNotIn('if', names_ts)

        before_go = "func (s *Service) HandleOrder(id int) error {\n\treturn nil\n}\n"
        after_go = "func (s *Service) HandleOrder(id int) error {\n\treturn errBad\n}\n"
        names_go = review.changed_names('service.go', before_go, after_go)
        self.assertIn('HandleOrder', names_go)

    def test_suggest_tests_and_style_cmd(self) -> None:
        os.makedirs(os.path.join(self.root, 'tests'))
        with open(os.path.join(self.root, 'tests', 'test_billing.py'), 'w', encoding='utf-8') as f:
            f.write('')
        with open(os.path.join(self.root, 'billing.py'), 'w', encoding='utf-8') as f:
            f.write('def total(): return 1\n')
        with open(os.path.join(self.store_dir, 'style.md'), 'w', encoding='utf-8') as f:
            f.write('test: python3 -m unittest\n')
        st = store.Store(self.store_dir)
        test_cmd, test_files = review.suggest_tests(st, ['billing.py'])
        self.assertEqual(test_cmd, 'python3 -m unittest')
        self.assertIn(os.path.normpath('tests/test_billing.py'), test_files)

    def test_context_and_doctor_commands(self) -> None:
        from codemate import context as ctx_mod
        from codemate import doctor as doc_mod

        with open(os.path.join(self.store_dir, 'entries', 'rules.md'), 'w', encoding='utf-8') as f:
            f.write("### R-01 · Coupon limit\n- Max 1 coupon.\n")
        with open(os.path.join(self.store_dir, 'terms.md'), 'w', encoding='utf-8') as f:
            f.write("- ma giam gia = coupon\n")
        with open(os.path.join(self.store_dir, 'closed.md'), 'w', encoding='utf-8') as f:
            f.write("- `COUPON_OFF` — disabled promo\n")
        with open(os.path.join(self.store_dir, 'style.md'), 'w', encoding='utf-8') as f:
            f.write("test: pytest -q\n")

        buf = io.StringIO()
        with mock.patch('sys.stdout', buf):
            code = ctx_mod.cmd_context(self.root, ['sua', 'coupon'])
        self.assertEqual(code, 0)
        out = buf.getvalue()
        self.assertIn('rule: R-01 · Coupon limit', out)
        self.assertIn('test_cmd: pytest -q', out)
        self.assertIn('closed warning:', out)

        # Zero-store mode
        empty = os.path.realpath(tempfile.mkdtemp())
        try:
            buf_empty = io.StringIO()
            with mock.patch('sys.stdout', buf_empty):
                code_e = ctx_mod.cmd_context(empty, ['checkout'])
            self.assertEqual(code_e, 0)
            self.assertIn('zero-store mode', buf_empty.getvalue())
        finally:
            shutil.rmtree(empty, ignore_errors=True)

        # Doctor detects legacy (non-zipapp) copy
        with open(os.path.join(self.store_dir, 'logic.py'), 'w', encoding='utf-8') as f:
            f.write('# old script\n')
        buf_doc = io.StringIO()
        with mock.patch('sys.stdout', buf_doc):
            code_d = doc_mod.cmd_doctor(self.root, [])
        self.assertEqual(code_d, 0)
        self.assertIn('legacy (<0.15.1)', buf_doc.getvalue())

    def test_hook_lazy_imports_stay_lightweight(self) -> None:
        import subprocess
        script_path = os.path.join(SCRIPTS_DIR, 'logic.py')
        check_code = (
            "import json, sys, io;"
            "sys.path.insert(0, %r);"
            "sys.stdin = io.StringIO(json.dumps({'tool_name': 'Read', 'tool_input': {'file_path': ''}}));"
            "from codemate.hooks import cmd_hook;"
            "cmd_hook(['read']);"
            "heavy = [m for m in ('codemate.store', 'codemate.review', 'codemate.commands', 'codemate.git_ops') if m in sys.modules];"
            "assert not heavy, f'heavy modules imported on hook read: {heavy}';"
            "sys.stdin = io.StringIO(json.dumps({'session_id': 's', 'tool_name': 'Grep', 'tool_input': {'pattern': 'foo', 'path': 'README.md'}}));"
            "cmd_hook(['search']);"
            "heavy = [m for m in ('codemate.store', 'codemate.review', 'codemate.commands', 'codemate.git_ops') if m in sys.modules];"
            "assert not heavy, f'heavy modules imported on hook search: {heavy}';"
        ) % SCRIPTS_DIR
        p = subprocess.run([sys.executable, '-B', '-c', check_code], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(p.returncode, 0, p.stdout.decode())
        self.assertTrue(os.path.isfile(script_path))


if __name__ == '__main__':
    unittest.main()
