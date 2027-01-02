"""Payload/response adapter normalizing Claude Code and Antigravity hook protocols."""
from __future__ import annotations

import json
import os
import re
import tempfile
from typing import Any, Dict, Optional, Tuple


def is_agy(data: Dict[str, Any]) -> bool:
    return any(k in data for k in ('conversationId', 'toolCall', 'hookEventName', 'continuationActive'))


def hook_tool(data: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    if 'tool_name' in data or 'tool_input' in data:
        return str(data.get('tool_name', '')), data.get('tool_input') or {}
    call = data.get('toolCall') or {}
    return str(call.get('name', '')), call.get('args') or {}


def hook_path(t: Dict[str, Any]) -> Optional[str]:
    return t.get('file_path') or t.get('Path') or t.get('TargetFile') or t.get('AbsolutePath')


def hook_cmd(t: Dict[str, Any]) -> Optional[str]:
    return t.get('command') if t.get('command') is not None else t.get('CommandLine')


def hook_session(data: Dict[str, Any]) -> str:
    return str(data.get('session_id') or data.get('conversationId') or '')


def session_file(data: Dict[str, Any], ext: str) -> str:
    return os.path.join(tempfile.gettempdir(), 'code-mate-%s.%s' % (re.sub(r'\W', '', hook_session(data))[:64], ext))


def silent_response(agy: bool) -> None:
    if agy:
        print('{}')


def ask(reason: str, agy: bool = False) -> None:
    if agy:
        print(json.dumps({'decision': 'force_ask', 'reason': reason}, ensure_ascii=False))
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
