# Source strategy and evidence

Read `../framework/strategy.md` before changing test cadence. It starts with TDD, assigns each behavior to its cheapest adequate test level, and separates cheap land checks from full milestone qualification. The framework folder is the one normative copy; `PROVENANCE.json` there records its version.

- Reporting contract: `../framework/test-reporting.md`. Collect native receipts without rerunning tests; distinguish comparable flakes, defect detection, skips, cache hits and unmeasured effectiveness.
- Repo commands and adoption gaps: `../framework/repository-rollout.md`. A policy change does not migrate every scheduler, fallback, worker brief or postland job.
- Protected expectations: keep freeze enforcement, but require a small behavioral diff and independent oracle when seeking reapproval. A rubber-stamped golden or hash is not effectiveness evidence.

Default land_gate.py runs the cheap integrity checks only. milestone.py runs the required lanes and bounded mutation; --only mutate or --full on the gate ask for mutation alone and reuse a milestone's result on identical inputs. Neither flag runs the product's full regression suite. Existing required upstream or regulated qualification remains intact.
