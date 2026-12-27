# T3 settlement after handoff

Keep every current EA, Orchestrator and Lead open, even when quiet, stale or apparently finished. Never automatically settle yourself, a user conversation or a pinned thread. This applies during retro, tidy, rotation, ticket exits and late wakes. A printed settle call, elapsed time, an empty queue or an idle status grants no authority. Explicit user requests are separate.

## Daily EA tidy

During the existing daily pass, enumerate linked environments with `t3_environment_links`. For each verified environment and project, page through `t3_thread_list` with `settled: false` and `includeSubagents: true`, including top-level delegated launches. Compare with portfolio routes, `who --all --json`, `idle-check --json`, retirement records and closed deliveries in the owning project store. Include misses beyond the idle-check window. Keep inaccessible hosts, partial pages and ambiguous routes pending. Record coverage, skipped reasons and unresolved IDs in the existing report. Never infer an empty host or retry an uncertain action blindly.

Route each miss once through the current EA → Orchestrator → Lead chain to the dispatching Lead or direct successor. The EA handles its own verified predecessor. Only the owner performs the check below, both at completion and on a missed handoff. No new schedule, polling, archive, deletion or changes to wake or worktree policy.

## Owner check

1. Match the original dispatch or transfer to a raw environment, project and thread ID triple. Verify the current owner and all registrations across stores, including aliases, using fresh host and ledger reads. Reject reused IDs, stale ownership, conflicting roles and unknowns. For a worker, verify parent or delegated-from identity against the dispatch, completed final run, imported or local delivery, accepted closed attempt and recorded result in the owning note. For a predecessor, verify all keys transferred, checkpoint restored, required wake binding verified and outstanding deliveries forwarded. A launch or send alone is insufficient.
2. Read that exact target with `t3_thread_read` on its environment. Check pending approvals, asks, holds, linked open PRs, active work, queued messages, children and scheduled or background tasks against the relevant sources. Any blocker or missing evidence keeps it open. Repeat the checks and read immediately before action. Discard changed evidence.
3. Run `python <skills>/flowstate/scripts/thread_tidy.py PROOF.json` from the owning project in the owner's thread. The helper reads the selected ledger and checks your normalized evidence. It cannot query T3 or establish the truth of your observations. Use a private temporary JSON file with these fields.

   - `target` is the independent dispatch or transfer triple as an array in the order above.
   - `first` and `fresh` each contain string fields `environment`, `project`, `thread`, `owner` (raw caller ID), `revision` (last run and change marker), `status` and `observed` (UTC ISO timestamp of that read). Include explicit booleans `disposable`, `handoff`, `pinned`, `user`, `approval`, `hold`, `pr`, `work`, `tasks`, `settled`. Never default missing fields. Both reads must be within 60 seconds and agree apart from time.
   - For workers include `attempt` (receipt ID). Local workers also need `parent` and `localEnvironment` from verified host metadata. For retired roles supply `takeover: true` only after the checks above.

4. On exit 0 only, use the returned `environmentId` and `threadId` together in one `t3_thread_organize` call with `action: "settle"`. Restart verification after any delay. Confirm successful settlement of that exact target by readback before recording success. Only then run `thread-settled t3:<id>` for a predecessor. A scheduled, refused or uncertain result stays pending. Correct an erroneous stamp with `thread-settled --refused t3:<id>`. Leave already settled threads alone.
