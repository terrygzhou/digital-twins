# Change: Platform Logging — one definition for every tenant

## Why

`digital-twins` is multi-tenant (025): one container, one SQLite state DB,
one Qdrant/Neo4j per tenant — but logging is still the single-tenant
starting point. There is no `basicConfig`/handler/format/level anywhere,
no `logging.*` knob, no file, no rotation, and no Docker `logging:` driver.
Python's implicit default applies: root `WARNING` to stderr, so the 7
`info` and 6 `debug` call sites are silently dropped in production, and
the 38 existing call sites split inconsistently between module loggers
and bare `logging.*`.

Worse for tenancy: the stream carries **no tenant, caller, or run_id at
all**. The durable record (`audit_runs`/`audit_items`) was made
tenant-aware in v6, but `run_pipeline` has no `tenant_id` parameter, so
every audit row defaults to the install tenant (1) — the tenant filter
on `GET /api/audit/recent` only ever returns install rows.

`keyva-ontology` just defined its own logging requirement
(`docs/06-specs/keyva-webapp/LOGGING-REQUIREMENT.md`, LOG-01…LOG-21) for
`keyva-webapp` alone, noting a future `digital-twins` change "belongs in
that repo's own `openspec/changes/`". This is that change: the general
rules live once, here, so `keyva`, `personal-kb`, and future tenants
inherit them and only add tenant-specific overrides.

## What changes

1. **One configuration definition** — `logging.level` / `logging.format` /
   `logging.file` / `logging.max_bytes` / `logging.backup_count` knobs in
   the `KNOBS` registry (`KB_LOGGING__*` env vars, standard precedence:
   env → `kb.local.yml` → `kb.yml` → defaults), applied by a single
   idempotent `configure_logging()` in `digital_twins/log_setup.py`
   called from every entry point (CLI group, `python -m digital_twins.mcp`,
   web serve, scheduler serve). Stdlib only — no structlog dependency;
   JSON rendering is a `logging.Formatter`.
2. **Levels that filter, one handler on the root logger** — default
   `INFO`, JSON to stderr (stdout stays free for the MCP stdio protocol
   and `click.echo` user output), optional `RotatingFileHandler` when
   `logging.file` is set. The orphaned stdlib `getLogger(__name__)` sites
   and bare `logging.*` sites share the one destination and level.
3. **Tenant/run context on every record** — `contextvars` bound at the
   four boundaries (MCP auth, web auth, scheduler tick, CLI `--as`) and
   by `run_pipeline` (run_id + tenant); a filter injects
   `tenant_id`/`tenant_slug`/`run_id`/`trigger`/`source`/`caller` into
   every line. One shared stream, filtered downstream — no per-tenant
   handlers or files.
4. **Tenant-correct audit rows** — `run_pipeline(..., tenant_id=...)`
   threaded through `start_audit_run` / `finish_audit_run` /
   `record_audit_item`; call sites pass the resolved tenant (MCP
   `caller_tenant_id`, web account tenant, scheduler `schedules.tenant_id`
   (new `apply_v9`, set at schedule creation), CLI `--as` lookup).
   Scheduler ticks log owner *and* tenant (channel scope still resolves
   as install — say so, don't pretend).
5. **Cross-tenant access control** — audit visibility resolved from
   `(role, accounts.tenant_id)`, not role alone: install admin sees
   all tenants (with `?tenant=N` narrowing); a tenant admin or account
   sees only their own tenant's rows, filtered in SQL. The raw stream
   stays operator-only; tenants read history from the audit API.
6. **Bounded sinks** — Docker `logging:` driver (`json-file`,
   `max-size: 20m`, `max-file: 5`) on the app service in
   `docker-compose.yml`, `--log-opt` equivalents in `scripts/redeploy.sh`.

Full requirements: `specs/logging/spec.md` (PL-01…PL-30). Decisions
Q1–Q6 recorded 2027-01-01 in the spec §6 (default `INFO`, JSON
everywhere, file knob opt-in only, `schedules.tenant_id` via `apply_v9`,
`20m × 5`, global level only).

## Non-goals

- No log aggregator (Loki/ELK) and no new log table in v1 — the stream
  plus `audit_runs`/`audit_items` remain the stores.
- No per-tenant verbosity, handlers, or files (install-global level,
  T4 precedent). Per-tenant overrides only if a real need shows up.
- No change to `keyva-webapp`'s structlog setup, Qdrant, or Neo4j
  logging. Keyva keeps its own requirement for its own service.
- `click.echo` user output and the `print()` stragglers stay as they are
  until Phase 3 (except the two source `print()`s migrate to loggers).
- Audit retention/pruning is a separate change — `audit_runs` rows are
  the durable record and are retained (NFR-15 additive-only).

## Impact

- Affected code: new `digital_twins/log_setup.py`; entry points in
  `cli.py`, `mcp/__main__.py`, `web/app.py`, `scheduler/loop.py`;
  `ingest/pipeline.py` (tenant param + context binding); `state/models.py`
  (`apply_v9`: `schedules.tenant_id`, user_version 8 → 9);
  `config/{knobs,schema}.py`,
  `config.example.yml`, `.env.example`, `docs/configuration.md`;
  `docker-compose.yml`, `scripts/redeploy.sh`.
- No new dependencies. No API response changes. No schema migration
  beyond the additive `apply_v9`.
- Standing guards stay green: `tests/integration/test_portability.py`
  (T006) and `tests/unit/test_knob_docs.py` (T027).
