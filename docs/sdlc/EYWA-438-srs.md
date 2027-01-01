# EYWA-438 — SRS: Platform Logging

**Phase:** A (Specify + Plan) · **Status:** Draft, awaiting Terry's approval
**Sources (read only):** issue EYWA-438 description (Terry Zhou,
2026-12-31 — "Review and assess the openspec artefacts of logging.
if no issues, proceed with implementation."); prior run comment
2027-01-01 (review + implementation, commits `ea31665`, `68f9be0`);
`openspec/changes/platform-logging/proposal.md` and
`specs/logging/spec.md` (PL-01…PL-30, decisions Q1–Q6 recorded
2027-01-01, marked IMPLEMENTED); `openspec/changes/ingest-error-logging/`
(proposal + tasks, already implemented); `openspec/config.yaml`;
`AGENTS.md` (025 multi-tenant shipped in 1.0.0, config precedence,
NFR-13 no host paths, standing guards T006/T027); the shipped code
itself — `digital_twins/log_setup.py`, `digital_twins/config/knobs.py`,
`digital_twins/state/migrations.py`, `tests/unit/test_log_setup.py`
(verified at HEAD `68f9be0`).
**OpenSpec source:** `openspec/changes/eywa-438-platform-logging/`
(`proposal.md` + `specs/logging/spec.md`) — same US/FR/AC IDs.
The `openspec` CLI is not installed in this runtime, so the change
was hand-authored in the standard layout; `openspec validate` is
run in Phase B (or whenever the CLI is available). No change dir
was re-opened: `platform-logging` stays the implementation record.
**Scope of this revision:** the implementation landed ahead of the
formal SRS. This SRS therefore **formalises and locks** the
contract it built — it does not re-specify or re-open Q1–Q6, and it
introduces no architecture detail (handlers, formatters, migration
mechanics are Phase B, describing the shipped seams). Every PL
requirement traces to exactly one FR; the PL→FR map is in §3.

## 1. Purpose, scope, stakeholders

**Purpose.** `digital-twins` is multi-tenant (025): one container,
one SQLite state DB, one Qdrant/Neo4j per tenant. Its logging was
still the single-tenant starting point — no configuration, no
`logging.*` knob, no file, no rotation, no Docker log bound, root
`WARNING` by Python default — and the stream carried no tenant,
caller or run_id. This SRS specifies how `digital-twins` logs are
**created, levelled, formatted and stored**, so any request,
schedule fire or failure can be found and filtered from one stream,
in Docker, under a process supervisor and in local development —
and attributed to the **tenant, caller and run** that produced it,
with the durable audit record carrying the real tenant.

**Scope at a glance.** 5 user stories (4 Must, 1 Should), 15
functional requirements (12 Must, 3 Should), 30 acceptance criteria
(AC-1.1…AC-15.2, two per FR). Technology-agnostic at requirement
level: the standard-library logging facility, the config layer and
the Docker log driver are named only because the reporter and the
prior draft named them; handler/formatter/migration mechanics are
Phase B.

**Stakeholders.** Terry (owner, sole approval gate); the install
operator (runs Docker / `redeploy.sh`, watches the stream); tenant
admins and tenant users (`personal-kb`, `keyva`) who read audit
history; MCP-capable agents calling the KB; the scheduler; the
developer verifying logging behaviour in tests.

## 2. User stories

### US-1: Operator configures logging once

**Story:** As the install operator, I want one logging definition —
level, format, destination and rotation — applied from every entry
point so that I can raise verbosity for one debug run or bound a
container's logs without editing code or hunting per-module setup.

**Priority:** Must

**Independent test:** With `KB_LOGGING__LEVEL=DEBUG` set and no code
change, debug events appear; with `WARNING`, info/debug are absent;
calling the configuration step twice emits one line per event.

**Functional requirements:** FR-1 (US-1), FR-2 (US-1), FR-3 (US-1),
FR-4 (US-1)

**Acceptance scenarios**

1. **Scenario:** Knobs resolve and are documented
   - Given shipped config, example files and docs
   - When inspected
   - Then all five logging knobs resolve via the config layer with
     the stated defaults and are documented in all three places

2. **Scenario:** Entry points share one definition, level filters
   - Given the CLI, MCP, web and scheduler entry points, and an
     invalid level or format
   - When they start
   - Then each applies the same definition once, invalid values
     fail fast naming the knob, and a second configuration call
     duplicates nothing

**Acceptance criteria:** AC-1.1, AC-1.2, AC-2.1, AC-2.2, AC-3.1,
AC-3.2, AC-4.1, AC-4.2

---

### US-2: Operator finds and filters one attributable stream

**Story:** As the install operator, I want every log line to be
machine-readable, carry a stable event name, and be attributable to
a tenant, caller and run — with no secrets or payloads — so that I
can find "what failed, for whom, in which run" from one stream
instead of guessing from free-form messages.

**Priority:** Must

**Independent test:** A non-install run's lines share one `run_id`
and tenant, parse as JSON with all context fields present, and a
captured sample contains no secret values; one HTTP request emits
exactly one `http.request` record.

**Functional requirements:** FR-5 (US-2), FR-6 (US-2), FR-7 (US-2),
FR-8 (US-2)

**Acceptance scenarios**

1. **Scenario:** One run shares one run_id and tenant
   - Given one pipeline run (including a worker thread) and one
     request
   - When they are logged end to end
   - Then all their lines share one `run_id` and tenant, the worker
     inherits the context, and the next request does not inherit it

2. **Scenario:** Unknown tenant is null, scheduler logs owner + tenant
   - Given a run with no resolved tenant, a `keyva` run, and a
     `keyva`-owned schedule firing
   - When they are logged
   - Then the first binds null/null (never install), the second
     carries the `keyva` slug, and the tick logs owner caller +
     schedule tenant while channel scope stays install

3. **Scenario:** One request, one access record
   - Given one web or MCP-HTTP request
   - When it is served
   - Then exactly one `http.request` JSON line appears (path only)

**Acceptance criteria:** AC-5.1, AC-5.2, AC-6.1, AC-6.2, AC-7.1,
AC-7.2, AC-8.1, AC-8.2

---

### US-3: A tenant sees their own audit history only

**Story:** As a `keyva` tenant admin, I want my audit history to show
only `keyva` runs — and an install admin to see all tenants, with
cross-tenant views recorded — so that tenant boundaries hold in the
durable record, not just in storage.

**Priority:** Must

**Independent test:** A `keyva` admin requesting `?tenant=<install>`
still sees only `keyva` rows; a non-install pipeline run writes
audit rows with that tenant; a `keyva` schedule fires as `keyva`.

**Functional requirements:** FR-9 (US-3), FR-10 (US-3), FR-11 (US-3),
FR-12 (US-3)

**Acceptance scenarios**

1. **Scenario:** Non-install run writes non-install audit rows
   - Given a pipeline run executing with a non-install tenant
   - When it completes
   - Then its audit run and every audit item carry that tenant

2. **Scenario:** Install vs tenant admin see different rows
   - Given a `keyva` admin requesting `?tenant=<install>`, an
     install admin requesting `?tenant=<keyva>`, and a non-admin
   - When the audit history is requested
   - Then the `keyva` admin sees only `keyva` rows, the install
     admin only `keyva` rows, and the non-admin gets 403

3. **Scenario:** Cross-tenant view is logged once
   - Given an install admin requesting another tenant's audit
   - When the history is served
   - Then exactly one `audit.cross_tenant_view` line names the
     caller and the target tenant

**Acceptance criteria:** AC-9.1, AC-9.2, AC-10.1, AC-10.2, AC-11.1,
AC-11.2, AC-12.1, AC-12.2

---

### US-4: Operator deploys with bounded, documented logs

**Story:** As the install operator, I want container logs bounded
and the level/format/sink controls documented with watch commands,
so that a long-running deployment cannot grow without bound and I
do not need to read source to turn on debug logging.

**Priority:** Should

**Independent test:** `docker compose config` shows the app service
with `max-size: 20m` / `max-file: 5`; the README/configuration doc
let a new operator enable debug logging from the docs alone.

**Functional requirements:** FR-13 (US-4), FR-14 (US-4)

**Acceptance scenarios**

1. **Scenario:** Compose and redeploy show the bounds
   - Given `docker compose config` and the redeploy script
   - When rendered / inspected
   - Then the app service shows `max-size: 20m` / `max-file: 5` and
     the script passes the equivalent `--log-opt` flags

2. **Scenario:** Operator finds controls without source
   - Given a new operator with only the docs
   - When asked to enable debug logging for one run
   - Then they can do it from the documented knob and example

**Acceptance criteria:** AC-13.1, AC-13.2, AC-14.1, AC-14.2

---

### US-5: Developer verifies logging behaviour on parsed records

**Story:** As a developer, I want logging behaviour asserted on
parsed records — not string matching — covering level filtering,
context propagation, idempotency, tenant threading and stdio
purity, so that a logging change cannot silently break the
standing guards or the MCP protocol.

**Priority:** Should

**Independent test:** The logging test suite asserts level
filtering, context propagation (including a worker thread),
idempotency, tenant threading and stdio purity on parsed records,
and the full suite passes.

**Functional requirements:** FR-15 (US-5)

**Acceptance scenarios**

1. **Scenario:** Parsed-JSON tests cover the behaviour
   - Given the logging test suite
   - When it runs
   - Then level filtering, context propagation (including worker
     threads), idempotency, tenant threading and stdio purity are
     asserted on parsed records

2. **Scenario:** Standing guards and full suite pass
   - Given the full test suite
   - When it runs
   - Then the portability (T006) and knob-docs (T027) guards and
     all existing logging-related tests pass with the new coverage

**Acceptance criteria:** AC-15.1, AC-15.2

---

### Traceability: US → FR → AC

| US | Story | FRs | ACs |
|---|---|---|---|
| US-1 | Operator configures logging once | FR-1, FR-2, FR-3, FR-4 | AC-1.1, AC-1.2, AC-2.1, AC-2.2, AC-3.1, AC-3.2, AC-4.1, AC-4.2 |
| US-2 | Operator finds and filters one attributable stream | FR-5, FR-6, FR-7, FR-8 | AC-5.1, AC-5.2, AC-6.1, AC-6.2, AC-7.1, AC-7.2, AC-8.1, AC-8.2 |
| US-3 | A tenant sees their own audit history only | FR-9, FR-10, FR-11, FR-12 | AC-9.1, AC-9.2, AC-10.1, AC-10.2, AC-11.1, AC-11.2, AC-12.1, AC-12.2 |
| US-4 | Operator deploys with bounded, documented logs | FR-13, FR-14 | AC-13.1, AC-13.2, AC-14.1, AC-14.2 |
| US-5 | Developer verifies logging behaviour on parsed records | FR-15 | AC-15.1, AC-15.2 |

Every FR appears under at least one US; every US has at least one
FR. Every FR has acceptance criteria in §4. PL→FR map: FR-1 = PL-01;
FR-2 = PL-02, PL-03; FR-3 = PL-04, PL-10; FR-4 = PL-05, PL-21;
FR-5 = PL-06, PL-07, PL-08, PL-09, PL-23; FR-6 = PL-11, PL-12,
PL-13; FR-7 = PL-14, PL-15; FR-8 = PL-19; FR-9 = PL-16, PL-17,
PL-18; FR-10 = PL-30; FR-11 = PL-25, PL-26; FR-12 = PL-27, PL-28,
PL-29; FR-13 = PL-20; FR-14 = PL-24; FR-15 = PL-22. All 30 PL
requirements are covered exactly once.

## 3. Functional requirements

All requirements are verifiable against §4. MoSCoW: **M**ust /
**S**hould. "Tenant" means a row in the shipped tenant registry
(025); "install" is tenant 1. Decisions Q1–Q6 from the
`platform-logging` spec §6 are carried in the FRs below and are
not re-opened unless Terry says so.

- **FR-1 (logging knobs) — Must.** All logging settings live in the
  config layer (environment → local config file → shipped
  defaults, `KB_` prefix): `logging.level` (default `INFO`),
  `logging.format` (default `json`), `logging.file` (default empty
  = stderr only), `logging.max_bytes` (default `10000000`),
  `logging.backup_count` (default `3`). All five are documented in
  the example config, env example and configuration doc.
  *(PL-01; US-1)*
- **FR-2 (one configure step, level filters) — Must.** A single
  configure step reads only the `logging.*` knobs, validates level
  and format fail-fast naming the knob, and is applied exactly once
  per process from every entry point: CLI, MCP (stdio + HTTP), web
  serve and scheduler serve. It is idempotent — a second call
  replaces its own handlers, never duplicates them — and the
  configured level filters records, not just tags them.
  *(PL-02, PL-03; US-1)*
- **FR-3 (JSON default, fixed record schema) — Must.** Default
  output is one JSON object per line containing at least: UTC
  ISO-8601 timestamp, level, logger, event, `service`
  (`digital-twins`) and the context fields `tenant_id`,
  `tenant_slug`, `run_id`, `trigger`, `source`, `caller` — present
  always, `null` when unbound. `console` format is an explicit
  debugging override only, never a deployment default.
  *(PL-04, PL-10; US-1)*
- **FR-4 (optional rotating file sink) — Should.** If
  `logging.file` is set, records go via a rotating file handler
  bounded by `logging.max_bytes` / `logging.backup_count`,
  creating the parent directory and replacing the stderr handler
  (no duplicate lines). With no file set, local development writes
  to the terminal (stderr) only and the working tree stays clean.
  *(PL-05, PL-21; US-1)*
- **FR-5 (level semantics and stable dotted events) — Must.**
  Level semantics: `DEBUG` = dev diagnostics only; `INFO` =
  lifecycle + successful operations; `WARNING` = recoverable
  degradation / fallback used; `ERROR` = operation failed, caller
  may retry; `CRITICAL` = startup or hard dependency unavailable.
  One logger per module; no bare `logging.*` sites; no `print()` in
  `digital_twins/`. The first argument of every call is a stable
  dotted snake_case `event` name; details go in `extra` or `%s`
  arguments, never interpolated into the string. Former `warning`
  call sites are audited once: true failures promoted to `error`,
  genuine fallbacks kept as `warning`, per-item chatter demoted to
  `debug`. *(PL-06, PL-07, PL-08, PL-09, PL-23; US-2)*
- **FR-6 (tenant/caller/run context) — Must.** Context is bound
  via context variables at the MCP, web, scheduler and CLI
  boundaries and by `run_pipeline` (run_id + tenant), and injected
  into every record. An unknown tenant binds `tenant_id: null` and
  `tenant_slug: null` — never a guessed install. A scheduler tick
  logs owner caller and schedule tenant separately from the
  install channel scope. Context is cleared on exit so no binding
  leaks into the next request. *(PL-11, PL-12, PL-13; US-2)*
- **FR-7 (secrecy and volume discipline) — Must.** No tokens,
  passwords, API keys, query strings, request/response bodies or
  tenant chunk/item text are logged; URLs are paths only; error
  strings are truncated. High-volume paths log summaries, not one
  `info` line per item — per-item failures are `debug` or audit
  rows. *(PL-14, PL-15; US-2)*
- **FR-8 (one HTTP access record per request) — Should.** Web and
  MCP-HTTP servers emit one structured access record per request
  (`event: http.request`, method, path only, status, duration)
  instead of the previous silent suppression. The scheduler status
  server keeps its quiet default. *(PL-19; US-2)*
- **FR-9 (tenant-correct audit rows) — Must.** `run_pipeline`
  accepts a tenant and threads it through every audit
  start/finish/item call, binding it into log context for the run.
  MCP, web, scheduler and CLI call sites pass the resolved tenant;
  the install default remains only for callers genuinely running
  as install. Audit retention is unchanged by this change (rows
  retained; deleting a tenant keeps its audit rows).
  *(PL-16, PL-17, PL-18; US-3)*
- **FR-10 (schedules carry their tenant) — Must.** An additive
  migration (user_version 8 → 9) adds a schedule tenant,
  backfilling each schedule from its owner's account
  (Keycloak-mirrored row preferred, else lowest tenant id,
  unresolved → install). Schedule creation stamps the creator
  account's tenant; scheduler fires use the stored value with no
  runtime lookup. *(PL-30; US-3)*
- **FR-11 (audit visibility from role and account tenant) — Must.**
  Visibility is resolved from `(role, accounts.tenant_id)`, never
  from role alone: an install admin sees all tenants, with
  `?tenant=N` narrowing (invalid → 400); a tenant admin sees only
  their own tenant, `?tenant` ignored (not an error, not a
  widening); non-admins keep the 403. Every audit query filters by
  tenant in SQL — never fetch-all-then-post-filter, never keyed on
  `scheduled_by` alone. *(PL-25, PL-26; US-3)*
- **FR-12 (stream operator-only; context is labelling) — Must.**
  The raw stream is operator-only: no per-tenant stream-log
  endpoint; tenants read history from the audit API. Context
  labels a record but authorises nothing — visibility is always
  resolved from auth at the handler. When an install admin views
  another tenant's audit, exactly one `audit.cross_tenant_view`
  record is emitted naming caller and target tenant.
  *(PL-27, PL-28, PL-29; US-3)*
- **FR-13 (bounded Docker storage) — Must.** The app service uses
  the Docker `json-file` driver with `max-size: 20m`, `max-file: 5`
  (100 MiB), and the redeploy script passes the equivalent
  `--log-opt` flags to its container. Infra services (Qdrant,
  Neo4j) keep their image defaults. *(PL-20; US-4)*
- **FR-14 (documentation) — Should.** The configuration doc and
  README document the knobs, the level table and watch commands
  (container logs, debug-level example), so a new operator can find
  level/format/sink controls without reading source.
  *(PL-24; US-4)*
- **FR-15 (tests on parsed records) — Must.** Tests assert on
  parsed JSON, not string matching: level filtering, context
  propagation (request → downstream service log; pipeline worker
  thread), configure-step idempotency, `run_pipeline` tenant
  threading, and stdio purity (MCP stdio writes nothing but
  JSON-RPC to stdout). The standing portability (T006) and
  knob-documentation (T027) guards stay green.
  *(PL-22; US-5)*

## 4. Acceptance criteria

Each AC is testable; verification method is **test** (automated),
**demo** (walked through live) or **inspection** (read / config /
grep review). AC-x.y verifies FR-x.

**FR-1**
- **AC-1.1** — All five logging knobs resolve via the config layer
  with the stated defaults and are documented in the example
  config, env example and configuration doc. *(test)*
- **AC-1.2** — Setting `KB_LOGGING__LEVEL=DEBUG` changes behaviour
  with no code change. *(test)*

**FR-2**
- **AC-2.1** — Every entry point (CLI, MCP, web, scheduler serve)
  applies the same definition once per process; an invalid level
  or format fails fast naming the knob. *(test)*
- **AC-2.2** — Configuring twice emits one line per event; with
  `WARNING`, `info`/`debug` events are absent, with `DEBUG` they
  appear. *(test)*

**FR-3**
- **AC-3.1** — Sampled default output parses as one JSON object
  per line with timestamp, level, logger, event, `service`
  `digital-twins` and all context keys present (`null` when
  unbound). *(test)*
- **AC-3.2** — Default output is JSON on every entry point and
  deployment; `console` output is human-readable only when
  explicitly selected. *(test)*

**FR-4**
- **AC-4.1** — With a file set, the parent directory is created,
  the file never exceeds `backup_count + 1` files, and no
  duplicate stderr lines appear. *(test)*
- **AC-4.2** — With no file set, a local run writes to stderr
  only and leaves the working tree clean. *(inspection)*

**FR-5**
- **AC-5.1** — `grep` over `digital_twins/` returns no bare
  `logging.*` site and no `print()`; every call site's first
  argument is a dotted snake_case event name. *(inspection)*
- **AC-5.2** — The former 24 `warning` sites classify against the
  level table: true failures are `error`, genuine fallbacks stay
  `warning`, per-item chatter is `debug`. *(inspection)*

**FR-6**
- **AC-6.1** — One run's lines share one `run_id` and tenant,
  including a worker thread; the next request does not inherit
  the binding. *(test)*
- **AC-6.2** — An unbound tenant binds null/null (never install);
  a `keyva` run carries `tenant_slug: "keyva"`; a schedule fire
  logs owner caller + schedule tenant while channel scope stays
  install. *(test)*

**FR-7**
- **AC-7.1** — A sample run's captured records contain no secret
  values, query strings or bodies; URLs are paths only and error
  strings are truncated. *(test)*
- **AC-7.2** — A 200-item ingest does not emit one `info` line per
  item; per-item failures are `debug` or audit rows. *(inspection)*

**FR-8**
- **AC-8.1** — One web/MCP-HTTP request emits exactly one
  `http.request` JSON line (method, path only, status, duration),
  with no duplicate text access line. *(test)*
- **AC-8.2** — Scheduler status probes emit no per-request record.
  *(test)*

**FR-9**
- **AC-9.1** — A run with a non-install tenant writes an audit run
  and matching audit items with that tenant. *(test)*
- **AC-9.2** — MCP, web, scheduler and CLI call sites pass the
  resolved tenant (not the install default); audit rows survive
  tenant suspend/delete. *(test)*

**FR-10**
- **AC-10.1** — Migrating a user_version-8 database preserves all
  schedules and stamps owner tenants by the stated preference
  rule. *(test)*
- **AC-10.2** — A new schedule for a `keyva` account stores
  `keyva` at creation and fires with it, with no runtime lookup.
  *(test)*

**FR-11**
- **AC-11.1** — A `keyva` admin sees only `keyva` rows even with
  `?tenant=<install>`; an install admin with `?tenant=<keyva>`
  sees only `keyva` rows; a non-admin gets 403. *(test)*
- **AC-11.2** — The audit SQL filters `WHERE tenant_id = ?` for
  non-install callers; a tenant query returns zero rows from any
  other tenant. *(inspection)*

**FR-12**
- **AC-12.1** — No route returns raw log lines to a non-install
  caller; the container/journal stream is the only full-stream
  surface. *(inspection)*
- **AC-12.2** — An install admin requesting another tenant's audit
  leaves exactly one `audit.cross_tenant_view` line naming caller
  and target tenant. *(test)*

**FR-13**
- **AC-13.1** — `docker compose config` shows the app service with
  `max-size: 20m` / `max-file: 5`; the redeploy script passes
  `--log-opt max-size=20m --log-opt max-file=5`. *(inspection)*
- **AC-13.2** — The app container's logs stay bounded at 100 MiB
  while Qdrant and Neo4j keep their image defaults. *(inspection)*

**FR-14**
- **AC-14.1** — The configuration doc and README carry the knob
  rows, level table and watch commands (including a debug-level
  example). *(inspection)*
- **AC-14.2** — A new operator enables debug logging for one run
  from the docs alone, without reading source. *(demo)*

**FR-15**
- **AC-15.1** — The logging test suite asserts on parsed JSON:
  level filtering, context propagation (including a worker
  thread), idempotency, tenant threading and stdio purity.
  *(test)*
- **AC-15.2** — The full test suite passes, including the T006
  portability and T027 knob-documentation guards. *(test)*

## 5. Non-functional requirements

IDs use the `SRS-NFR` prefix to avoid colliding with the repo's
existing NFR-1..17 in `requirement.md`.

**Performance**
- **SRS-NFR-1** — High-volume paths log summaries, not per-item
  lines; a 200-item ingest emits no per-item `info` records.
  *(test — AC-7.2)*

**Security / privacy**
- **SRS-NFR-2** — No secret, query string, request/response body
  or tenant chunk/item text ever appears in a log line; URLs are
  paths only and error strings are truncated. *(test — AC-7.1)*
- **SRS-NFR-3** — Tenant isolation is fail-closed: an unresolved
  tenant binds null, never install; audit visibility is resolved
  from auth in SQL, never from a log line's tenant label.
  *(test — AC-6.2, AC-11.2)*

**Accessibility**
- **SRS-NFR-4** — This change adds no interactive surface; the
  existing audit view is unchanged, so no new accessibility
  requirement applies. *(inspection)*

**Reliability**
- **SRS-NFR-5** — Configuring logging twice is safe (one line per
  event) and the schedule-tenant migration is additive and
  idempotent; existing schedules, audit rows and accounts survive
  it unchanged. *(test — AC-2.2, AC-10.1)*
- **SRS-NFR-6** — Storage is bounded in every deployment: rotated
  file at most `backup_count + 1` files, Docker app logs at most
  100 MiB. *(test/inspection — AC-4.1, AC-13.1)*

**Compliance**
- **SRS-NFR-7** — One install-global level only (Q6); no
  per-tenant verbosity, handlers or files. Stream logs are
  operator diagnostics; the audit tables are the tenant-visible
  record. *(inspection — FR-12)*
- **SRS-NFR-8** — No new dependency is introduced; settings live
  only in the config layer, with no host path, username or install
  location in shipped code, config defaults or docs (NFR-13).
  *(inspection — AC-1.1, AC-15.2)*

**Usability**
- **SRS-NFR-9** — An operator can find level/format/sink controls
  and watch commands in the docs without reading source, and can
  switch to human-readable output with one explicit setting.
  *(demo/inspection — AC-14.1, AC-14.2, AC-3.2)*

## 6. Success criteria

Measurable and technology-agnostic:

- **SC-1** — Every entry point emits the same JSON record shape
  (FR-3), and `KB_LOGGING__LEVEL=DEBUG` alone reveals debug
  events that were silently dropped before (FR-1, FR-2).
- **SC-2** — A non-install run's log lines, audit run and audit
  items all carry the same tenant, and a `keyva` admin's audit
  view contains zero install rows (FR-6, FR-9, FR-11).
- **SC-3** — The app container's log storage is bounded at
  100 MiB in both compose and redeploy paths (FR-13).
- **SC-4** — The full test suite passes, including the T006 and
  T027 standing guards, with the logging behaviour asserted on
  parsed records (FR-15).
- **SC-5** — A new operator enables debug logging for one run
  from the docs alone (FR-14).

## 7. Data / entities (conceptual only — no schema)

- **Log record** — one machine-readable line: timestamp, level,
  logger, event name, service, context (tenant, caller, run,
  trigger, source), and event details. The context fields are
  always present, null when unbound.
- **Log context** — the tenant/caller/run binding active for the
  current execution (bound at a boundary, cleared on exit). It
  labels records for filtering; it authorises nothing.
- **Audit run** — the durable per-run outcome record, carrying
  the tenant that actually ran. **Audit item** — a per-item
  failure-ledger entry under an audit run, carrying the same
  tenant.
- **Schedule** — a recurring job definition, now carrying the
  tenant of its owning account (stamped at creation, used at
  fire time).
- **Tenant** — a row in the shipped tenant registry (025);
  `install` is tenant 1. This SRS adds no tenant fields.
- **Sink** — where the stream lands: terminal/stderr (default),
  a rotated file, or the Docker log driver capturing stderr.
- **Logging configuration** — the five `logging.*` settings,
  resolved through the config layer only.

No column types, keys, indexes or migration mechanics are fixed
here — Phase B.

## 8. Interfaces (requirement level only)

- **Configuration** — the five `logging.*` settings, reachable via
  the config layer (`KB_LOGGING__*` env, local config file, shipped
  defaults), in the same precedence as every other knob. (FR-1)
- **Entry points** — CLI, MCP (stdio + HTTP), web serve and
  scheduler serve each apply the one logging definition once per
  process. (FR-2)
- **Log stream** — one JSON record per event (default) or per HTTP
  request (`http.request`); stdout stays reserved for MCP JSON-RPC
  and user-facing output. (FR-3, FR-8)
- **Audit history view** — install admins see all tenants with
  `?tenant=N` narrowing; tenant admins see only their tenant;
  non-admins get 403. (FR-11, FR-12)
- **Docker log driver** — bounded `json-file` storage for the app
  service; equivalent bounds for the redeploy-created container.
  (FR-13)

No signatures, payload shapes or migration steps are fixed here —
Phase B.

## 9. Scope: in / explicitly out

**In:** one config definition for level/format/destination applied
from every entry point; JSON default with a fixed record schema;
optional rotating file; stable dotted events and level semantics;
tenant/caller/run context on every record; tenant-correct audit
rows; schedules carrying their tenant (additive migration); audit
visibility from `(role, tenant)`; one `http.request` record per
request; bounded Docker storage; docs and parsed-JSON tests.

**Explicitly out (non-goals, from the `platform-logging` draft):**
a log aggregator (Loki/ELK); a new log table; per-tenant
verbosity, handlers or files; a separate `logging.yaml`; changes
to `keyva-webapp`'s own logging, Qdrant or Neo4j logging; audit
retention/pruning; a per-tenant stream-log endpoint; per-module
levels.

## 10. Constraints and assumptions

**Constraints** (fixed by what already shipped or was decided)
- 025 tenancy is shipped: tenant registry, per-tenant stores and
  the durable audit record (`audit_runs`/`audit_items`) exist;
  this change makes the stream and audit rows tenant-correct, it
  does not re-tenancy the system.
- Config precedence is environment → local config file → shipped
  defaults, `KB_`-prefixed; no host path, username or install
  location in shipped code (NFR-13).
- Stdlib only — no new dependency. Migrations are additive only;
  the schedule-tenant migration is user_version 8 → 9.
- stdout is free for the MCP stdio protocol and user-facing
  output; logs go to stderr (or a file) by default.
- The canonical deployment is Docker (`scripts/redeploy.sh` /
  `docker-compose.yml`); the live container is created by
  `redeploy.sh`, so bounds must be set in both places.
- Decisions Q1–Q6 (2027-01-01, `platform-logging` spec §6):
  default `INFO`; JSON everywhere; file knob opt-in only;
  `schedules.tenant_id` via `apply_v9`; `20m × 5`; global level
  only. This SRS carries them; Terry's approval locks them.

**Assumptions** (to verify, not decided)
- The implementation already landed (`ea31665`, `68f9be0`) is the
  correct reading of PL-01…PL-30; Phase B describes and verifies
  those seams rather than rebuilding them — pending Terry's
  confirmation (open question 1).
- The host captures stderr (Docker driver, supervisor or
  terminal), so stderr-by-default is a durable-enough sink for v1.
- Tenant slugs (`install`, `personal-kb`, `keyva`) are resolved
  through the shipped tenant registry; a tenant that cannot be
  resolved binds null, never install.
- The `platform-logging` spec's §8 approval (Terry + Enterprise
  Architect, 2027-01-01) is an implementation sign-off; the
  formal workflow gate is this SRS's approval in this thread.

