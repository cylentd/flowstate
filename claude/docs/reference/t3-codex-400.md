# T3 Codex HTTP 400: stale managed token

A bare `{"status": 400, "message": "Bad Request"}` on every Codex turn in T3 is a T3 bug, not a bad brief or a model limit. Verified 2026-12-03.

**Cause.** In `setupMode: "managed"`, T3 shares one ChatGPT token across its Codex app-server. The token goes stale about every 50-60 minutes, and every Codex turn then fails with HTTP 400 until the app-server restarts. Upstream issue: https://github.com/pingdotgg/t3code/issues/45656

| Setup mode | Auth | 400s |
|---|---|---|
| `managed` | T3's shared token | Recur about every 50 min |
| `existing` | Your own `~/.codex` login; `binaryPath` set to T3's `codex.exe` | None seen so far; watch for login clashes with the Codex desktop app, which shares `auth.json` |

**Workaround until T3 runs in `existing` mode:** restart T3's Codex process. The next Codex turn succeeds.

**What a Lead does on a bare 400** (Orchestrator rule, 2026-12-03):

1. Report it to the Orchestrator (`orchestrator-for --repo K`). Do not fall back wholesale to Claude.
2. After the Orchestrator restarts the Codex process, re-dispatch the same stage on Codex with a new attempt ID.
3. A 400 that carries a real error message (schema, size, content) is not this bug: follow the normal `attempt-fallback` rule in `shared/skills/flowstate/adapters/t3-workers.md`.

**Status, 2026-12-03:** Owner set `existing` mode about 20:00Z, but it takes effect only when T3 restarts; until then the 400 recurs (one hit at 20:52Z).
