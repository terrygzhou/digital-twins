## Purpose

Behavior contract for platform logging (EYWA-438). Tenancy in storage
and in the durable audit record already exists (025/v6); this
capability makes the log stream itself one definition — configured
once, machine-readable, bounded — and makes every record attributable
to the tenant, caller and run that produced it. Mirrors
`docs/sdlc/EYWA-438-srs.md` with identical US/FR/AC IDs. Source
draft: `openspec/changes/platform-logging/` (PL-01…PL-30, Q1–Q6
recorded 2027-01-01); implementation landed at `ea31665`/`68f9be0`.

## ADDED Requirements

### Requirement: Logging settings are config-layer knobs (FR-1)
All logging settings SHALL be knobs in the config layer:
`logging.level` (default `INFO`), `logging.format` (default `json`),
`logging.file` (default empty = stderr only), `logging.max_bytes`
(default `10000000`), `logging.backup_count` (default `3`), with
`KB_LOGGING__*` env vars and the standard precedence
(env → `kb.local.yml` → `kb.yml` → defaults). All five SHALL be
documented in the example config, env example and configuration doc.
Traces: PL-01. (US-1)

#### Scenario: Knobs resolve and are documented (US-1 — AC-1.1)
- **WHEN** shipped config, example files and docs are inspected
- **THEN** all five knobs resolve via the config layer with the
  stated defaults and are documented in all three places

#### Scenario: Env change alone changes behaviour (US-1 — AC-1.2)
- **WHEN** `KB_LOGGING__LEVEL=DEBUG` is set with no code change
- **THEN** debug-level events appear that were absent at the default

### Requirement: One configure call from every entry point (FR-2)
A single `configure_logging()` SHALL read only the `logging.*`
knobs, validate level and format fail-fast naming the knob, and be
applied exactly once per process from the CLI, MCP (stdio + HTTP),
web serve and scheduler serve. It SHALL be idempotent and the
configured level SHALL filter, not just tag. Traces: PL-02, PL-03.
(US-1)

#### Scenario: Every entry point applies the same definition (US-1 — AC-2.1)
- **WHEN** the CLI, MCP, web and scheduler entry points start, and an
  invalid level or format is supplied
- **THEN** each applies the same definition once, and the invalid
  value fails fast naming the knob

#### Scenario: Second call duplicates nothing; level filters (US-1 — AC-2.2)
- **WHEN** `configure_logging` is called twice and the level is
  `WARNING`, then `DEBUG`
- **THEN** one line is emitted per event; `info`/`debug` are absent
  at `WARNING` and present at `DEBUG`

### Requirement: JSON by default with a fixed record schema (FR-3)
Default output SHALL be one JSON object per line containing at
least: UTC ISO-8601 timestamp, level, logger, event, `service`
(`digital-twins`) and the context fields `tenant_id`,
`tenant_slug`, `run_id`, `trigger`, `source`, `caller` — present
always, `null` when unbound. `console` format SHALL be an explicit
override only. Traces: PL-04, PL-10. (US-1)

#### Scenario: Default lines parse as JSON with the full schema (US-1 — AC-3.1)
- **WHEN** sampled default output is parsed line by line
- **THEN** every line is one JSON object with timestamp, level,
  logger, event, `service: "digital-twins"` and all context keys
  present (`null` when unbound)

#### Scenario: Console only when explicitly selected (US-1 — AC-3.2)
- **WHEN** no format override is set, and when `console` is set
  explicitly
- **THEN** output is JSON by default on every entry point, and
  human-readable console output only under the explicit override

### Requirement: Optional rotating file sink (FR-4)
If `logging.file` is set, records SHALL go via a rotating file
handler bounded by `logging.max_bytes` / `logging.backup_count`,
creating the parent directory and replacing the stderr handler
(no duplicate lines). With no file set, local development SHALL
write to the terminal (stderr) only. Traces: PL-05, PL-21. (US-1)

#### Scenario: File replaces stderr and rotates bounded (US-1 — AC-4.1)
- **WHEN** `logging.file` is set with small rotation bounds
- **THEN** the parent directory is created, the file never exceeds
  `backup_count + 1` files, and no duplicate stderr lines appear

#### Scenario: Local default stays stderr-only and clean (US-1 — AC-4.2)
- **WHEN** a local run happens with no `logging.file` set
- **THEN** output goes to stderr only and the working tree stays
  clean (no `logs/` or `*.log` files tracked)

### Requirement: Level semantics and stable dotted events (FR-5)
`DEBUG` = dev diagnostics only; `INFO` = lifecycle + successful
operations; `WARNING` = recoverable degradation / fallback used;
`ERROR` = operation failed, caller may retry; `CRITICAL` = startup
or hard dependency unavailable. One logger per module
(`getLogger(__name__)`); no bare `logging.*` sites; no `print()`
in `digital_twins/`. The first argument of every call SHALL be a
stable dotted snake_case `event` name; details go in `extra` or
`%s` arguments. True failures SHALL be promoted from `warning` to
`error`. Traces: PL-06, PL-07, PL-08, PL-09, PL-23. (US-2)

