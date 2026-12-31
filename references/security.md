# Security check of a change

Look at what the change adds, what it removes, and what it now makes reachable. `logic review` prints `look:` lines for code that
often carries a hole. They are leads: many are harmless, and holes without a lead exist. So read every changed entry point too.

Ask of each place:

1. **Does it trust the browser?** Prices, discounts, amounts, roles, plan or membership, user IDs and usage limits must come from the
   server: database, signed session, payment provider. A cookie, hidden field, query value or header can be edited by the user.
2. **Is this user allowed to do this to this record?** Being signed in is not enough. An ID from the request needs an owner or role
   check on the server. Hiding a button is not a check. Compare with neighbouring actions in the same controller.
3. **Where does the value end up?** Follow it from the request to its use:
   - file path: read, write, delete, include or download needs a fixed folder and a resolved path inside it, or a lookup by ID
   - query: bound parameters, also for sort columns and `IN` lists
   - shell command, `eval`, template source, deserializing: no user value
   - HTML, JavaScript, attribute or URL: escaped for that place
   - redirect or server-side request: only allowed hosts
   - upload: type, size, name, and a folder where nothing is executed
4. **Was a check removed or passed by?** Deleted sign-in, permission, CSRF, validation or escaping; a new route outside the group that
   carries the check; an early `return` before it; a flag that turns it off.
5. **Money and state.** Can the request be repeated, sent twice at once, or sent out of order? Is a webhook's signature checked?
   Is the amount compared with the order?
6. **Secrets and personal data.** No key, password or token in code, comments, logs, error pages or browser code. A secret that was
   ever committed must be replaced, not only deleted.
7. **What was closed is now open?** Reopening a page also reopens its form, API and mails. Check that these still have limits and checks.
8. **Deploy and stored state compatibility?** Only when the change touches a DB migration, Redis/cache key or value format,
   queue job payload, stale queue/lock files or serialized runtime state, session/cookie, or external API contract: could old
   running code, old cached values (still within TTL), queued jobs, persisted state files, or open clients break when deployed
   alongside the new code? Report the risk in one line for the developer or leader to decide the rollout plan — never rename
   keys, split migrations, or change schemas beyond the request on your own.

**Before calling it a finding**, try to disprove it: read the caller, the base controller, the middleware and the escaping default of
the template engine. Then describe the attack in one sentence: who sends what, and what they get. If that sentence cannot be
written, list it as "not confirmed" or leave it out. Do not try an attack on a running system.

Severity: **high** if someone outside can take money, data, files or an account; **medium** if it needs a special condition or
an account with rights; **low** for hardening. A hole that was there before the change is reported as such.

A rule that this codebase relies on, such as "the price always comes from table X", is worth an entry in the store.
