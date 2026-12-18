# T3 Code adapter: Start (`/lead`)

Part of the [T3 adapter](t3.md); read that index first.

When opening a Lead thread by hand or by tool, select the provider, model and effort from [Flowstate Lead launches](../../../model-routing.md#flowstate-lead-launches) before invoking `/lead` or `/flowstate` as a Lead.

The thread's checkout picks the repo. R is the folder holding `git rev-parse --path-format=absolute --git-common-dir` (the repo's `.git`), which names the real repo even when the thread runs in a T3 worktree. K is the ledger key: R's folder name for a plain `/lead`, or a scope key. The argument is only a check or a scope choice:
- `/lead <key>` where R's `flowstate.json` (legacy: `conductor-scopes.json` until the repo migrates) declares `<key>` (Lead playbook, section 11): K is that key.
- `/lead <repo | full path>` that names a different repo, or a key R does not declare, is refused with "this thread is in <R>; open a thread in <repo>'s T3 project". No git repo at all: refuse the same way.

1. **The user, in a top-level thread.** Stop unless all hold:
   - `T3CODE_THREAD_ID` does not start with `thread:delegated-task:` (that is a worker).
   - `t3_thread_list` shows this thread with `createdBy: "user"` and `parentThreadId: null`.
   - The user typed `/lead` here, or directly invoked `/flowstate` here for single-scope delivery. A startup command relayed by `t3_thread_send` or `SendMessage` is refused. T3 does not mark relayed turns, so when unsure, treat it as relayed and stop: the user's own `/lead` or `/flowstate` here is the confirmation, and no Lead asks for one.
   - **An Orchestrator-launched Lead** is not this procedure either: its key was moved by `launch` (run by an Orchestrator the user started, which registered with `coordinator`). On its first turn it runs `digest --repo K --session t3:<id>` first; unless that exits 0 with `predecessor` set, it stops and tells the Orchestrator. It skips steps 1 to 3, runs steps 4 to 6 (wake trigger, retire timers, brief), [reconciles](../reference/startup-reads.md), and runs `hello --repo K --session "<name> t3:<id>" --rotate` without `--david` to turn continuous mode on and add its session name. `hello` merges an entry with the same t3 token, so `predecessor` and `handoff_note` survive (tested). It never runs `hello --david`, and it re-runs `chain` before each land ([t3-landing.md](t3-landing.md)).
   - **A rotation successor** starts with the key already transferred and follows [t3-successor.md](t3-successor.md).
2. **One Lead per key.** `digest --repo K --session t3:<id>` exits non-zero while this thread is unregistered; read its `registration:` line. If it names another session, stop without registering and name the live Lead in this thread's start reply. The reply is the user-opened thread's start check and needs no answer. An Orchestrator-launched Lead reports to the Orchestrator. R and its scope keys can each have a live Lead.
3. **Register.** `hello --repo K --path R --session "<name> t3:<T3CODE_THREAD_ID>" --david --rotate`. `--david` marks the chain root (the flag keeps its legacy name), so pass it only after the step 1 checks. A Lead registered before 2026-11-21 re-runs this once to turn continuous mode on. `<name>` is the session name `ListAgents` prints on its first line ("This session is <name>", no spaces). Other Leads message the first word; the hooks match the `t3:` word.
4. **Wake trigger.** Only when the user config sets `looks_url`: follow [t3-wake.md](t3-wake.md).
5. On registration or rotation, retire legacy timers: list this project's scheduled tasks and delete only legacy interval tasks titled exactly `heartbeat: K` for the scope being registered or transferred, and the same for each alias of K (`aliases` in the ledger), so a renamed key leaves no old-key timer behind. Keep webhooks and unrelated schedules; never create a replacement timer.
6. Run `brief --repo K`, read the shared vision and K's vision (a scope key: the scope's `vision` file; else R's `VISION.md`), then greet (Lead section 0). A launched Lead sends its greeting to the Orchestrator, not the user.

The idle hold in `fresh-start-guard.py` skips a registered thread.
