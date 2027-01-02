"""Lightweight constants and regexes shared across codemate modules."""
from __future__ import annotations

import re

STORE = '.code-logic'
VERSION = '0.17.0'
SRC = re.compile(r'^\s*[-*] `([^`]+):(\d+)-(\d+)`(.*)$')
VERIFY = re.compile(r'^\s*verify:\s*(.+)$', re.I)
KEEP = re.compile(r'^\s*keep:\s*(.+)$', re.I)
PARTIAL = re.compile(r'^\s*confidence:\s*partial\b', re.I)
CODE = re.compile(
    r'\.(php|phtml|py|rb|js|jsx|ts|tsx|mjs|cjs|vue|svelte|go|rs|java|kt|kts|scala|cs|c|cc|cpp|h|hpp|m|swift|dart|ex|exs|pl|lua|sql|sh)$',
    re.I,
)
NOT_LOGIC = re.compile(
    r'(^|/)(tests?|specs?|__tests__|vendor|node_modules|dist|build)/|\.min\.js$|[._-](test|spec)\.\w+$|(^|/)test_[^/]*$',
    re.I,
)
HEAD = re.compile(r'^### ([A-Z][A-Z0-9]*-\d+) · (.+)$')
BAD = ('MISSING', 'CHANGED', 'NEW')

NO_DEFAULT = (
    'git does not say which branch of %s is the default one. '
    'Tell it once: `git remote set-head origin <branch>`, or without a remote `git config init.defaultBranch <branch>`.'
)

INDEX_TOOLS = 'codebase-memory-mcp__'
NEXT = (
    'Next, the code index, not grep: list_projects; this repository not listed -> index_repository(repo_path=<its path on the computer>); '
    'then search_graph(project, query="%s") or search_code(project, pattern="<word>").\n'
    'Tools end in ' + INDEX_TOOLS + '<name> (Claude Code / Codex, or ToolSearch "+codebase-memory") or mcp_codebase-memory-mcp_<name> (Antigravity).'
)
RECORD = (
    'If this finds a cause or a rule, record it before answering: on the default branch a short entry with `confidence: partial (ask)`, '
    'then accept ID and add these words to terms.md; on another branch `wait`.'
)

CJK = r'\u3005-\u30ff\u3400-\u9fff\uf900-\ufaff\uac00-\ud7af'
