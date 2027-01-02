"""PreToolUse read hook: guard sensitive env/key files and redact hardcoded secrets."""
from __future__ import annotations

import os
from typing import Any, Dict

from ..secrets import NOT_SECRET_FILE, SAFE_ENV, SENSITIVE_FILE, load_secret_ignores, redact_line, secret_match
from .adapter import ask, hook_path, hook_tool, is_agy, silent_response


def hook_read(data: Dict[str, Any]) -> None:
    """PreToolUse: ask permission before reading .env/key files or files with hardcoded secrets (values redacted)."""
    _, t = hook_tool(data)
    agy = is_agy(data)
    path = hook_path(t)
    if not path or not os.path.isfile(path) or os.path.getsize(path) > 512 * 1024:
        silent_response(agy)
        return
    if SENSITIVE_FILE.search(path) and not SAFE_ENV.search(path):
        ask(
            'code-mate: %s is a sensitive env/key file that may contain live secrets. Grant permission to let the agent read it?'
            % os.path.basename(path),
            agy=agy,
        )
        return
    if NOT_SECRET_FILE.search(path):
        silent_response(agy)
        return
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            lines = f.read().splitlines()
    except OSError:
        silent_response(agy)
        return
    start = int(t.get('StartLine') or t.get('offset') or 1)
    end = int(t.get('EndLine') or (start + int(t['limit']) - 1 if t.get('limit') else len(lines)))
    ignores = load_secret_ignores(path)
    hits = [
        (i, redact_line(lines[i - 1]).strip()[:120])
        for i in range(max(1, start), min(len(lines), end) + 1)
        if secret_match(lines[i - 1], extra_ignore=ignores)
    ]
    if hits:
        ask(
            'code-mate: possible hardcoded secret in %s (values redacted before reaching the agent — inspect and move to env/secret manager):\n%s'
            % (os.path.basename(path), '\n'.join('- line %d: %s' % h for h in hits[:5])),
            agy=agy,
        )
    else:
        silent_response(agy)
