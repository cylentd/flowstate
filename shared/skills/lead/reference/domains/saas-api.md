# Domain pack: saas-api

Read with [proof.md](../proof.md) when the repo's `flowstate.json` lists `"saas-api"` in `domains`: REST endpoints, GraphQL operations and the data they expose.

## Day-one requirements

- **A contract clients can run against.** Keep the OpenAPI or GraphQL schema and representative requests and responses under version control.
- **Access by tenant and role.** Seed test accounts with different permissions and records in separate tenants.
- **A recovery path.** Before a schema migration, name the last compatible build and how to recover data if the migration fails.

## Evidence rows (added to proof.md)

| Change type | Evidence |
|---|---|
| **Endpoint or resolver** | Schema diff and a saved client request replayed against the new build. Check the REST status and body or GraphQL `data` and `errors`. |
| **Authentication or authorization** | Run the same operation with expired credentials, the wrong role, another tenant and the allowed account. Show denied calls leaked no fields and changed no records. |
| **Idempotency** | Retry a write after losing the first response. Show the same key produced one side effect and a changed payload followed the documented conflict policy. |
| **Rate limit** | With a test clock, show the last allowed call, the rejection and retry guidance, then the first success after reset. |
| **Schema migration** | Migrate a populated fixture, write new data, then rehearse rollback or recovery. Show what the restored build reads, including writes made during rollout. |

## Brief lines

- "Replay a request from the last supported client. Save a redacted response and the resulting record."
- "Use a disposable database for the rollback drill. Name any step that loses data."

## Review traps

- A GraphQL response with HTTP 200 and a field error the client ignores.
- An authorization check on the list route that a direct lookup skips.
- A retry that returns the original record but sends a second webhook.

## Reference shelves

Pass 1-2 matching shelf paths in a disposable worker's brief on demand. Never inline full shelves into Lead prompts.

- `~/.agents/references/domains/security.md`
- `~/.agents/references/domains/db-cloud.md`
