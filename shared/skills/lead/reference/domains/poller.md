# Domain pack: poller

Read with [proof.md](../proof.md) when the repo's `flowstate.json` lists `"poller"` in `domains`: scheduled jobs, scrapers and watchers that call third-party sites or APIs.

## Day-one requirements

- **Recorded fixtures.** Tests run against saved responses, never the live host.
- **One request per host at a time,** with backoff. A 403, 429 or captcha stops that host for at least 15 minutes.
- **A health signal that moves.** The job writes a log line or receipt each run, so a stale log shows a dead job even when the scheduler reports success.

## Evidence rows (added to proof.md)

| Change type | Evidence |
|---|---|
| **New endpoint or parser** | The schema source (OpenAPI, introspection, the browser's real request) or one fetched record's real shape, saved as a fixture before the parser was written. |
| **Failure handling** | A fixture per non-2xx the code handles, and the test showing the response body drives the diagnosis (401/403 auth, 429 volume). |
| **Schedule or job change** | The job's next run time and its first log line after landing, or `Not checked:` with why. |

## Brief lines

- "No exploration against a live host while its production poller runs. Probe one request at a time and cache what you fetched."
- "A key found in a public page or bundle is not ours to use: report it; never wire it in without the user's yes."

## Review traps

- A parse error blamed on rate limits without reading the response status and body.
- A retry loop with no cap or backoff.
- An exit code of 0 taken as success when the job printed no result line.

## Reference shelves

Pass 1-2 matching shelf paths in a disposable worker's brief on demand; never inline full shelves into Lead prompts:

- `~/.agents/references/domains/db-cloud.md`
- `~/.agents/references/domains/security.md`
