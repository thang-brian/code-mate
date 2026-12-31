# Debugging before changing code

Only when fixing a bug. Never patch a symptom without finding its cause.

1. **Pin down the symptom:** exact input, user or role, expected vs actual result, and error or stack trace.
2. **Find the root cause:** trace from the entry point to the exact line that produces the wrong result, and confirm it explains
   *every* symptom. For workers, queues, caches, or uploads, also inspect persisted runtime state (stale queue/lock/cache files,
   directory permissions, or previously serialized data), not just the source code. Keep observed facts (`file:line`) separate from hypotheses.
3. **Fix the cause, not the symptom:** make the narrowest fix at the owning place. If a trial fix does not resolve the symptom,
   revert it — never stack workarounds on top of a failed fix.
4. **Check for siblings:** search whether the same buggy pattern is copied elsewhere. For systematic runtime or upgrade errors
   (strict types, `null`/array inputs, arity, division by zero), scan the whole repository for the same pattern so nothing is
   missed, and record the agreed fix pattern in `.code-logic/style.md`. If sibling places are outside the request's scope,
   report their locations at the end instead of editing them.
5. **Verify:** syntax or compile checks alone do not catch runtime type or behaviour errors — reproduce and confirm the actual
   execution path with a targeted test (using `test:` from `.code-logic/style.md` when recorded) or concrete manual steps.
