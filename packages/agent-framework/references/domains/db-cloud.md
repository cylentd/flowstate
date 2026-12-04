# DB and Cloud library and reference shelf

Verified: 2026-12-03. Start with SQLite in WAL mode for single-node apps (`build-right` keeps storage behind a store adapter so moving to Postgres is one additive module). Provision managed cloud services only when multi-writer concurrency, shared state, or remote availability requires them.

## Databases, migrations, and data access

| Repo | What it is for | Reach for it when |
| --- | --- | --- |
| [WiseLibs/better-sqlite3](https://github.com/WiseLibs/better-sqlite3) | Fast synchronous SQLite driver for Node.js (WAL, transactions) | Single-node Node apps, local state stores, and embedded caches |
| [duckdb/duckdb](https://github.com/duckdb/duckdb) | In-process analytical SQL engine over Parquet, CSV, JSON, SQLite | Fast local analytics, backtests, and aggregations without a warehouse |
| [drizzle-team/drizzle-orm](https://github.com/drizzle-team/drizzle-orm) | SQL-first TypeScript schema, query builder, and migrations | Typed Postgres/SQLite access in TS where you want exact SQL visibility |
| [sqlalchemy/sqlalchemy](https://github.com/sqlalchemy/sqlalchemy) | Python SQL toolkit, connection pooling, and ORM | Typed DB access and transaction management in Python services |
| [sqlalchemy/alembic](https://github.com/sqlalchemy/alembic) | Versioned Python database migrations | Reproducible forward/backward schema migrations with SQLAlchemy |
| [golang-migrate/migrate](https://github.com/golang-migrate/migrate) | Language-agnostic SQL migration CLI | Plain-SQL migration workflows across Postgres, SQLite, or MySQL |
| [valkey-io/valkey](https://github.com/valkey-io/valkey) | Open-source Redis-compatible in-memory store | Shared rate limits, short-TTL caches, or cross-process coordination |

## Cloud, IaC, observability, and agent skills

| Repo | What it is for | Reach for it when |
| --- | --- | --- |
| [supabase/agent-skills](https://github.com/supabase/agent-skills) | `supabase-postgres-best-practices`: indexing, query perf, locking, RLS | Designing or tuning PostgreSQL schemas, queries, and Row-Level Security |
| [microsoft/postgres-skills](https://github.com/microsoft/postgres-skills) | Vendor-agnostic Postgres diagnostics, partitioning, pgvector, Azure patterns | Diagnosing slow queries, bloat, or vector-search schemas |
| [cloudflare/skills](https://github.com/cloudflare/skills) | Official skills for Workers, KV, D1, R2, Durable Objects, Queues | Building edge apps or serverless workflows on Cloudflare |
| [opentofu/opentofu](https://github.com/opentofu/opentofu) | Open-source declarative Infrastructure as Code | Reproducible cloud resources beyond a single dashboard toggle |
| [open-telemetry/opentelemetry-specification](https://github.com/open-telemetry/opentelemetry-specification) | Vendor-neutral traces, metrics, and structured logs | Instrumenting distributed services and external dependency latency |
| [MicrosoftDocs/architecture-center](https://github.com/MicrosoftDocs/architecture-center) | Cloud resilience, caching, messaging, and data-partitioning patterns | Designing multi-service cloud topologies and failure isolation |

## Rules

- **SQLite first, Postgres second:** default to SQLite (`PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON; PRAGMA busy_timeout=5000;`) until concurrent remote writers or managed HA actually demand Postgres.
- **Prove with `EXPLAIN`:** inspect `EXPLAIN (ANALYZE, BUFFERS)` (or `EXPLAIN QUERY PLAN` in SQLite) before adding indexes or rewriting queries.
- **Expand-contract migrations:** never drop or rename a live column in the same deploy that stops reading it; add nullable/new -> backfill -> switch reads -> drop old.
- **Prevent N+1 and unbounded scans:** require explicit limits/keyset pagination on list queries and watch ORM lazy-loading boundaries.
- **Pool and timeout every connection:** configure connect/statement timeouts and pool caps at the `app/` boundary so a slow DB fails fast instead of exhausting sockets.
