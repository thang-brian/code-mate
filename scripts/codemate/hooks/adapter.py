"""Payload/response adapter normalizing Claude Code, Antigravity, and Codex hook protocols."""
from __future__ import annotations

import json
import os
import re
import tempfile
from typing import Any, Dict, Optional, Tuple


def is_agy(data: Dict[str, Any]) -> bool:
    return any(k in data for k in ('conversationId', 'toolCall', 'hookEventName', 'continuationActive'))


def is_codex(data: Dict[str, Any]) -> bool:
    if is_agy(data):
        return False
    return (
        'turn_id' in data
        or 'last_assistant_message' in data
        or str(data.get('tool_name', '')) in ('apply_patch', 'exec_command', 'shell')
        or data.get('client') == 'codex'
    )


def hook_tool(data: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    if 'tool_name' in data or 'tool_input' in data:
        return str(data.get('tool_name', '')), data.get('tool_input') or {}
    call = data.get('toolCall') or {}
    return str(call.get('name', '')), call.get('args') or {}


def hook_path(t: Dict[str, Any]) -> Optional[str]:
    return t.get('file_path') or t.get('Path') or t.get('TargetFile') or t.get('AbsolutePath')


def hook_cmd(t: Dict[str, Any]) -> Optional[str]:
    val = t.get('command')
    if val is None:
        val = t.get('CommandLine')
    if val is None:
        val = t.get('cmd')
    if isinstance(val, list):
        return ' '.join(str(x) for x in val)
    return val


def hook_session(data: Dict[str, Any]) -> str:
    return str(data.get('session_id') or data.get('conversationId') or '')


def session_file(data: Dict[str, Any], ext: str) -> str:
    return os.path.join(tempfile.gettempdir(), 'code-mate-%s.%s' % (re.sub(r'\W', '', hook_session(data))[:64], ext))


def silent_response(agy: bool) -> None:
    if agy:
        print('{}')


def ask(reason: str, agy: bool = False, codex: bool = False) -> None:
    if agy:
        print(json.dumps({'decision': 'force_ask', 'reason': reason}, ensure_ascii=False))
    elif codex:
        print(
            json.dumps(
                {
                    'hookSpecificOutput': {
                        'hookEventName': 'PreToolUse',
                        'permissionDecision': 'deny',
                        'permissionDecisionReason': reason + '\n(Ask the user to confirm before proceeding.)',
                    }
                },
                ensure_ascii=False,
            )
        )
    else:
        print(
            json.dumps(
                {
                    'hookSpecificOutput': {
                        'hookEventName': 'PreToolUse',
                        'permissionDecision': 'ask',
                        'permissionDecisionReason': reason,
                    }
                },
                ensure_ascii=False,
            )
        )
