---
name: bug-bounty
description: Find, triage and retro product bugs. Triage, retro and replay work for any web project; blind discovery targets thumbstick-driven touch games. A crew of finders each returns findings with an evidence pack; triage replays every repro in a fresh context before filing, dedupes by fingerprint and files GitHub issues; the retro names why the bug escaped and adds a prevention check that fails on the broken revision and passes on the fix. Also replays a known bug across its broken and fixed revisions.
when_to_use: 'Say "run a bug bounty", "hunt for bugs in <project>", "triage these findings", "file the bug", "write the retro for #N", "does this repro still happen", "replay #N on the broken revision", "pick the screens for this diff". Not for reviewing a diff before landing (review-panel), not for writing the fix''s tests (testing), not for one-off manual QA with no filing.'
argument-hint: "[crew|triage|retro|replay] [project]"
---

Input: $ARGUMENTS. The caller is the thread that dispatches workers (a Lead or main session). Finders and the replayer are its workers; none dispatches anyone. `<skill>` is this folder as an absolute path.

## Parts

| Part | Does | Reference |
|---|---|---|
| Crew | Finders hunt, each returns findings with an evidence pack | `references/crew.md` |
| Triage | Replay in a fresh context, dedupe, prioritise, file | `references/triage.md` |
| Retro | Why it escaped, plus a prevention check | `references/retro.md` |
| Replay | One repro spec run on a live build, or across a broken and a fixed revision | `references/adapter.md` |
| Discover | Blind discovery for thumbstick-driven touch games: walk ordinary user journeys from a journey map, detect generic defects, replay each | `references/crew.md` |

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
- **Blind discovery** walks ordinary user journeys from a journey map (no teleport, no control names). Detectors are generic (`partial-cover`, `input-intercepted`) and discover the controls themselves; the map supplies places, the movement contract and setup, and may name a selector for the move input. Each finding is replayed twice in fresh contexts. Coverage records runtime, model cost and what was left uncovered per journey.
- **Fingerprint** = project + state + rule + sorted control ids, first 12 hex of sha256. The viewport is not part of it, so one defect seen at five sizes is one issue. A later finding with the same fingerprint merges into the open issue at its highest priority.
- **Suppressions** need `fingerprint`, `reason`, `owner`, `expires` (at most 90 days out) and `reviewed_by` (not the owner). An invalid suppression suppresses nothing.
- **Impact selection** uses the project's dependency map: changed files map to the screens they reach. Docs, tests and `.md` files are ignored. An unknown runtime file runs the bounded critical set (at most 12 runs) and logs a gap line. **Never the full suite on a land.**
- **Budgets per run:** `max_runs`, `max_seconds`, `max_findings`, `max_model_cost`. At a limit the run stops and reports incomplete coverage.
- **Tracking:** GitHub issue labelled `bug-bounty`, a priority label (`P0`..`P3`) and `source:<finder>`, with a generated body. The board (`bounty.py board`) is a generated cross-repo contract and is never executed here; running it needs the `project` token scope (`board-scope` checks). The fixing commit says `Fixes #N`.
- **Closure is verified, not supplied.** `can-close` recomputes each replay verdict from its runs, checks the replay file hashes, resolves both revisions in git, requires broken and fixed to differ with distinct contexts, and finds a `Fixes #N` commit in `broken..fixed`. A retro with a link alone does not close an issue.
- **Retro:** one `escape_reason` from the list, then a prevention check that fails on the broken revision and passes on the fixed one (the revisions must differ).
- **Captures** go in the repo's capture store outside Git, never into Git. Commit receipts (JSON) only.

## Commands

Run with the Python that has Playwright (the project's virtualenv). Each prints one JSON document.

```
bounty.py replay --spec S.json --url URL --out DIR [--adapter A.py] [--viewport WxH]
bounty.py history --spec S.json --worktree W --broken REV --fixed REV --server "CMD {port}" --port P --out DIR
bounty.py discover --project P (--url URL | --base-url URL) --out DIR [--map M.json] [--scope nightly|changed]
bounty.py triage --findings F.json --replays R.json [--issues I.json] [--suppressions S.json]
                 [--lead-decisions L.json] [--check-files DIR] [--repo O/N] [--ledger L.json --run-id ID] [--enforce-gate]
bounty.py impact --changed A B --dep-map M.json --critical C.json [--max-runs N]
bounty.py can-close --issue N --retro R.json --base-dir DIR --repo GIT_CHECKOUT
bounty.py board --owner O --number N --repos O/A O/B (--project-name NAME | --adapter FILE.py defining PROJECT_NAME)
bounty.py board-scope
```

`replay` exits 1 while the defect is present. `history` exits 1 when the receipt has a problem, such as a missing or pending fixed revision. `triage --enforce-gate` exits 1 while a confirmed deterministic P0/P1 is present. `can-close` exits 1 with the reasons. `board-scope` exits 1 while the `gh` token lacks the `project` scope.

## Flow

1. **Select.** `impact` picks screens from the diff, or the critical set when impact is unknown. `discover --scope changed` does this itself; `--scope nightly` runs every journey in the map. With no map, a provisional first-visit journey runs.
2. **Crew.** Run `discover` for blind findings and/or dispatch finders (`references/crew.md`) with the screens, a budget and the evidence-pack rule.
3. **Replay.** `discover` writes `replays.json` itself. For a finder's finding with a spec, run `replay` (fresh context, 2 runs) and write one JSON map from fingerprint to the replay record `replay` prints, keeping every per-run record.
4. **Triage.** Run `triage`; it returns an action per finding (`file`, `duplicate`, `dropped`, `suppressed`, `rejected`) plus finder rates. File the `file` actions with `gh issue create`, using the returned title, labels and body.
5. **Fix.** The fixing branch says `Fixes #N`.
6. **Retro.** Before closing, write the retro (`references/retro.md`), prove the prevention check with `history`, and run `can-close`.

## Adding a project

Write an adapter, a journey map and, for known bugs, repro specs (`references/adapter.md`). A project keeps its own example adapter, journey maps, specs and receipts outside this repo, in the project's own files. Journey maps (`journeys*.json`) drive discovery; `specs/*.json` are teleport-style prevention specs, targeted checks and not discovery; the formats are in `references/adapter.md`.

## Tests

Pure logic and the CLI have tests beside the code. Run named files only, for example `scripts/test_bounty_triage.py`; never a directory, never the full suite.
