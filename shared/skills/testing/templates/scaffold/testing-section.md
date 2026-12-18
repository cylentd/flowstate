## Testing

TDD is the default; standards live in the `testing` skill. Start each behavior with one failing test.

| Do | Run |
|---|---|
| Focused | `python $HOME/.agents/skills/testing/scripts/lanes.py focused --target {example}` |
| Red, then green | `python $HOME/.agents/skills/testing/scripts/tdd_receipt.py red {example}`, later `green {example}` |
| Cheap (land) | `python $HOME/.agents/skills/testing/scripts/lanes.py cheap --trigger land` |
| Full | `python $HOME/.agents/skills/testing/scripts/lanes.py full --trigger milestone` |
| Milestone | `python $HOME/.agents/skills/testing/scripts/milestone.py run --base <ref>` (the first needs `--base`) |
| Report | `python $HOME/.agents/skills/testing/scripts/quality_report.py show` (reads receipts, runs no test) |
| Worktree deps | `python scripts/reuse_worktree_deps.py --stack {stack}` (reuses deps on lockfile match) |
| Doctor | `python $HOME/.agents/skills/testing/scripts/doctor.py --repo .` |

- **Prerequisites:** {prerequisites}.
- **Selection fallback:** `cheap` runs static-impact discovery (`scripts/select_tests.py`) and never equals `full`; unmapped or shared changes emit `WARNING: full-suite fallback` and run the full suite. An empty selection is incomplete, never a pass.
- **Parallel checks & UI evidence:** independent read-only checks run in parallel; UI evidence exemptions stay scoped per lane.
- **Report location:** `<git common dir>/test-history/receipts/`.
- **Required deeper lanes:** none yet. Add one to `.testing.json` when a boundary needs it.
- **Gaps:** no integration, contract, E2E or mutation lane is configured yet.