#### Scenario: One logger per module, dotted events only (US-2 — AC-5.1)
- **WHEN** `digital_twins/` is inspected
- **THEN** no bare `logging.*` site or `print()` remains and every
  call site's first argument is a dotted snake_case event name

#### Scenario: Existing warnings classified by level semantics (US-2 — AC-5.2)
- **WHEN** the former 24 `warning` call sites are reviewed against
  the level table
- **THEN** true failures are `error`, genuine fallbacks stay
  `warning`, and per-item chatter is `debug`

### Requirement: Tenant, caller and run context on every record (FR-6)
Context SHALL be bound via context variables at the MCP, web,
scheduler and CLI boundaries and by `run_pipeline` (run_id +
tenant), and injected into every record by a filter. An unknown
tenant binds `tenant_id: null` / `tenant_slug: null` — never a
guessed install. A scheduler tick SHALL log owner caller and
schedule tenant separately from the install channel scope. Context
SHALL be cleared on exit so no binding leaks into the next request.
Traces: PL-11, PL-12, PL-13. (US-2)

#### Scenario: One run shares one run_id and tenant (US-2 — AC-6.1)
- **WHEN** one pipeline run and one request are logged end to end,
  including a worker thread
- **THEN** all their lines share one `run_id` and tenant, the worker
  inherits the context, and the next request does not inherit it

#### Scenario: Unknown tenant is null, scheduler logs owner + tenant (US-2 — AC-6.2)
- **WHEN** a run has no resolved tenant, a `keyva` run is logged,
  and a `keyva`-owned schedule fires
- **THEN** the first binds null/null (never install), the second
  carries the `keyva` slug, and the tick logs owner caller +
  schedule tenant while channel scope stays install

### Requirement: Secrets and payload discipline, summary logging (FR-7)
No tokens, passwords, API keys, query strings, request/response
bodies or tenant chunk/item text SHALL be logged; URLs are paths
only; error strings are truncated. High-volume paths SHALL log
summaries, not one `info` line per item (per-item failures are
`debug` or audit rows). Traces: PL-14, PL-15. (US-2)

#### Scenario: No secret or payload leaks into captured logs (US-2 — AC-7.1)
- **WHEN** a sample run's captured records are inspected
- **THEN** they contain no secret values, query strings or bodies;
  URLs are paths only and error strings are truncated

#### Scenario: High-volume ingest logs summaries (US-2 — AC-7.2)
- **WHEN** a 200-item ingest runs
- **THEN** it does not emit one `info` line per item; per-item
  failures are `debug` or audit rows

### Requirement: One structured HTTP access record per request (FR-8)
Web and MCP-HTTP servers SHALL emit one structured access record
per request (`event: http.request`, method, path only, status,
duration) instead of the previous silent suppression. The scheduler
status server SHALL keep its quiet default. Traces: PL-19. (US-2)

#### Scenario: One request, one http.request line (US-2 — AC-8.1)
- **WHEN** one web or MCP-HTTP request is served
- **THEN** exactly one `http.request` JSON line appears (path only,
  no duplicate text access line)

#### Scenario: Status probes stay silent (US-2 — AC-8.2)
- **WHEN** the scheduler status server serves health probes
- **THEN** no per-request record is emitted

### Requirement: Pipeline audit rows carry the resolved tenant (FR-9)
`run_pipeline` SHALL accept a tenant and thread it through every
audit start/finish/item call, binding it into log context for the
run. MCP, web, scheduler and CLI call sites SHALL pass the resolved
tenant (never a default install unless genuinely install). Audit
retention SHALL be unchanged. Traces: PL-16, PL-17, PL-18. (US-3)

#### Scenario: Non-install run writes non-install audit rows (US-3 — AC-9.1)
- **WHEN** a pipeline run executes with a non-install tenant
- **THEN** its audit run and every audit item carry that tenant

#### Scenario: Call sites pass the resolved tenant (US-3 — AC-9.2)
- **WHEN** MCP, web, scheduler and CLI runs execute
- **THEN** each passes its resolved tenant to the pipeline and
  audit retention is unchanged by tenant lifecycle events

### Requirement: Schedules carry their tenant (FR-10)
An additive migration (user_version 8 → 9) SHALL add a schedule
tenant, backfilling each schedule from its owner's account
(Keycloak-mirrored row preferred, else lowest tenant id,
unresolved → install). Schedule creation SHALL stamp the creator
account's tenant; scheduler fires SHALL use the stored value with
no runtime lookup. Traces: PL-30. (US-3)

#### Scenario: Pre-v9 database migrates with owner tenants (US-3 — AC-10.1)
- **WHEN** a user_version-8 database is migrated
- **THEN** all schedules are preserved, each stamped with its
  owner's tenant by the stated preference rule

