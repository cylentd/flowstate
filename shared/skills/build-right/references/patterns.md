# Pick the shape

Long form of SKILL.md section 3. One `##` per shape, six shapes. Each gives the patterns that pay, the boundary they force across the four directories of SKILL.md section 2 (`core/ adapters/ app/ contracts/`), a file list for a minimal instance, the growth path, and the enterprise pattern to refuse for that shape.

Rules are not repeated here. `<FLOWSTATE_HOME>/shared/architecture.md` owns them and is cited by section heading.

Repos are named to make a shape concrete. They were built before any of this existed; they are examples of the shape, not of good structure.

## Scheduled poller

Runs on a timer, checks several hosts, alerts on a change. Shape of `inventory-demo-watch`.

Patterns that pay:

- Adapter per host: each host brings its own auth, block behaviour and parse, so a captcha on one never edits the code of another.
- Strategy per retailer: "in stock" is a different field per site while the poll loop stays one loop.
- Explicit state machine over a versioned state file: `unseen -> seen -> alerted -> cooldown` as named transitions, so a restart resumes instead of re-alerting.
- Observer sink: the poller publishes an event and sinks subscribe, so a second alert channel is a registration.

Boundary: transitions and the price verdict go in `core/` (no clock, no network). Anything that touches a host or the state file goes in `adapters/`. The loop, the schedule and the CLI go in `app/`. The listing row and the state file version go in `contracts/`.

```
core/       transitions.py  verdict.py
adapters/   host_target.py  host_bestbuy.py  sink_discord.py  state_store.py
app/        poll.py
contracts/  listing.py  state_v1.py
tests/      test_transitions.py  fixtures/target_instock.json
```

| Growth | Additive change | Without the seam |
|---|---|---|
| A sixth retailer | One adapter, one strategy | An `if host ==` chain growing inside the loop |
| A second alert channel | One more sink registered | Every alert call site edited |
| State moves to a database | A module behind the state store adapter | Every reader of the JSON file |
| A per-host rate budget | The limiter in the host adapter | A sleep copied into each host |

Do not: no message broker or event bus for one process's alerts. A list of sink callables is the same thing at this size.

## Data pipeline

Fetch, normalise, model, publish, on a schedule. Shape of `sample-api`.

Patterns that pay:

- Stages as `pure(json) -> json`: a stage is a function from one file shape to another and tests on a fixture with no network.
- Repository as the data dir plus a shape check: one module owns paths and reads, so callers ask for a name and never build a path.
- Orchestrator that only sequences: it decides order and isolates each step's failure, and computes nothing itself.
- Named intermediate files: every stage writes its output, so a failed run is inspectable and rerunnable from the middle.

Boundary: stage maths goes in `core/`. Live host clients and the data-dir repository go in `adapters/`. The orchestrator and CLI go in `app/`. Every on-disk file shape goes in `contracts/`.

```
core/       features.py  score.py
adapters/   client_espn.py  client_odds.py  repo_data.py
app/        refresh.py  cli.py
contracts/  rankings_v1.py  roster_v1.py
data/       one file per stage output
tests/      test_score.py  fixtures/rankings_v1.json
```

| Growth | Additive change | Without the seam |
|---|---|---|
| A new source | One client adapter, one contract | A parser inline in whichever stage first needed it |
| A stage gets slow | That stage becomes its own scheduled job, same file contract | Splitting a monolithic run |
| Data dir becomes a table | A second repository implementation | Every stage that opened a path |
| Backfill over history | The same stage over older fixtures | Re-deriving the logic in a notebook |

Do not: no DAG framework (Airflow, Prefect, Dagster) until a stage needs a machine other than this one. A dict of stage functions and a loop is the scheduler at this size.

## API client

One host, read repeatedly, parsed into rows. It is usually a module inside another shape rather than a repo.

Patterns that pay:

- One adapter owns parsing, retry, ETag and backoff: those four change together, so they live together.
- Callers see typed rows: a dataclass or TypedDict crosses the boundary and the raw body does not.
- Fixtures recorded on the first success: the parser's tests never touch the host again, which is also the API hygiene rule in `shared/instructions.md`.
- One client instance holds the host's rate rule: parallel callers cannot burst past it.

Boundary: everything that knows the wire format goes in `adapters/`. The row shape goes in `contracts/`. Anything computed from rows goes in `core/`. Who calls when goes in `app/`.

```
core/       whatever consumes rows
adapters/   client_<host>.py  http.py   # retry, ETag, backoff in one place
app/        the use case that calls the client
contracts/  <host>_row.py
tests/      test_parse.py  fixtures/<host>_200.json  fixtures/<host>_429.json
```

| Growth | Additive change | Without the seam |
|---|---|---|
| The host adds a cache header | ETag handling in `http.py` | A conditional per call site |
| A second host serving the same data | A second adapter, the same row contract | Callers branching on host |
| The host is replaced | A new adapter, delete the old one | Every caller rewritten |
| A response field is renamed | The boundary check fails and names the file | A blank panel found by looking at the page |

Do not: no generated client from an unversioned vendor schema, and no shared HTTP package across repos before the third consumer (see architecture.md, Rule of three).

## Page rendered from data

A page built from files another repo produced. Shape of `worker-app`.

Patterns that pay:

