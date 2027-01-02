"""Hook dispatcher with lazy handler imports and optional CODE_MATE_DEBUG logging."""
from __future__ import annotations

import json
import os
import sys
import traceback
from typing import Any, Optional, Sequence

from .adapter import is_agy


def cmd_hook(args: Sequence[str]) -> int:
    """Called by hooks.json. Never fails; the only thing it refuses is the first search made without the index."""
    data: Optional[Any] = None
    try:
        data = json.load(sys.stdin)
        kind = args[0] if args else ''
        if kind == 'stop':
            from .stop import hook_stop
            hook_stop(data)
        elif kind == 'before':
            from .edit import hook_before
            hook_before(data)
        elif kind == 'search':
            from .search import hook_search
            hook_search(data)
        elif kind == 'read':
            from .read import hook_read
            hook_read(data)
        else:
            from .edit import hook_touch
            hook_touch(data)
    except Exception:
        if os.environ.get('CODE_MATE_DEBUG'):
            traceback.print_exc(file=sys.stderr)
        if isinstance(data, dict) and is_agy(data):
            print('{}')
    return 0