#### Scenario: New schedule stamps and fires with its tenant (US-3 — AC-10.2)
- **WHEN** a schedule is created for a `keyva` account and fires
- **THEN** creation stores `keyva` and the fire uses the stored
  tenant with no runtime lookup

### Requirement: Audit visibility from role and account tenant (FR-11)
Visibility SHALL be resolved from `(role, accounts.tenant_id)`, not
role alone: an install admin sees all tenants with `?tenant=N`
narrowing (invalid → 400); a tenant admin sees only their own
tenant (`?tenant` ignored, not an error); non-admins get 403.
Queries SHALL filter by tenant in SQL, never fetch-all-then-
post-filter, and never key on `scheduled_by` alone. Traces: PL-25,
PL-26. (US-3)

#### Scenario: Install vs tenant admin see different rows (US-3 — AC-11.1)
- **WHEN** a `keyva` admin requests with `?tenant=<install>`, an
  install admin requests with `?tenant=<keyva>`, and a non-admin
  requests
- **THEN** the `keyva` admin sees only `keyva` rows, the install
  admin only `keyva` rows, and the non-admin gets 403

#### Scenario: SQL filters by tenant, never by scheduled_by (US-3 — AC-11.2)
- **WHEN** the audit query for a tenant is inspected and run with
  newer rows from another tenant present
- **THEN** the SQL filters `WHERE tenant_id = ?` and returns zero
  rows from any other tenant

### Requirement: Stream is operator-only; context is labelling (FR-12)
There SHALL be no per-tenant stream-log endpoint; tenants read
history from the audit API and the raw stream stays operator-only.
Context labels a record but authorises nothing — visibility is
always resolved from auth at the handler. When an install admin
views another tenant's audit, exactly one `audit.cross_tenant_view`
record SHALL be emitted naming caller and target tenant. Traces:
PL-27, PL-28, PL-29. (US-3)

#### Scenario: No per-tenant stream route exists (US-3 — AC-12.1)
- **WHEN** web routes are inspected and a non-install caller asks
  for log history
- **THEN** no route returns raw log lines to them; history comes
  from the audit API

#### Scenario: Cross-tenant view is logged once (US-3 — AC-12.2)
- **WHEN** an install admin requests another tenant's audit
- **THEN** exactly one `audit.cross_tenant_view` line names the
  caller and the target tenant

### Requirement: Docker log storage is bounded (FR-13)
The app service SHALL use the Docker `json-file` driver with
`max-size: 20m`, `max-file: 5` (100 MiB), and the redeploy script
SHALL pass the equivalent `--log-opt` flags to its container.
Infra services keep their image defaults. Traces: PL-20. (US-4)

#### Scenario: Compose and redeploy show the bounds (US-4 — AC-13.1)
- **WHEN** `docker compose config` is rendered and the redeploy
  script is inspected
- **THEN** the app service shows `max-size: 20m` / `max-file: 5`
  and the script passes `--log-opt max-size=20m --log-opt max-file=5`

#### Scenario: App logs cannot grow unbounded (US-4 — AC-13.2)
- **WHEN** the app container runs long enough to exceed 20 MiB
- **THEN** rotation keeps at most 5 files (100 MiB), while Qdrant
  and Neo4j keep their image defaults

### Requirement: Logging controls are documented (FR-14)
The configuration doc and README SHALL document the knobs, level
table and watch commands (container logs, debug-level example), so
an operator can find level/format/sink controls without reading
source. Traces: PL-24. (US-4)

#### Scenario: Docs carry knobs, level table and watch commands (US-4 — AC-14.1)
- **WHEN** the configuration doc and README are inspected
- **THEN** level/format/sink controls, the level table and watch
  commands (including a debug-level example) are all present

#### Scenario: Operator finds controls without source (US-4 — AC-14.2)
- **WHEN** a new operator is given only the docs and asked to
  enable debug logging for one run
- **THEN** they can do it from the documented knob and example

### Requirement: Logging behaviour is tested on parsed JSON (FR-15)
Tests SHALL assert on parsed JSON, not string matching, covering:
level filtering, context propagation (request → downstream service
log and pipeline worker thread), `configure_logging` idempotency,
`run_pipeline` tenant threading, and MCP stdio purity (nothing but
JSON-RPC on stdout). The standing portability and knob-documentation
guards SHALL stay green. Traces: PL-22. (US-5)

#### Scenario: Parsed-JSON tests cover the behaviour (US-5 — AC-15.1)
- **WHEN** the logging test suite runs
- **THEN** level filtering, context propagation (including worker
  threads), idempotency, tenant threading and stdio purity are
  asserted on parsed records

#### Scenario: Standing guards and full suite pass (US-5 — AC-15.2)
- **WHEN** the full test suite runs
- **THEN** the portability (T006) and knob-docs (T027) guards and
  all existing logging-related tests pass with the new coverage
