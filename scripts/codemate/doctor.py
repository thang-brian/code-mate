"""Environment and store health diagnostics (`logic.py doctor`)."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import zipfile
from typing import Sequence

from .constants import STORE, VERSION
from .store import child_stores, find_store, script_dir


def _inspect_copied_version(copy_path: str) -> str:
    if not os.path.isfile(copy_path):
        return ''
    if not zipfile.is_zipfile(copy_path):
        return 'legacy (<0.15.1)'
    try:
        with zipfile.ZipFile(copy_path, 'r') as zf:
            data = zf.read('codemate/constants.py').decode('utf-8', 'replace')
        m = re.search(r"""^VERSION\s*=\s*['"]([^'"]+)['"]""", data, re.M)
        return m.group(1) if m else 'unknown (pre-0.17.0)'
    except Exception:
        return 'unreadable'


def cmd_doctor(root: str, args: Sequence[str]) -> int:
    ok = warn = fail = 0

    def report(level: str, msg: str) -> None:
        nonlocal ok, warn, fail
        print('[%s] %s' % (level, msg))
        if level == 'OK':
            ok += 1
        elif level == 'WARN':
            warn += 1
        elif level == 'FAIL':
            fail += 1

    # 1. Python version
    py_ver = '%d.%d.%d' % sys.version_info[:3]
    if sys.version_info >= (3, 8):
        report('OK', 'python: %s (>= 3.8)' % py_ver)
    else:
        report('FAIL', 'python: %s (requires >= 3.8)' % py_ver)

    # 2. Git availability
    try:
        p = subprocess.run(['git', '--version'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5)
        if p.returncode == 0:
            report('OK', 'git: %s' % p.stdout.decode('utf-8', 'replace').strip())
        else:
            report('FAIL', 'git: command failed')
    except (OSError, subprocess.TimeoutExpired):
        report('FAIL', 'git: not found on PATH')

    # 3. Entrypoint executable bit
    entry = os.path.join(script_dir(), 'logic.py')
    if os.path.isfile(entry):
        if os.stat(entry).st_mode & 0o111:
            report('OK', 'entrypoint: %s (executable)' % entry)
        else:
            report('WARN', 'entrypoint: %s is not executable (run chmod +x)' % entry)

    # 4. Optional codebase-memory-mcp binary
    cbm = shutil.which('codebase-memory-mcp')
    if cbm:
        report('OK', 'codebase-memory-mcp: %s' % cbm)
    else:
        report('INFO', 'codebase-memory-mcp: not on PATH (optional, recommended for index-first search)')

    # 5. Plugin version & store status
    report('OK', 'plugin version: %s' % VERSION)
    d = find_store(root)
    kids = child_stores(root)
    if kids:
        report('WARN', 'nested stores found in subfolders: %s' % ', '.join(kids))
    if not d or not os.path.isdir(os.path.join(d, 'entries')):
        report('INFO', 'store: none here or above (run `logic.py init` or `/code-mate:learn`)')
    else:
        report('OK', 'store: %s' % d)
        copy_path = os.path.join(d, 'logic.py')
        if os.path.isfile(copy_path):
            copied_ver = _inspect_copied_version(copy_path)
            if copied_ver == VERSION:
                report('OK', '%s/logic.py: up to date (%s)' % (STORE, copied_ver))
            else:
                report(
                    'WARN',
                    '%s/logic.py is %s (plugin is %s) — run `logic.py init` to refresh'
                    % (STORE, copied_ver, VERSION),
                )
        else:
            report('INFO', '%s/logic.py: not present (run `logic.py init` to add standalone copy)' % STORE)

    print('doctor: %d ok, %d warnings, %d failed' % (ok, warn, fail))
    return 1 if fail else 0
