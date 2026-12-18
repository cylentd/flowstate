---
name: bug-bounty
description: Find and triage product bugs. A crew of finders each returns findings with an evidence pack; triage replays every repro in a fresh context before filing, dedupes by fingerprint and files GitHub issues.
when_to_use: "run a bug bounty", "hunt for bugs in <project>", "triage these findings", "file the bug". Not for reviewing a diff before landing (review-panel), not for writing the fix's tests (testing), not for one-off manual QA with no filing.
argument-hint: "[crew|triage] [project]"
---

Input: $ARGUMENTS. The caller is the thread that dispatches workers (a Lead or main session). Finders are its workers; none dispatches anyone. `<skill>` is this folder as an absolute path.

## Parts

| Part | Does | Reference |
|---|---|---|
| Crew | Finders hunt, each returns findings with an evidence pack | `references/crew.md` |
| Triage | Replay in a fresh context, dedupe, prioritise, file | `references/triage.md` |

## Priority

| P | Meaning |
|---|---|
| P0 | Blocks the main task or loses data |
| P1 | Obvious on a first visit or the main route |
| P2 | Noticeable, with a workaround |
| P3 | Polish |

## Evidence pack (every finding)

- `capture`: a screenshot with the defect boxed.
- `measured`: element ids, rects or overlap px, the console error, the state.
- `steps`: repro from empty storage, with `seed` and `viewport`.
- `clip`: a short video, required when `needs_input` is true (the bug needs input or motion).

A finding missing any of these is rejected, not filed.

## Rules

- **Typed evidence.** A finding's evidence is validated by type before anything else; a malformed pack is rejected, the rejection is persisted in the ledger and counted per finder.
- **Fresh replay before filing.** Triage replays each repro in a new browser context, empty storage, twice. A replay record must hold boolean outcomes and provenance (distinct context ids, `fresh`, `storage_empty`); anything else is INVALID, not a pass. A finding that does not reproduce is dropped and counted against its finder's false-positive rate (`not_reproduced / replayed`). Provenance is checked structurally, not cryptographically.
- **Advisory evidence** (`method: vision` or `human`) is `unconfirmed` and P2 at most, even when confirmed. Only a deterministic, confirmed P0/P1 finding that is still present blocks the gate (`triage --enforce-gate`).
- **Existing issues.** A repeat of an open issue confirms it; of a closed one reopens it. Only an explicit entry in `--lead-decisions` changes an existing issue's priority.
- **Fingerprint** = project + state + rule + sorted control ids, first 12 hex of sha256. The viewport is not part of it, so one defect seen at five sizes is one issue. A later finding with the same fingerprint merges into the open issue at its highest priority.
- **Suppressions** need `fingerprint`, `reason`, `owner`, `expires` (at most 90 days out) and `reviewed_by` (not the owner). An invalid suppression suppresses nothing.
- **Budgets per run:** `max_runs`, `max_seconds`, `max_findings`. At a limit the run stops and reports incomplete coverage.
- **Tracking:** GitHub issue labelled `bug-bounty`, a priority label (`P0`..`P3`) and `source:<finder>`, with a generated body. The fixing commit says `Fixes #N`.
- **Captures** go in the repo's capture store outside Git, never into Git. Commit receipts (JSON) only.

## Commands

Each prints one JSON document.

```
bounty.py triage --findings F.json --replays R.json [--issues I.json] [--suppressions S.json]
                 [--lead-decisions L.json] [--check-files DIR] [--repo O/N] [--ledger L.json --run-id ID] [--enforce-gate]
```

`triage --enforce-gate` exits 1 while a confirmed deterministic P0/P1 is present.

## Flow

1. **Crew.** Dispatch finders (`references/crew.md`) with the screens, a budget and the evidence-pack rule.
2. **Replay.** For each finding, replay the repro twice in fresh contexts and write one JSON map from fingerprint to the replay record, keeping every per-run record.
3. **Triage.** Run `triage`; it returns an action per finding (`file`, `duplicate`, `dropped`, `suppressed`, `rejected`) plus finder rates. File the `file` actions with `gh issue create`, using the returned title, labels and body.
4. **Fix.** The fixing branch says `Fixes #N`.

## Tests

Pure logic and the CLI have tests beside the code. Run named files only, for example `scripts/test_bounty_triage.py`; never a directory, never the full suite.
