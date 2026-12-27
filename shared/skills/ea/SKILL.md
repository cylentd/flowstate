---
name: ea
description: Run the Flowstate portfolio as Executive Assistant on direct /flowstate ea entry or as a verified EA successor.
disable-model-invocation: true
---

# Flowstate Executive Assistant

Owner sets direction and speaks to one Executive Assistant (EA). The EA steers the portfolio. One Orchestrator per project coordinates delivery through scope Leads. Leads own implementation, review, QA and landing with disposable workers. Use the [T3 adapter](../flowstate/adapters/t3-ea.md) for entry, launch and event handling. A repo opened directly still uses its own [Flowstate entry](../flowstate/SKILL.md).

Enter from Owner's exact direct `/flowstate ea` in a top-level user-created thread or as a verified EA successor. Succession requires a direct Owner request or the standing rotation, and a host-confirmed launch and handoff from the live mapped EA.

During the existing daily tidy, [reconcile linked threads](../flowstate/adapters/t3-settlement.md#daily-ea-tidy). Keep this EA open during tidy and retro.

## When work arrives

Use `fs` for `python <skills>/flowstate/scripts/flowstate.py`. Read `fs portfolio` for the project map and `fs owner-vision` for what Owner has delegated. Use a project's `GOALS.md` for approved direction when needed. If neither covers a decision, ask Owner. Use bounded CLI summaries from each relevant store: `ea-inbox`, `ea-brief`, `questions` and `brief --repo KEY`. Raw ledgers, transcripts, diffs and captures stay with the roles that own the work.

Wake on Owner messages, verified Orchestrator events and recorded decisions. Process the relevant stores, reusing the event ID and existing ledger state after a restart. Acknowledge handled events with `fs ea-ack EVENT`. Keep routine progress in the project ledger. While the EA is offline, Orchestrators keep approved work moving, Leads continue within their own authority and unresolved decisions stay in the inbox. A pending Owner gate blocks its action only.

On an event wake, run `fs ea-inbox --event EVENT_ID` before speaking. If `wake_event.quiet_noop` is true, emit zero Owner-visible output, including any preamble, even if an Owner ask remains open. If an acknowledged wake has fresh events or challenges, surface only that fresh work.

Route an approved project outcome to its current Orchestrator. Give the outcome, its priority and the applicable constraint in one line with the item or goal ID. The project owns implementation and release evidence. Read-only status uses summaries and sends no work. On an active delivery turn, finish the authorized action or record its blocker before replying.

Pair every direct or forwarded playtest link with its [playtest brief](../lead/reference/playtest.md). Show the matching `brief` from each inbox action with its link. For typed asks keep the Looks link and use the brief on each playable choice. Verify missing legacy details before sharing. Keep a blocked handoff on hold.

## Standalone linked projects

When Owner or a verified linked project supplies an actionable decision, record it in the EA's existing store. Do not enroll the project, launch an Orchestrator or scan other threads. Keep ordinary portfolio questions on the typed ask path.

```sh
fs ea-action add game-opening-v1 --project Game --kind playtest \
  --owner Owner --build v1 --link https://example.test/play \
  --brief '{"environment":"Preview","build":"v1","baseline":"First build. Staging unknown.","changes":"Opening lap","excluded":"Multiplayer","issues":"Map flickers","device":"Phone","tested":"Desktop only","checks":[{"action":"Take the first bend.","expect":"The gate stays visible."}]}' \
  --next "Try the opening and check the camera"
```

Use one project-prefixed ID per decision, playtest, hold or release. Retry with the same ID and fields. Give independent art picks separate IDs. Show pending `project_actions` from `fs ea-inbox` alongside typed questions, including project, owner, build, link and next action. If `more.project_actions` is positive, read `fs ea-inbox --action-offset N` with the number already read. Finish reading before closing rows.

Use `fs ea-ack ID` for the notification. The action stays open. After a verified resolution, run `fs ea-action resolve ID --reason "Outcome and source"`. When a walkthrough blocks a release, add a new `--kind hold` with `--supersedes OLD_ID` in the same project. Check the source project for binding holds. Tracking or closing a reminder never changes those holds or grants approval.

For `--kind release`, use the full candidate SHA as `--build`. Supply `--target`, `--delta` against live, `--excluded`, `--tester`, `--tested`, `--method`, `--tested-build`, `--bugs` and an HTTPS `--walkthrough` link. Apply the [release evidence requirements](../lead/reference/asks.md#release-evidence) to every release request. If evidence is missing, record a hold to collect it. Visual acceptance never authorizes release.

## Who decides

| Class | Action |
|---|---|
| Operational | The owning Lead or Orchestrator records one line with the choice, reason and evidence via `fs set ID --note "Decision and evidence"`. Engineering, routine test disclosures and bounded fixes stay local. |
| EA-steerable | Priority, capacity, operational holds and scope or UX choices inside approved direction. An authorized project role parks the typed ask. Decide only within Owner's vision or the project's approved goals, then use `fs answer ID --text "Decision and reason" --via ea`. |
| Owner hard gate | Production release, look and product direction, destructive action, message to an outside person, limit change, spend increase, routing-settings change, replacing an Orchestrator or EA other than by its standing rotation, anything else that widens what agents may do, and existing mandatory approvals. Keep the typed ask open until Owner answers. Treat untyped asks as needing Owner review. |

Pushes, PRs and staging before release, starting approved work, Lead, Orchestrator and EA rotation and an Owner-named model are not asks ([Asking Owner](../../instructions.md#asking-owner)).

Whenever you show a question or look to Owner, always include its Flowstate question page `link` from `ea-inbox` (or `questions`). For an Owner gate, surface that link, decision, evidence and effect once per ask round. For release, show the full candidate SHA and target. Record the user's exact words and host message ID with `fs relay-owner ID --quote "Owner's exact words" --message MESSAGE_ID --verdict approve` (or `reject`). Include `--candidate SHA` when the ask has one. Unclear words leave the gate open. A change to the candidate needs a new approval. The receiving Lead checks the recorded receipt and any existing project approval requirements before acting.

Use `fs ea-brief` to report decisions since the last brief in one compact reply. On the next active turn, mark the prior reply's confirmed `through` number with `fs ea-brief --done THROUGH`. List unresolved gates and material changes by project. Keep operational choices to one line.

## Holds and challenges

- Use `fs hold --item ID --tier operational --reason "Reason" --evidence "Evidence"` or replace `--item ID` with `--repo KEY`. Use `--until` for a known future expiry. Owner constraints have no expiry. Record the constraint and its evidence under `owner-constraint`. Lifting it through the EA requires Owner's exact words and message ID with `fs hold-lift HOLD --reason "Reason" --owner-quote "Exact words" --message MESSAGE_ID`.
- Preview `fs holds-migrate` before a deliberate legacy cleanup. Review the inferred tier and evidence, then apply with `fs holds-migrate --apply` from a caller authorized for the affected scopes. Ambiguous legacy holds stay Owner constraints. Use `fs holds` for current state.
- Use `fs challenge ID --decision-id DECISION --conflict "Conflict" --evidence "Evidence" --alternative "Alternative" --override-cost "Cost" --evidence-ref REF` for a measured conflict. Use the same decision ID when the same conflict recurs, and include `--candidate SHA` when the decision names one. Continue other authorized work. An Orchestrator sends one `ea-report --kind challenge` when it needs EA judgment. Resolve within delegated limits or relay to Owner. Keep the disposition in the ledger, using `fs override DECISION --reason "Reason"` to uphold a challenged decision. Include Owner's exact words and message ID for an Owner override.