## 11. Diagrams (WHAT level only)

```mermaid title="EYWA-438 actor map: who logs, who reads"
flowchart LR
  OP["Install operator"] -->|configures level/format/sink| DT["digital-twins"]
  OP -->|reads operator stream| DT
  TA["Tenant admin / user"] -->|reads audit history| DT
  AG["MCP agent"] -->|request| DT
  SCH["Scheduler"] -->|schedule fire| DT
  DT -->|one attributable stream| STR["Log stream (operator only)"]
  DT -->|tenant-correct audit rows| AUD["Audit history (tenant-scoped)"]
```

*Figure 1 — Actor map. Operators configure and read the raw
stream; tenants read audit history only. Covers FR-1, FR-11,
FR-12, FR-13.*

```mermaid title="EYWA-438 run logging flow"
sequenceDiagram
  participant C as Caller / Scheduler
  participant DT as digital-twins
  participant LOG as Log stream
  participant AUD as Audit history
  C->>DT: Request / schedule fire (tenant resolved)
  DT->>DT: Bind tenant, caller and run_id context
  DT->>LOG: One JSON record per event (context always present)
  DT->>AUD: Audit run + items carry the resolved tenant
  DT->>DT: Clear context on exit
  C->>DT: Next request (no inherited context)
```

*Figure 2 — Run logging flow. Context is bound at the boundary,
stamped on every record and on audit rows, and cleared on exit.
Covers FR-6, FR-9, FR-11; AC-6.1, AC-9.1, AC-11.1.*

```mermaid title="EYWA-438 conceptual entities"
erDiagram
  TENANT ||--o{ SCHEDULE : owns
  TENANT ||--o{ AUDIT_RUN : "runs as"
  AUDIT_RUN ||--o{ AUDIT_ITEM : contains
  TENANT ||--o{ LOG_RECORD : "labels (context)"
```

*Figure 3 — Conceptual entities (no schema). Schedules and audit
runs belong to a tenant; log records are labelled by tenant
context but authorise nothing. Covers FR-6, FR-9, FR-10, FR-11,
FR-12.*

## Open questions for Terry (only these — everything else is specified)

1. **Implementation-ahead-of-SRS order:** confirm Phase B should be
   a verify/describe pass over commits `ea31665`/`68f9be0` (already
   landed, 1824 tests passing at the prior run) rather than a
   rebuild from this SRS.
2. **Global level only (Q6):** confirm install-global level stands
   for v1, with per-tenant verbosity only if a real need shows up.
