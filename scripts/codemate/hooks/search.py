"""PreToolUse search hook: nudge first broad code search toward the code index."""
from __future__ import annotations

import json
import os
import re
import shlex
from typing import Any, Dict, Iterator, List, Optional

from ..constants import INDEX_TOOLS, NEXT
from .adapter import hook_cmd, hook_tool, is_agy, is_codex, session_file, silent_response

INDEX_QUERY_TOOLS = (
    'search_graph',
    'search_code',
    'query_graph',
    'trace_path',
    'get_code_snippet',
    'get_architecture',
    'detect_changes',
)
QUERIES = re.compile(r'codebase-memory-mcp_+(' + '|'.join(INDEX_QUERY_TOOLS) + r')$')
NOT_INDEXED = re.compile(
    r'(^|/)(\.code-logic|\.claude|\.agents?|\.gemini|node_modules|vendor|logs?|tmp)(/|$)'
    r'|\.(log|txt|md|json|ya?ml|xml|csv|env|ini|conf|html?|tpl|twig|ejs|hbs|lock)\b',
    re.I,
)
TAKES_VALUE = re.compile(r'^(-[ABCmgtTf]|--(include|exclude|exclude-dir|glob|type|max-count|context))$')


def commands(line: str) -> Iterator[List[str]]:
    """The words of each simple command in a shell line."""
    lex = shlex.shlex(line.replace('\\\n', ' ').replace('\n', ' ; '), posix=True, punctuation_chars=';&|()<>')
    lex.whitespace_split = True
    words: List[str] = []
    try:
        for w in lex:
            if w and not w.strip(';&|()'):
                yield words
                words = []
            else:
                words.append(w)
    except ValueError:
        return  # quoting that cannot be followed: let it run
    yield words


def searched(words: List[str]) -> Optional[str]:
    """The pattern, if these words search many files the index may know. Reading a pipe or one named file is not that."""
    while words and (words[0] in ('xargs', 'time', 'sudo') or words[0].startswith('-') or re.match(r'\w+=', words[0])):
        words = words[1:]
    if words[:1] == ['git']:
        rest = words[1:]
        while rest[:1] in (['-C'], ['-c']):
            rest = rest[2:]
        if rest[:1] != ['grep']:
            return None
        args = rest[1:]
    elif words and words[0] in ('rg', 'ag', 'ack'):
        args = words[1:]
    elif words and words[0] in ('grep', 'egrep', 'fgrep') and any(
        re.match(r'-[A-Za-z]*[rR]|--(dereference-)?recursive$', w) for w in words
    ):
        args = words[1:]
    else:
        return None
    found: Optional[str] = None
    where: List[str] = []
    i = 0
    while i < len(args):
        w = args[i]
        if w in ('<', '>', '>>', '>&'):
            break
        if w in ('-e', '--regexp'):
            found, i = found or ''.join(args[i + 1:i + 2]), i + 2
            continue
        if TAKES_VALUE.match(w):
            where += [] if w.startswith('--exclude') else args[i + 1:i + 2]
            i += 2
            continue
        if w.startswith(('--include=', '--glob=')):
            where.append(w.split('=', 1)[1])
        elif not w.startswith('-') and not (w.isdigit() and args[i + 1:i + 2] and args[i + 1][:1] == '>'):
            if found is None:
                found = w
            else:
                where.append(w)
        i += 1
    if any(NOT_INDEXED.search(w) for w in where if not w.startswith('!')):
        return None
    return found


def broad_search(tool: str, t: Dict[str, Any]) -> Optional[str]:
    """The pattern of a code search the index could answer, or None."""
    if tool == 'Grep':
        where = '%s %s' % (t.get('path', ''), t.get('glob', ''))
        if NOT_INDEXED.search(where) or os.path.isfile(t.get('path') or ''):
            return None
        return t.get('pattern')
    if tool == 'grep_search':
        where = '%s %s' % (t.get('SearchPath', ''), ' '.join(t.get('Includes') or []))
        if NOT_INDEXED.search(where) or os.path.isfile(t.get('SearchPath') or ''):
            return None
        return t.get('Query')
    return next((p for p in map(searched, commands(hook_cmd(t) or '')) if p), None)


def hook_search(data: Dict[str, Any]) -> None:
    """PreToolUse: stop the first code search made before the index was asked anything. Once per agent, then silent."""
    tool, t = hook_tool(data)
    agy = is_agy(data)
    cmd = hook_cmd(t) or ''
    flag = session_file(data, re.sub(r'\W', '', str(data.get('agent_id', '')))[:64] + 'index')
    if os.path.exists(flag):
        silent_response(agy)
        return
    mcp_server = str(t.get('ServerName') or t.get('serverName') or t.get('server_name') or '')
    mcp_tool = str(t.get('ToolName') or t.get('toolName') or t.get('tool_name') or '')
    used_mcp = tool == 'call_mcp_tool' and 'codebase-memory-mcp' in mcp_server and mcp_tool in INDEX_QUERY_TOOLS
    used = bool(QUERIES.search(tool) or used_mcp or re.search(r'codebase-memory-mcp\s+cli\s', cmd))
    pattern = None if used else broad_search(tool, t)
    if not used and pattern is None:
        silent_response(agy)
        return
    with open(flag, 'w') as f:
        f.write('used' if used else 'told')
    if used:
        silent_response(agy)
        return
    hint = NEXT.split('\n')[0].replace('<word>', '%s') % ('words for what you look for', pattern[:80].replace('"', "'"))
    if agy:
        print(
            json.dumps(
                {
                    'decision': 'deny',
                    'reason': (
                        'code-mate: ask the code index before searching (mcp_codebase-memory-mcp_*). %s\n'
                        'No index on this machine, or it cannot see this (template text, a file it does not parse): run the same search again, it will pass.'
                        % hint
                    ),
                },
                ensure_ascii=False,
            )
        )
    elif is_codex(data):
        print(
            json.dumps(
                {
                    'hookSpecificOutput': {
                        'hookEventName': 'PreToolUse',
                        'permissionDecision': 'deny',
                        'permissionDecisionReason': (
                            'code-mate: ask the code index before searching (codebase-memory-mcp MCP tools). %s\n'
                            'No index on this machine, or it cannot see this (template text, a file it does not parse): run the same search again, it will pass.'
                            % hint
                        ),
                    }
                },
                ensure_ascii=False,
            )
        )
    else:
        prefix = tool[:-len('device_bash')] if tool.endswith('__device_bash') else 'mcp__'
        load = ','.join(prefix + INDEX_TOOLS + x for x in ('list_projects', 'search_graph', 'search_code', 'index_repository'))
        print(
            json.dumps(
                {
                    'hookSpecificOutput': {
                        'hookEventName': 'PreToolUse',
                        'permissionDecision': 'deny',
                        'permissionDecisionReason': (
                            'code-mate: ask the code index before searching. Tools not loaded: ToolSearch "select:%s". %s\n'
                            'No index on this machine, or it cannot see this (template text, a file it does not parse): run the same search again, it will pass.'
                            % (load, hint)
                        ),
                    }
                },
                ensure_ascii=False,
            )
        )
