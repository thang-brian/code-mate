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
from codemate.hooks import edit as edit_hook  # noqa: E402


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


if __name__ == '__main__':
    unittest.main()