- Pure `render(state)`: the DOM is a function of one state object, so no render function reaches for a global (see architecture.md, State has one home).
- Manifest-driven assembly: an order file declares which parts join and why an order is load-bearing, instead of the order being implied by the file list.
- Shape check at the injection point: the build fails when the view's field is missing (see architecture.md, Contracts fail the build).
- Rendered golden as the regression: a refactor proves no visual change with an empty diff, an intended change regenerates the golden and the diff is the review.

Boundary: state shape and derivations go in `core/`. The data-source reader and the DOM go in `adapters/`. The assembler, the build and the land script go in `app/`. Injected block shapes go in `contracts/`. Markup, style, behaviour, copy and data get their own files (see architecture.md, Five kinds of file, never mixed).

```
core/       state.js  derive.js
adapters/   source_data.py  dom.js
app/        assemble.py  build.py  scripts/land.py
contracts/  injected_v1.py
src/        shell.html  content.json  css/tokens.css  css/*.css  js/*.js
tests/      test_contract.py  golden/render.json
```

| Growth | Additive change | Without the seam |
|---|---|---|
| Static page becomes a served page | A route calls the same `render(state)` | Untangling render from the build script |
| A second surface | One state slice, one view module | Another set of globals |
| The reader picks a theme | Swap the token file (see architecture.md, Tokens or nothing) | A find-and-replace across every hardcoded colour |
| The data source changes shape | The build fails and names the file | A blank panel, discovered by looking at the site |

Do not: no SPA framework or client router for a page whose data the build already holds, and no state library before the state module hits a split trigger (see architecture.md, Budgets, not vibes).

## Notifier

Turns an event into a message and sends it. Usually a module inside a poller or pipeline.

Patterns that pay:

- Formatting separate from transport: `format(event) -> message` is pure, `send(message)` is the only part that needs a network.
- Dry-run mode as a first-class flag: it prints what would be sent and exits 0, which is also how the formatter is tested by hand.
- One message contract: every producer builds the same shape, so a second channel renders the same event without a second formatter per producer.
- Delivery failure is an event, not an exception: a dead webhook logs and the caller continues.

Boundary: formatting goes in `core/`. Transports go in `adapters/`. The decision to notify goes in `app/`. The message shape goes in `contracts/`.

```
core/       format_message.py
adapters/   transport_discord.py  transport_ntfy.py
app/        notify.py            # --dry-run
contracts/  message_v1.py
tests/      test_format.py  golden/messages/
```

| Growth | Additive change | Without the seam |
|---|---|---|
| A second channel | One transport module | A copy of the formatter with different markup |
| Rate limiting or batching | A queue behind the transport | Every call site |
| Per-event-type wording | Message text moves to a keyed content file (see architecture.md, Copy is data) | Strings edited inside the send call |
| Retry on 429 | Backoff inside the transport | A sleep in the caller |

Do not: no broker, no outbox table, no delivery-guarantee machinery for a webhook that alerts one person.

## Node or browser tool

A CLI that drives a real browser to read a site and write a report. Shape of `seat-scout`.

Patterns that pay:

- Adapter per site plus strategy per page flavour: the same split the poller uses, for the same reason.
- Selectors and navigation in one adapter: a site redesign is one file's problem.
- Playwright as the outer test only: unit tests cover the parse and grouping, the browser proves the whole run once.
- Payloads cached to disk keyed by target: a re-run reads the file instead of hitting the host again.

Boundary: grouping, scoring and classification go in `core/`. The browser session, the site endpoints and the disk cache go in `adapters/`. The CLI, the local server and the report build go in `app/`. Payload shapes go in `contracts/`.

```
core/       group.js  classify.js
adapters/   browser.js  site_<name>.js  cache.js
app/        scan.js  serve.js
contracts/  seatmap_v1.js
tests/      unit/test_group.js  fixtures/seatmap.json  e2e/scan.spec.js
```

| Growth | Additive change | Without the seam |
|---|---|---|
| Headless run on a server | A second browser adapter | The scan loop rewritten around a driver |
| A second site | One adapter, one strategy | if-chains through the scan |
| The site redesigns | New selectors in one adapter, fixtures re-recorded | A hunt through the whole repo |
| The tool becomes a service | `app/` gains an HTTP entry point, `core/` untouched | Extracting logic out of a CLI main |

Do not: no page-object framework layered over one site, no Selenium grid, no headless cluster for a tool one person runs.

## Refused by name

The four directories are already the ports-and-adapters idea at this scale. These four go further and start paying only at the thresholds below.

| Pattern | Starts paying at | Costs below that |
|---|---|---|
| Hexagonal by the book | Two live implementations of a port swapped at runtime, or teams that must not read each other's internals | An interface, a factory and a DI registration per module, for one implementation each |
| CQRS | Read and write paths that must scale or deploy separately | Two models of the same data, kept in sync by hand, with no compiler checking it |
| Event sourcing | The audit trail is the product, or state must be rebuilt to any past point | Every read becomes a fold, every schema change becomes a replay migration |
| Microservices | About three teams, or deploy cadences that genuinely differ | Network calls, versioned APIs and a deploy pipeline between two functions that used to import each other |

Refusal in one sentence: "Here it adds machinery and buys no seam the four directories do not already give, so the answer is no."

When one is genuinely reached, the migration is additive: the package boundary becomes a service boundary and `contracts/` is already the API (SKILL.md section 2).
