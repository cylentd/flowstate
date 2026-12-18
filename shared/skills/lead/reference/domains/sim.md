# Domain pack: sim

Read with [proof.md](../proof.md) when the repo's `flowstate.json` lists `"sim"` in `domains`: simulations, backtests, projections, models scored against outcomes.

## Day-one requirements

- **Seeded runs.** Every random draw goes through a seeded generator, and a run records its seed. Two runs with one seed give the same output.
- **Frozen inputs.** A run names its data snapshot (date, source, hash). A backtest never reads data published after its as-of date.
- **One scorer.** Tests, reports and comparisons call the same scoring function.

## Evidence rows (added to proof.md)

| Change type | Evidence |
|---|---|
| **Model or weight change** | The noise floor first: the old build across at least 5 seeds, or with one extra draw added. Report the new delta, n and its spread or CI next to that floor. A delta inside the floor is no result. |
| **Backtest** | The as-of date, the data window and a leakage check: no feature built from data dated after the prediction. |
| **New data source** | One fetched record's real shape, cached, before the parser; the snapshot hash in the run record. |
| **Threshold or constant** | Where the number came from (fit, source, rule of thumb), in the constant's comment. |

## Brief lines

- "Compare like with like: same data window, same seeds, same scorer."
- "A theory about why the numbers moved is a hypothesis. Measure it before changing code."

## Review traps

- A random draw added in the middle of an existing sequence changes every draw after it. New draws go at the end or get their own generator.
- A report that quotes one run, or a mean with no spread.
- A test that reimplements the scorer instead of calling it.

## Reference shelves

Pass 1-2 matching shelf paths in a disposable worker's brief on demand; never inline full shelves into Lead prompts:

- `~/.agents/references/domains/statistical-models.md`
