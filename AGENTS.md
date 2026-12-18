# Flowstate test disclosures

For this repository, log changes to previously landed tests; do not ask Owner for per-test tokens. Keep the disclosure with the change in Git. Use the existing freeze trailer format: `Test-Tightened: <entry> <stronger guarantee>` or `Test-Reapproved: <entry> <old behavior, new behavior, why>`. In this repo the latter records the change, not a claim of personal sign-off. For removed assertions, also use the assertion gate's required disclosure. The author supplies any missing disclosure; that is not a question for Owner.

At the existing independent landing review, compare the actual test diff with its disclosures. Flag skipped cases, removed assertions, wider tolerances and tests changed merely to make a failure disappear. Record what coverage was lost, what replaces it, or why it is no longer needed. Routine input renames and fixture edits do not need another approval round. Escalate a real unresolved behavioral decision, not the fact that a test changed. Keep the normal tests and independent source verdict; do not start an extra reviewer on each edit.

For a retrospective, use `git log --extended-regexp --grep='^(Test-Reapproved|Test-Tightened|Assertion-Removed):' --format='%h %s%n%b' main`. Check the associated diff before drawing conclusions. No recurring model wake is required.

## Portability and local install

- Keep tracked files (`scripts/`, `shared/`, `packages/`) machine-agnostic: never hardcode personal environment IDs, hostnames, URLs, or local paths. Put per-machine settings in `~/.flowstate/config.json`.
- After editing scripts or skills, re-run `install.py` so installed copies stay in sync with the repo.
