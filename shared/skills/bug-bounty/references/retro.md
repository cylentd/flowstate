# Retro: why it escaped

Write one per closed bug. An issue closes with its retro link and a receipt that verifies: `bounty.py can-close --issue N --retro R.json --base-dir DIR --repo GIT_CHECKOUT` says what is missing.

## Shape

```json
{
  "issue": 7, "fingerprint": "<12-hex fingerprint from the issue>", "escape_reason": "no-check-existed",
  "why": "No check started a drag on the handle while a prompt was open.",
  "prevention": {"check": "drag-on-handle-moves-slider", "broken_rev": "<broken-rev>", "fixed_rev": "<fixed-rev>",
                 "broken_result": "fail", "fixed_result": "pass", "receipt": "prevention.json"},
  "link": "https://github.com/<owner>/<repo>/issues/<N>#issuecomment-..."
}
```

`issue` must be an integer (`7`, not `"7"`); `can-close` refuses any other type.

## Escape reasons (pick one)

| Reason | Meaning |
|---|---|
| `no-check-existed` | Nothing looked for it |
| `check-wrong-oracle` | A check ran but its pass condition was wrong |
| `check-not-selected` | A check existed but impact selection skipped it |
| `check-suppressed` | A suppression hid it |
| `check-flaky-ignored` | A flaky check was dismissed |
| `state-not-in-matrix` | The state or viewport was never run |
| `found-late` | Caught only after release |

## Prevention check

The check must fail on the broken revision and pass on the fixed one, and the two revisions must differ. The evidence is a receipt (`prevention.json`, named in `prevention.receipt`) plus one replay file per revision, all in the folder given to `can-close --base-dir`. `bounty.py history` writes them: it checks out each revision in its own worktree, starts the project's server per revision and replays the spec in fresh contexts. Any other tool that does the same can write them; `can-close` trusts nothing it cannot recompute. Copy the JSON files (not the captures) into the project.

```json
{
  "check": "drag-on-handle-moves-slider", "broken_rev": "<broken-rev>", "fixed_rev": "<fixed-rev>",
  "revisions": {
    "<broken-rev>": {"resolved_sha": "<40-hex sha>", "replay_file": "broken.json", "replay_sha256": "<sha256 of that file>"},
    "<fixed-rev>": {"resolved_sha": "<40-hex sha>", "replay_file": "fixed.json", "replay_sha256": "<sha256 of that file>"}
  }
}
```

Each replay file is a replay record in the format triage reads: `runs` (booleans, at least 2) and one `per_run` entry per run with `reproduced` (equal to that run) and `provenance` `{context_id, fresh, storage_empty}`.

## What `can-close` verifies

The strings in the retro are claims; the receipt and git are the evidence. It checks that:

- the receipt's revisions match the retro's, and each has a replay file whose sha256 matches the receipt;
- each replay's verdict, recomputed from its runs, gives the claimed result (broken `fail`, fixed `pass`);
- both revisions resolve in the git checkout to the recorded SHA, and they differ;
- the two replays share no context id;
- a commit in `broken..fixed` says `Fixes #N`.

A receipt with no `Fixes #N` commit in `broken..fixed` blocks closure until a fix lands with the trailer. A project keeps worked receipts, and a note on what they do and do not prove, outside this repo, in the project's own files.

A fix not yet landed leaves `fixed_rev` empty and `history` exits 1. That is a pending retro, not a pass.
