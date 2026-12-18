# Claude models, prices and trials (October 2026)

Purpose: which Claude model costs what, and what Owner's own trials showed about tiers.

Last verified: 2026-10-07 (source: claude-api skill `shared/models.md`, cache dated 2026-10-06). Prices go stale fast; re-check before quoting.

## Lineup

Per million tokens, input / output, prompts up to 100K tokens. All models: 1M context, 128K output.

| Model | In | Out |
| --- | --- | --- |
| Fable 5.1 (most capable widely released) | $10 | $50 |
| Opus 5.5 | $4 | $20 |
| Sonnet 5.5 | $2 | $10 |
| Haiku 5.5 | $0.10 | $0.50 |

- Agent roles name family aliases, so they track the newest version.
- `modelSettings` effort entries name exact versions and need a new line per release.
- That file has no benchmark numbers.

## Trials (2026-10-07, all small n)

| Trial | Result |
| --- | --- |
| Haiku 5.5 on worker-app fixes (n=2) | Both correct and in scope; one stray whitespace edit. Not enough to move builder work off Sonnet. |
| Builder, 4 past bug fixes with hidden tests | Haiku 5.5 tied Sonnet 5.5 (3 pass + 1 partial each, same miss); Haiku faster on all 4. |
| Reviewer, 5 known-bug commits, blind | Opus 5.5 caught 4 of 7 defects, Fable 5.1 caught 3 of 7. Fable not worth 2.5x for reviews. |
| Design, 2 worker-app UI tasks, Owner blind | Fable beat Sonnet both times. Shipped Opus version won 1, Fable won 1. Opus versions had Owner's storyboard loop, so conditions were not equal. |
