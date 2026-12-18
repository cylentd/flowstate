# Architecture ({{name}})

The design as built. It changes in the same branch as the code that changes it. The rules behind it, and the failure each one prevents: `<FLOWSTATE_HOME>/shared/architecture.md`.

## Shape

FILL: the build-right shape (scheduled poller, data pipeline, API client, page rendered from data, notifier, node or browser tool) and the reason it fits.

## Layout

```
core/        pure domain: functions over plain data
adapters/    one module per external thing
app/         use cases and entry points
contracts/   the shapes that cross a boundary
```

Dependencies point inward: `core` imports nothing of ours, `adapters` import `core` and `contracts`, `app` imports all three.

## Components

| Module | Layer | Does | Depends on |
|---|---|---|---|
| FILL: module | core, adapters or app | FILL: one job | FILL: modules |

## Interfaces

Every boundary that data crosses, inside the project or out of it. The contract file is the authority; this table is its index.

| Interface | Direction | Producer | Consumer | Contract | Version | On a bad shape |
|---|---|---|---|---|---|---|
| FILL: name | in or out | FILL: who writes it | FILL: who reads it | `contracts/FILL: file` | 1 | FILL: build fails, row dropped, or run stops |

## State

FILL: the one module that owns state, the file or table it lives in, and who may write it.

## Growth seams

| When this arrives | It goes here |
|---|---|
| A real database | Behind the store adapter |
| Users and auth | At the `app` entry point |
| A second consumer | `contracts/` is already the API |

## Limits

| Limit | Value | Source |
|---|---|---|
| File length | 500 lines | architecture.md, budgets |
| Function length | 60 lines | architecture.md, budgets |
| FILL: a speed or size limit this project must hold | FILL | FILL: where the number came from |

## Open questions

- FILL: a design question not yet decided, or "none".
