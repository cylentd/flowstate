# Full-suite receipt and regression status

Use one receipt path per repository. Both the writer and the reader take that path from the caller. The caller supplies the repository's cumulative land count from the same source for each call.

## Record a full-suite run

Call `record_receipt(path, Receipt(completed_at, result, land_count))` from `shared/scripts/full_suite_receipt.py`, or run that script with the receipt path and `--completed-at`, `--result` and `--land-count`.

The receipt is a UTF-8 JSON object.

| Field | Value |
| --- | --- |
| `completed_at` | Completion timestamp in UTC. The writer accepts timestamps with an explicit offset and normalizes them to UTC. |
| `result` | `pass` or `fail` for the completed suite. |
| `land_count` | Nonnegative cumulative land count at the revision tested. |

The writer creates the parent directory and replaces the receipt atomically. It keeps a sibling lock file to serialize writers. Repeating the same write or replaying an older run leaves the stored receipt intact. A different receipt with the same completion time raises an error.

The agent-config scheduled job writes `~/.flowstate/regression/agent-config.json` under the job user's profile. It pins the jobs checkout's revision in a temporary worktree and uses that revision's cumulative first-parent commit count. The runner writes a completion file after both suite groups finish and its worker claim is released. The job checks that the completion file agrees with the native exit status and that the worktree is clean with an unchanged HEAD reflog. The job records publication and cleanup errors in the full-regression log.

For the agent-config status reader, run `git rev-list --first-parent --count <revision>` with the current default-branch revision in a checkout with complete history. Use that count as `--land-count`.

## Read regression status

Call `regression_status(path, now=..., land_count=..., max_lands=..., max_age_days=..., milestone_at=...)` from `scripts/flowstate_regression.py`. The script accepts the receipt path and the corresponding flags `--now`, `--land-count`, `--max-lands`, `--max-age-days` and optional `--milestone-at`.

Supply explicit timestamps and positive integer thresholds. For Flowstate policy #1215, pass `--max-lands 15` and `--max-age-days 7`. When available, pass the time the latest milestone's final item landed as `--milestone-at`.

The status object contains `completed_at`, `result`, `lands_since`, `due` and `reasons`. Lands since is the current count minus the receipt count. A missing receipt gives null values for the first three fields. Malformed receipts and invalid inputs raise errors. Both commands exit with status 2 for errors.

| Reason | When it appears |
| --- | --- |
| `missing_receipt` | The receipt file is absent. This is the sole reason in that case. |
| `failed` | The latest recorded full suite failed. |
| `milestone_completed` | The latest milestone landed after the receipt's completion and by the time of evaluation. |
| `land_count` | Lands since reached the supplied land threshold. |
| `age` | Elapsed time since completion reached the supplied threshold in whole days. |

The reader returns every applicable reason in table order. `due` is true when there is at least one reason.
