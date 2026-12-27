# Continuous mode

Work on real events: worker completions, recorded answers and incoming requests. When nothing is runnable, end the turn without scheduling a timer.

## Never end a turn idle

Before ending a turn, one of these holds:

- A worker is running. Its completion wakes this thread.
- The board has nothing left that can go without the user (no unblocked `queued` P1/P2 items in scope), or the scope is explicitly held/paused. Note that in the ledger in one line.

Otherwise immediately self-pull and start the next eligible unblocked `queued` P1/P2 item ([loop](reference/loop.md), "New work"), then end the turn. When a standing Lead finishes or lands a ticket, it never stops idle while unblocked `queued` P1/P2 items remain in its scope unless explicitly held or paused; the `lead_reply` Stop hook enforces this.

- An item that needs the user is parked: `ask` with a) b) c) options and its capture path ([asks](reference/asks.md)). The Orchestrator relays it. Then move on to the next item.
- Never end a turn on a menu, "reply 1/2/3" or "reply X". Under "go with your recommendation", start the work. "Next: #N, unless something else ranks first" is a menu too: start #N (2026-11-25: a Lead named #726 and stopped overnight).
- When every queued item waits on the user's looks, take filler work: refactor files over the size budget, or run a UI audit at both viewports. Audit findings become ledger items for the owning scope. A Lead blocked on one item is not idle-legit.
- A gap between a build and the repo's UI standards is the Lead's call: follow the standards and keep building. Park only what the standards do not settle.
- A feature the user requested ships on for every visitor. If it sits behind a default-off flag, say so and ask, or ship it on.
- A Lead registered with `--rotate` opts into rotation checkpoints. A Lead registered before 2026-11-21 keeps the clear note until it re-runs `hello --david --rotate` as described in its host adapter.

## Self-rotation

At the clear threshold, save a rotation checkpoint. A Lead in the compact-once trial compacts the first time. [Context rotation](reference/adapters/context-rotation.md)

On T3, follow the adapter for launch authorization, transfer and startup. Its steps replace the generic handoff below. [T3 rotation](../flowstate/adapters/t3-rotation.md) · [T3 successor](../flowstate/adapters/t3-successor.md)

Complete the rotation in the same turn when the host permits the launch. The predecessor moves the key in the generic handoff.

**Old thread:**

1. **Handoff.** Use at most 15 ledger lines for running items, parked items, the next 3 items and open decisions. Make every ledger note current first.
2. **Successor.** Launch a thread in the same project: title "Lead · <scope> #<n+1>", where n is this thread's `lead` in `who --json --all`, this thread’s runtime mode and the model selected by the host’s Lead launch route. Never title it "Conductor". A Lead started by hand registers with a fresh `hello`, which restarts the scope at #1. Message: `/lead <scope>`, then "successor of <old session id>; read handoff <ref>". The result gives its thread id.
3. **Move the key.** `flowstate.py handoff --from <old> --to <new> --note <ref>`, where `<old>` and `<new>` are each exactly one session token in the host adapter's form (T3: `t3:<thread id>`; the CLI rejects anything else). This is the old thread's consent; it refuses a `--to` that is already registered. It prints `lead <m>`, the successor's number; if m differs from the title's, rename the successor. A thread holding several keys rotates every one: steps 1 to 3 once per key, each to its own successor, with `--scope <key>` (2026-11-21: one scope was left on a settled thread).
4. Retire legacy timers for this scope (adapter, Start). Leave this thread open and link the successor. After takeover the successor follows the [owner settlement check](../flowstate/adapters/t3-settlement.md).
5. **After that,** if a worker finishes in the old thread, resolve its scope from its task ID and read the current owner with `who --json --all`. Forward the completion (scope, task ID, result reference) to that owner before reporting success. Do not start work here. If routing or delivery fails, record the undelivered event in the ledger rather than settling silently. The owner checks its ledger for that task ID before acting; an already processed completion is a no-op. Forward late briefs and questions to that owner with a pointer back. Ignore empty wakes; do no other work. Leave late settlement to the successor because a message can reopen a settled thread (2026-11-25: a brief sent to agent-config #8 after its handoff left it open).

**Successor, first turn:** run `digest --repo K --session <its token>` first (the token in the adapter's form, as above). It proceeds only if `digest` exits 0 and shows its own session as K's live registration with `predecessor` set. Otherwise, a non-zero exit included, it stops, tells the Orchestrator and notes the failed chain in the ledger for them. Then it follows the host adapter's startup steps (refresh the registration, re-bind any answer wake trigger) and the [ledger startup reads](../flowstate/reference/startup-reads.md). Follow the host adapter for reports and asks: they go to the live Orchestrator, never to the authority root; with none registered, park them in the ledger.

A Lead on a host with no thread launch (a plain CLI session) keeps the old rule: at the guard's threshold it records "clear needed" in the ledger, and the Orchestrator asks the user to clear.

## One yes for a redesign and its tests

A look or redesign the user approves changes copy or layout, and a landed test pinned the old value. The user approves the tests with the look, once.

- **The item lists the rewrites.** When the Lead parks a look or redesign (`ask`), the question carries one line per landed test the change will rewrite: `<test id> -> <new expected value>`. A test that reads the copy or token key (testing skill, `design.md` "Coupling") needs no line, because the change does not touch it.
- **The yes covers that list.** The commit carries one trailer per listed test: `Test-Reapproved: <test id> per look #<id> (<approver>, <date>)`. In a repo with `freeze.approvals: false`, freeze.py accepts that shape: the entry is the test id, the rest is the reason. In a repo with `freeze.approvals: true` the trailer is not enough: the user's typed `reapprove <token>` in the Orchestrator thread is still required, and the item asks for it.
- **Routine `Test-Reapproved` housekeeping (2026-12-05).** When landed tests are updated or removed strictly to match an already-approved UI or behavior change, every change is accounted for with no silent coverage drop, and independent review passes, the Orchestrator audits and approves the `Test-Reapproved` update directly instead of escalating to the Owner. Escalation to the Owner is still required if a test is weakened to mask a bug, coverage is silently dropped without replacement/justification, agent-governing or security rules are loosened, or a repo with `freeze.approvals: true` requires the Owner's typed `reapprove <token>`.
- **Before landing**, compare every landed test the diff rewrites (`freeze.py` lists them) with the item's list or Orchestrator-approved `Test-Reapproved` housekeeping. Follow the [freeze rule](../testing/SKILL.md) for disclosure and approval. The independent landing reviewer checks unlisted rewrites against the disclosures and flags any lost coverage.
