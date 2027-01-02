#!/usr/bin/env python3
"""code-mate: keep what was learned about a codebase tied to exact source lines.

Thin CLI entrypoint dispatching into the stdlib-only `codemate` package with lazy imports.
Run `python3 scripts/logic.py` (with no arguments) for full command usage.
Python 3.8+, standard library only.
"""
from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from codemate.cli import USAGE as __doc__, main  # noqa: E402,F401


if __name__ == '__main__':
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, 'reconfigure'):
            _stream.reconfigure(encoding='utf-8', errors='replace')
    sys.exit(main())
