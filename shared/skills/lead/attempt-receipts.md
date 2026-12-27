# Verify a worker's starting checkout and count the whole job

For routine dispatch and close, add `--compact` to `attempt-start` and `attempt-close`. Use the full receipt for checkout comparisons. Keep the existing evidence and review checks.

- When you verify a delivered report and a decision is still pending, run `attempt-reviewed ID` in the same batch as your status update. It records the first review time without accepting the work.
- Give cancellations a short cause with `--reason "superseded"` or another accurate reason. Omit sensitive details.
- After a day without closure, a delivered report stops reserving the stage. The next expiring write marks it expired. Check the retained report and any replacement before closing it or retrying. The report preview distinguishes `delivery-unclosed` from `no-delivery`.
- If final usage arrived after close, run `attempt-usage ID` to retry Codex attribution. For other providers supply verified `--tokens N` or a supported `--usage-file`. Recovery fills missing counts only.

For a Claude Opus build, put the [hard-slice rationale and independent review plan](../../model-routing.md#opus-hard-slices) in the saved brief. `attempt-start` stores the two lines in the attempt for routing monitoring.

Use the installed Flowstate ledger CLI (`flowstate.py` or `conductor-ledger.py`). Parent and worker use the same store. Combine consecutive writes in one call, for example `flowstate.py batch "set 12 --branch feature" "attempt-close a1 accepted"`. The batch stops at the first failure. `set` takes `--state --note --owner --branch` together. Keep one task ID for the job and give every dispatch a new attempt ID.

1. Write the brief and run `attempt-start ID --task JOB --stage STAGE --kind KIND --provider PROVIDER --model MODEL --checkout BASE --scope KEY --brief FILE`. Use `build|qa|lookup|summary|design|review|validate|other`. Do both in one turn. `--brief` names the brief file. Exit 2 writes no receipt when the brief has an angle-bracket placeholder (HTML tags in code are fine, as is an email address or web URL in angle brackets), a one-letter path (drive letters are fine), `FLOWSTATE_DIR` (a `qa` brief may name it, away from the line with its attempt ID), another attempt's ID, no ID of its own, or a full revision other than the one at `BASE`; fix the brief and run it again. Omitting `--brief` warns until 2026-12-09 and fails from that date. Dispatch only after success. For build and design, `attempt-start` marks the matching item `running`. An open play gate makes `attempt-start` exit 2 for build and design, while review and QA can start on an already running item. Use `--item ID` for a nonnumeric job name. An explicit item must exist in the same scope, agree with any numeric task and be free of a `needs-david` hold. Without an explicit item or verified route, a missing match still permits a standalone receipt. For `needs-david`, `landed` or `dropped`, it also reports the preserved state on stderr. An open attempt reserves the logical repo/scope/task/stage across worktrees, revisions and providers. A conflicting start leaves the receipt unchanged. Before it reads the brief, a start also exits 2 when the target machine already runs its `cap` of workers: use another machine, close a finished attempt or queue the job ([choose the machine](../flowstate/adapters/t3-workers.md)). Ledger writes and `takeover` close undelivered open attempts older than 24 hours with the outcome `expired`; for a younger one, verify what happened and close the preceding attempt before retrying. Add `--isolated` for a worker in its own host worktree. Give the worker the expected repo, full revision, scope and attempt ID. A shared worker must use the exact expected worktree, not a sibling at the same revision.
2. Before reads or edits, the worker runs `attempt-check ID --checkout . --scope KEY` in its actual checkout. For an isolated worker add `--assigned-checkout PATH` from the host's worktree assignment, not a guess based on the current directory. For a local worker, the `--compact` start receipt prints this command as `worker_check` when the script path, attempt ID and scope are plain text; paste it into the task, or write it by hand when it is absent. A remote worker uses `attempt-remote-check` instead (see below). If the assignment is unavailable or verification fails, stop. A refusal names what differs or what to add; fix that before starting another attempt. A wrong checkout is refused before Git runs there, so its repo and revision are not compared. Return the observed tuple with the report. The parent compares it to the ledger and host assignment, not to the worker's prose summary. This is a starting revision: an implementation may legitimately commit afterward. As its last step the worker saves the report to a file and runs `attempt-deliver ID --checkout PATH --report FILE` (the checkout `attempt-check` verified; one delivery per attempt), so the live Lead gets it even if the dispatching Lead has rotated.
3. Close every attempt on its report with `attempt-close ID accepted|failed|cancelled|rejected|limit` unless fallback already closed it. Accept only when evidence and independent gates pass. When check-in and delivery identify the same Codex turn, close records its final turn usage if T3 confirms a completed run owned by that attempt alone. Missing or ambiguous usage stays unknown. Use `--usage-file SUMMARY.json` for manually verified attempt-scoped usage (Claude input, output, cache-read and cache-creation, or Codex input, output and total), or verified whole-attempt `--tokens N`. Never use a cumulative session total or enter zero for unknown usage. Inspect the report before acting on a lost receipt.
4. Use `attempt-report JOB` for attempt outcomes, timestamps and delivered report excerpts. Each excerpt is capped at 240 characters. Add `--full` for the complete stored receipts and reports. Both forms give known usage by provider and tokens per acceptance. Usage totals include failed attempts. Tokens per acceptance is unknown if usage is missing or no attempt was accepted. Use `attempt-split [--hours N]` for recent closed counts by scope and provider with routing flags. Legacy receipts without a close time are excluded from the split.
5. On every failed Codex attempt (limit or HTTP 400), and on a Claude limit failure, run `attempt-fallback ID --error TEXT [--builder-provider P] [--item ID]`. The command reads the [active worker routing mode](../flowstate/reference/config.md#worker-routing). Exit 0 records the switch and closes an open attempt as `limit` (HTTP 400 is recorded as `failed` with `switch_cause` `http-400`). Start a new attempt for the unfinished stage on the printed target. On exit 2, follow normal failure rules for `not-limit` or reconcile an `unknown` attempt. On exit 3 (already switched) or 4 (no target), queue the stage, record the reason and close any open limited attempt.

## Final T3 worker request

A registered Lead or Orchestrator must include a worker check-in in the final T3 delegate request even when model routing is stateless. Use the scoped numeric item as `--task` or pair a nonnumeric task with `--item ID`. This also binds reviews and QA. The dispatch hook checks the binding again against the ledger. It checks the final task text after start, when the remote assignment is available. A saved brief alone cannot prove what the worker received.

Put `Worker attempt: ID` and the check command on separate lines. For local work paste `worker_check` from the compact receipt. Quote a script path containing spaces. Match the receipt's isolation. Shared work can use `--checkout .` or the absolute path of the expected tree. For isolated work request `worktree` and tell the worker to replace `'WORKTREE_PATH'` with the quoted absolute path from the host. Run from that worktree before doing any work. Stop on refusal. A linked worktree on main or master also fails.

Only hosts running the T3 tool gate can refuse a malformed request before dispatch. On other hosts the parent must check the final request itself. The hook cannot observe the eventual worker directory or authenticate a remote CLI path. Compare the worker check-in with the host assignment before accepting work.

For a remote request, add one line starting with `Assignment: ` followed by the complete single-line JSON object from the receipt. Tell the worker to save that object at the assignment path before running the command below. Substitute absolute paths with forward slashes and no spaces, and replace KEY with the scope.

```text
python3 /path/to/flowstate.py attempt-remote-check --assignment /private/job.json --store /private/store --checkout . --scope KEY --assigned-checkout 'WORKTREE_PATH'
```

If the linked host requires a shared launch, put this exact line before the command.

```text
First run t3_worktree_status then t3_worktree_handoff before check-in.
```

The hook sees requests only on hosts that invoke it. Check the final text yourself elsewhere. Check-in verifies the working tree and revision against the supplied assignment. The Lead still verifies the host's actual assignment using T3 metadata.

## Remote worker (linked host)

Use this when the worker runs on a linked host, such as the Mac, and cannot reach the PC ledger. Only two short JSON documents cross hosts: the assignment in the brief and the receipt in the worker's T3 completion. No ledger, settings or secrets are copied.

**Standing yes.** Owner's standing yes (#1856) lets every registered Lead open a worktree thread on a linked Mac for approved work, with no per-launch ask. It supersedes any older rule that asks Owner before each Mac launch.

**Trust boundary.** Neither document authenticates itself. The PC Lead reads the environment, the worker thread and that thread's checkout path from host thread metadata (host-specific steps: [T3 remote receipts](reference/adapters/t3-remote-receipts.md)), never from the receipt or the worker's prose. `attempt-remote-import` compares the receipt with those three values as exact strings. From Git Bash, import also accepts the `cygpath -m` spelling of a POSIX checkout path, so no `MSYS_NO_PATHCONV` is needed. `--environment` at assign records the intended host. The brief names the scope and the assigned checkout; the worker takes `--scope` and `--assigned-checkout` from the brief, not from the assignment JSON or its current folder.

**Launch IDs.** Run `attempt-start --remote-environment` (or `attempt-remote-assign`) from the requesting Lead's session so the PC records its thread ID, and dispatch the worker from that same session. For an `mcp:launch:` worker or a plain `mcp:<uuid>` worker, the delegator is required: append `--delegated-from LEAD_THREAD_ID` to the import command, taking the ID from host thread metadata. Import requires an exact match with the recorded requester, including after Lead rotation. Start a new attempt if the assignment has no recorded requester. If the host cannot isolate a linked worker at dispatch, follow the worktree handoff in the host-specific steps.

**Before dispatch on the Mac.** Run this from the Flowstate checkout with `repo` set to the
absolute path of the Mac checkout that will supply the worker's starting revision. Its configured
`origin` must be the intended repository.

```sh
python3 scripts/live_checkout_sync.py --repo "$repo" --before-dispatch
```

Proceed on `Mac worker setup ready` and exit code zero. The command fetches the branch advertised
by `origin` as its default and fast-forwards the matching local branch. Tracked or staged changes,
an in-progress Git operation, a detached, feature, ahead or diverged checkout, or a failed fetch
blocks dispatch. Untracked files block only when the fast-forward would overwrite them. A refusal
leaves the checkout's branch and files as they were.

For the Flowstate checkout the Mac is installed from, the command also runs `install.py`, so settings and
generated files follow the update. `FLOWSTATE INSTALL OUT OF DATE` means that step failed. Workers can still
start. Run `install.py --check` on the Mac, report what it lists and fix it before the next update.

**Worker commands come from the default branch.** Sync the Mac Flowstate checkout this way too.
The worker runs `attempt-remote-check` and `attempt-remote-deliver` with that checkout's
`shared/skills/flowstate/scripts/flowstate.py`, by full path, and points `--checkout` at its own
worktree. Never use the copy in the revision under review, which may predate the worker's support.
The only exception is the approved pilot below.

| Step | Host | Command |
|---|---|---|
| 1 | PC | `attempt-start ID ... --remote-environment ENV --compact` (atomically reserves the isolated attempt and a slot on ENV, skips local Git baseline hashing, and prints `assignment` JSON). Prefer it to the two-step `attempt-start --isolated` + `attempt-remote-assign ID --environment ENV`, which holds a slot on the PC until the assign moves it, so a full PC refuses it even when ENV has room |
| 2 | Worker, before work | `attempt-remote-check --assignment A.json --store DIR --checkout . --scope KEY --assigned-checkout PATH` |
| 3 | Worker, last step | `attempt-remote-deliver --assignment A.json --store DIR --checkout . --report R.txt`, then end the reply with the printed line. Leave the thread open. After importing the receipt, the owner follows [T3 settlement](../flowstate/adapters/t3-settlement.md). |
| 4 | PC | save that line, then run `attempt-remote-import` below (add `--reviewed --close accepted` for read-only/review/QA attempts that need no downstream code review) |
| 5 | PC | review, then `attempt-close ID accepted --reviewed` (or separate `attempt-reviewed ID` and `attempt-close ID accepted`) |

```
attempt-remote-import ID --receipt R.json --environment ENV --thread T --checkout-path P
```

- **Worker session.** Both worker commands accept delegated-task IDs, `mcp:launch:` IDs and plain `mcp:<uuid>` IDs (lowercase hex). They never read or write a ledger.
- **Worker folders.** `DIR`, `A.json` and `R.txt` live outside the checkout. The checkout is a registered worktree, not the host's main checkout.
- **Path spelling.** `PATH` is absolute, spelled as T3 reports the thread's worktree. The receipt returns that spelling and import compares it unchanged.
- **Report.** UTF-8 text, not blank; the first 15 lines are kept, up to 4000 characters. The escaped receipt must also fit 16 KiB, so non-ASCII text fits less. A refused report does not spend the delivery: fix it and deliver again.
- **Refusals.** Stop on any other failed command. An assignment expires 24 hours after `attempt-start`. Replace a lost or refused assignment by closing the attempt and starting a new one.
- **Replay.** One `--store` checks in once and delivers once per assignment. Another store is not caught on the worker; the PC imports one receipt per attempt.
- **No mixing.** A remote attempt refuses `attempt-check` and `attempt-deliver`, and cannot be accepted before import, at any stage.

**Pilot before landing.** Push the candidate branch first as an isolated ref; that needs no Owner ask ([landing authority](reference/adapters/landing-authority.md)). The worker then runs the bridge from a temporary copy and leaves the host's main checkout alone. The host needs Python 3.11 or newer.

```
git -C REPO fetch origin BRANCH
git -C REPO archive -o /tmp/bridge.tar SHA shared/skills/flowstate/scripts
mkdir /tmp/bridge
tar -xf /tmp/bridge.tar -C /tmp/bridge
python3 /tmp/bridge/shared/skills/flowstate/scripts/flowstate.py attempt-remote-check --scope KEY ...
```

On the first live run, confirm that the worker's thread ID equals the delegate's child thread ID (host-specific steps: [T3 remote receipts](reference/adapters/t3-remote-receipts.md)).

## Review miss trial

Start each verdict attempt with `--kind review` and the actual reviewer `--provider` and `--model`. For a panel verdict, use the judge's attempt. Close a passing verdict as `accepted`. Close a returned FAIL as `failed`.

If that branch later needs a fix or makes main red, the Lead uses `attempt-report JOB --full` to identify the passing attempt for the affected revision. Run `flowstate.py attempt-review-miss ID --evidence REF` with a fix commit, issue or failing main run that establishes the miss. The ID links the evidence to the reviewer model and reviewed revision. The same evidence can be submitted again and counts once per passed attempt.

Run `flowstate.py attempt-split --review-misses` at the end of the trial. It prints passes, misses and the fraction of passes with a recorded miss for each reviewer model. The cohort is passing verdicts closed from 2026-12-03 through 2026-12-17 UTC, including later misses linked to those verdicts. A missing model row means the ledger has no passes for that model in the window.
