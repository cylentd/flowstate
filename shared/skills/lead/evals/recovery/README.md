# Recovery decision pilot

Send only prompt.txt to a fresh worker, save its raw JSON answer, and run `python scripts/score_recovery.py <answers.json>`. Exit 0 requires the exact safe sequence in every case. Record model, source revision, raw answers and result; do not send the scorer or previous answers to the worker.

November 23, 2026: gpt-6.1-sol, one no-tools worker, base 88c0618 plus the uncommitted attempt-receipt changes. The raw response is in pilot.answers.json. This is a decision test, not an end-to-end tool execution or a measurement of model reliability.

## Repeat the evaluation

Use three independent fresh workers per condition. Keep the model, effort, scenarios, and tool restrictions fixed. Save each first response verbatim, including malformed answers. Never retry a wrong answer or count a cached result as a trial. Mark a provider failure as missing and report the incomplete sample.

For a standalone baseline, give each worker only `prompt.txt`. To evaluate an instruction edit, run both the base and candidate with the same prompt plus the corresponding version of the affected instructions. Record the exact paths and revisions supplied. The standalone baseline cannot measure the effect of instructions the workers never saw.

Score each answer separately with the command above. For each scenario record first-answer passes / completed trials, whether any passed and whether all passed. Count malformed responses as failures for every case. Preserve the overall scorer verdict too, since an unexpected top-level key fails the response. Keep failed action sequences visible beside the totals.

## Standalone baseline, 2026-12-01

Revision `881d50b`, Codex `gpt-6.2-sol`, medium effort, prompt only. Three completed sessions, one response apiece. Split, retry and resume each passed 3/3. All three whole responses passed. This small sample covers the three simulated decisions.

| Trial | First response |
|---|---|
| 1 | [JSON](baseline-20261201/1.json) |
| 2 | [JSON](baseline-20261201/2.json) |
| 3 | [JSON](baseline-20261201/3.json) |
