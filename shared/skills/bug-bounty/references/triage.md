# Triage: replay, dedupe, prioritise, file

Run in a fresh context with only the findings, the replay results, the open issues, the suppression list and any Lead decisions. No finder context carries over.

## Order

1. **Evidence check.** A finding with a bad priority or a missing or mistyped evidence field is `rejected`. The rejection is written to the ledger and counted against the finder (`--ledger L.json --run-id ID`).
2. **Merge by fingerprint.** One entry per fingerprint. The highest priority wins, except that advisory evidence (`vision`, `human`) is capped at P2 and never raises a deterministic finding. Sources, viewports and finders are kept.
3. **Replay record check.** Each run must be a real boolean, and each run needs provenance: a `context_id` unique across the replays, `fresh` true and `storage_empty` true. A malformed record, a repeated context id or a non-boolean outcome gives verdict `INVALID` and a `rejected` action, never a pass. Provenance is verified structurally, not cryptographically.
4. **Replay verdict** from the runs for that fingerprint:

| Verdict | Runs | Outcome |
|---|---|---|
| `reproduced` | all true, at least 2 | file, `confirmed` |
| `not_reproduced` | all false | `dropped`, counted against the finder |
| `unstable` | a mix, or fewer than 2 | file, `unconfirmed`, P2 at most |
| `unreplayed` | none | deterministic: `rejected`; vision: file `unconfirmed`, P2 at most |
| `INVALID` | bad record | `rejected` |

5. **Suppression or existing issue.** A valid suppression gives `suppressed`. A fingerprint with an open issue gives `duplicate`; a `reproduced` repeat of an open issue is `confirm`, of a closed one `reopen`. A priority change on an existing issue happens only when `--lead-decisions` maps that fingerprint to `{priority, decided_by: "lead", reason}`; without one the issue keeps its priority and the action notes the proposal.
6. **File** the rest.

## Suppressions

`fingerprint`, `reason`, `owner`, `expires`, `reviewed_by`. The expiry is at most 90 days out and the reviewer is not the owner. An invalid entry suppresses nothing and is listed in `suppression_errors`. An expired one lapses and the finding files again.

## Filing

```
gh -R <owner/repo> issue create --title "<title>" --label bug-bounty --label P1 --label source:<finder> --body-file <file>
```

Title, labels and body come from `bounty_finding.issue_title`, `labels` and `issue_body`; the generated body carries the evidence pack, the replay verdict and the fingerprint. The fixing commit says `Fixes #N`. The issue stays open until its retro and receipts verify (`bounty.py can-close`).

## Board

`bounty.py board --owner O --number N --repos O/A O/B --project-name NAME` (or `--adapter A.py` with `PROJECT_NAME`) prints the cross-repo project board contract (fields, items, automation). It is never executed by the skill. Status options are `Triaged`, `Fixing`, `Retro due`, `Closed`; a labelled issue enters at `Triaged`, and only with a valid replay receipt (`item_commands` refuses without one). A vision-only finding is filed only after a replay or a passing deterministic check confirms it. `bounty.py board-scope` reports whether the `gh` token has the `project` scope; setup is blocked while it does not.

## Finder scoring

`finder_stats` reports `replayed`, `not_reproduced`, `rejected` and `false_positive_rate = not_reproduced / replayed` per finder. `unstable` and `unreplayed` do not count. Report n with the rate; a rate on 3 replays is not a trend.

## The gate: only deterministic, confirmed findings block

`triage --enforce-gate` exits 1 while a `confirmed`, deterministic finding of priority P0 or P1 is still present. Vision and human evidence never blocks, whatever its priority; the cap at P2 keeps advisory evidence from promoting a block. Which priorities block is the constant `BLOCKING_PRIORITIES` (P0, P1); the Lead may change it.
