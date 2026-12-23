# Migrate historical taste rounds

Run `taste-migrate` from the Orchestrator thread explicitly bound to the item’s scope. Pin the
reviewed manifest by SHA-256. Its `rounds` array starts at the next ledger round without gaps.
Each entry needs `round`, `reviewer`, `scope` (`full` or `narrowed`, also spelled `narrow`),
and `captures` (paths relative to the manifest or absolute, with SHA-256 digests). For a
narrowed review, quote the complete scope statement in `scope_note`.

- `evidence_kind: sealed_legacy_receipt` requires every capture from the unbound `taste.json`
  and the original reviewer permit and consumption record. An optional delivered attempt
  needs both `attempt` and `report_sha256`.
- `evidence_kind: imported_attempt_evidence` requires `attempt`, `report_sha256` (exact UTF-8
  ledger report), `summary` (`path` and `sha256`), and `reported_verdict` (`PASS` or `ITERATE`).
  The delivered attempt must match the item and scope. An imported `PASS` requires a narrowed
  scope. Only a sealed receipt supports a full-scope `PASS`. Imports leave the item’s verdict unchanged.

A prose summary and ledger report must agree on the verdict and scope. A QA capture summary
must list the verified PNGs, show every expected capture passed, and have no failures. For QA
summaries the ledger report supplies the visual verdict and scope, backed by attempt outcome
`accepted` for `PASS` or `failed` for `ITERATE`.

Pass `--item`, `--manifest`, `--manifest-sha256` and `--reason`. Add `--dry-run` to preview.
Replaying the same manifest and reason reuses its audit entry. To reverse, pass `--item`,
`--rollback MIGRATION_ID` and `--reason`. Rollback restores the prior counter if the item’s
taste state still matches. Original files stay in place.
