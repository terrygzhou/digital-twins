# Design: EYWA-438 — Platform Logging (Phase B)

**Status:** Phase B — verify/describe pass over shipped commits `ea31665` + `68f9be0`
(both ancestors of `b995020`; CE finding 1 is already satisfied in this worktree).
**Source:** approved SRS `docs/sdlc/EYWA-438-srs.md` @ `b995020` (5 US / 15 FR / 30 AC)
and `specs/logging/spec.md` (identical IDs). No requirement re-derived or expanded;
Phase B must-dos below come from the advisory reviews as ruled by Terry (2027-01-01).
**OpenSpec:** CLI not installed in this runtime — hand-authored, same layout as Phase A.
Run `openspec validate eywa-438-platform-logging` when the CLI is available.

## 0. Solution overview — traceability

| US | FR / AC | HLD element | LLD element | Task | TC |
|---|---|---|---|---|---|
| US-1 | FR-1 / AC-1.1, AC-1.2 | §2.1 config layer | §3.1 knobs | T-1 | TC-US1-01, TC-US1-02 |
| US-1 | FR-2 / AC-2.1, AC-2.2 | §2.1 one definition | §3.2 `configure_logging` + entry points | T-2 | TC-US1-03, TC-US1-04, TC-US1-05 |
| US-1 | FR-3 / AC-3.1, AC-3.2 | §2.2 record schema | §3.3 formatters | T-3, T-5 | TC-US1-06, TC-US1-07 |
| US-1 | FR-4 / AC-4.1, AC-4.2 | §2.3 sinks | §3.2 rotating file handler | T-4 | TC-US1-08, TC-US1-09 |
| US-2 | FR-5 / AC-5.1, AC-5.2 | §2.2 event discipline | §3.4 golden list | T-5 | TC-US2-01, TC-US2-02 |
| US-2 | FR-6 / AC-6.1, AC-6.2 | §2.2 context binding | §3.5 contextvars + filter | T-6 | TC-US2-03, TC-US2-04, TC-US2-05 |
| US-2 | FR-7 / AC-7.1, AC-7.2 | §2.2 secrecy guard | §3.6 truncation guard + sentinel fixture | T-7 | TC-US2-06, TC-US2-07 |
| US-2 | FR-8 / AC-8.1, AC-8.2 | §2.2 access record | §3.7 `http.request` handlers | T-8 | TC-US2-08, TC-US2-09 |
| US-3 | FR-9 / AC-9.1, AC-9.2 | §2.4 tenant threading | §3.8 `run_pipeline` + audit helpers | T-9 | TC-US3-01, TC-US3-02 |
| US-3 | FR-10 / AC-10.1, AC-10.2 | §2.4 migration | §3.9 `apply_v9` + `account_tenant_id` | T-10 | TC-US3-03, TC-US3-04 |
| US-3 | FR-11 / AC-11.1, AC-11.2 | §2.4 visibility | §3.10 audit query | T-11 | TC-US3-05, TC-US3-06 |
| US-3 | FR-12 / AC-12.1, AC-12.2 | §2.4 operator-only stream | §3.10 cross-tenant view | T-11 | TC-US3-07, TC-US3-08 |
| US-4 | FR-13 / AC-13.1, AC-13.2 | §2.3 bounded sinks | §3.11 Docker bounds | T-12 | TC-US4-01, TC-US4-02 |
| US-4 | FR-14 / AC-14.1, AC-14.2 | §2.5 docs | §3.12 docs | T-13 | TC-US4-03, TC-US4-04 |
| US-5 | FR-15 / AC-15.1, AC-15.2 | §2.6 parsed-record tests | §3.13 test suite | T-14 | TC-US5-01, TC-US5-02 |

## 1. HLD

### 1.1 System context (C4 L1)

```mermaid title="EYWA-438 HLD context: one definition, one stream, tenant-correct audit"
flowchart LR
  OP["Install operator (Docker / redeploy.sh)"] -->|KB_LOGGING__* / kb.local.yml| DT["digital-twins"]
  AG["MCP agent / web caller"] -->|request, tenant resolved by auth| DT
  SCH["Scheduler (serve)"] -->|schedule fire, stored tenant| DT
  DT -->|JSON lines to stderr| DRV["Docker json-file driver 20m x 5"]
  DT -->|rotating file, only if logging.file set| FILE["Log file (opt-in)"]
  DT -->|tenant-correct rows| DB[("SQLite state.db: audit_runs / audit_items / schedules")]
```

*Figure 1 — System context. One config definition feeds one stream; audit rows
carry the resolved tenant. Covers FR-1, FR-2, FR-9, FR-13.*

### 1.2 Container / component view (C4 L2)

```mermaid title="EYWA-438 HLD components"
flowchart TB
  subgraph DT["digital-twins process (one per entry point)"]
    CFG["config layer: schema.get + knobs (logging.*)"]
    LS["log_setup.configure_logging / formatters / _ContextFilter"]
    CTX["contextvars: tenant_id, tenant_slug, run_id, trigger, source, caller"]
    EP["Entry points: cli.py, mcp/__main__.py, mcp/http.py, web/app.py, scheduler/loop.py"]
    PIPE["ingest.pipeline.run_pipeline(tenant_id=...)"]
    AUD["state.models: audit helpers + apply_v9 (schedules.tenant_id)"]
    EP --> CFG --> LS
    EP --> CTX
    PIPE --> CTX
    PIPE --> AUD
    LS -->|root handler: stderr or RotatingFileHandler| SINK["stderr / file / Docker driver"]
  end
  DB[("state.db")] --- AUD
```

*Figure 2 — Components. `log_setup` is the only logging definition; entry points
call it once; `run_pipeline` binds context and threads tenant into audit calls.
Covers FR-2, FR-3, FR-6, FR-9, FR-10.*

### 1.3 Components and responsibilities

| Component | Responsibility | FR/AC |
|---|---|---|
| `digital_twins/config/knobs.py` + `config/schema.py` | Five `logging.*` knobs, defaults, precedence env → `kb.local.yml` → `kb.yml` → defaults | FR-1 |
| `digital_twins/log_setup.py` | `configure_logging` (idempotent, fail-fast), `_JsonFormatter`, `_ConsoleFormatter`, `_ContextFilter`, `bind/clear_log_context`, `tenant_slug_for` | FR-2, FR-3, FR-6 |
| Entry points (5) | Call `configure_logging` exactly once per process; bind context at auth/boundary | FR-2, FR-6 |
| `ingest/pipeline.py::run_pipeline` | Binds run_id + tenant in context; threads `tenant_id` to audit start/finish/item; `copy_context()` for worker threads | FR-6, FR-9 |
| `state/models.py::apply_v9` + `accounts.account_tenant_id` | Additive `schedules.tenant_id` (8→9), owner backfill | FR-10 |
| `web/app.py` audit handlers | Visibility from `(role, accounts.tenant_id)`, SQL tenant filter, one `audit.cross_tenant_view` | FR-11, FR-12 |
| `web/app.py` / `mcp/http.py` access handlers | One `http.request` record per request (path only) | FR-8 |
| `docker-compose.yml`, `scripts/redeploy.sh` | `json-file` `20m × 5` bounds on both deployment paths | FR-13 |
| Docs (`docs/configuration.md`, README, `config.example.yml`, `.env.example`) | Knobs, level table, watch commands | FR-14 |
| `tests/unit/test_log_setup.py`, `test_platform_logging_*.py`, `test_web_ingest_logging.py` | Parsed-JSON assertions, guards T006/T027 | FR-15 |

### 1.4 Data / control flow

1. Process start → entry point loads config → `configure_logging(cfg)` reads
   only `logging.*` knobs, validates level/format fail-fast naming the knob,
   replaces prior managed handlers, installs one root handler (stderr or
   rotating file) with the formatter + `_ContextFilter`.
2. Boundary (MCP auth, web auth, scheduler tick, CLI `--as`, `run_pipeline`)
   → `bind_log_context(...)` (slug resolved from `tenants` via `db` when only
   `tenant_id` given; unknown → null, never install) → every record gets the
   six context fields via the filter → `clear_log_context()` in `try/finally`.
3. `run_pipeline(..., tenant_id=...)` → binds run_id + tenant, calls audit
   helpers with the same tenant. Worker threads inherit via `copy_context()`.
4. Schedule fire → uses stored `schedules.tenant_id`, no runtime lookup.
5. Audit read → visibility from `(role, accounts.tenant_id)`; SQL
   `WHERE tenant_id = ?`; install-admin cross-tenant view emits exactly one
   `audit.cross_tenant_view`.

### 1.5 Technology choices and rationale

| Choice | Rationale |
|---|---|
| Stdlib `logging` only, no new dependency (SRS-NFR-8) | Already shipped; portability guard T006; zero install risk |
| `contextvars` + root `logging.Filter` | One injection point for all module loggers; async/thread-safe; no per-module setup |
| JSON Lines to stderr by default | Machine-readable, Docker-driver native, stdout free for MCP JSON-RPC |
| `RotatingFileHandler` when `logging.file` set | Stdlib rotation bounded by `max_bytes`/`backup_count`; replaces stderr, no duplicates |
| Install-global level only (Q6, Terry ruling) | Conscious trade-off: one tenant's DEBUG exposes all tenants' diagnostics; per-tenant verbosity only on real need — no per-tenant handlers/files in v1 |
| `apply_v9` additive migration (8→9) | Follows `apply_v8` rebuild precedent; idempotent via `_add_column_if_missing` |

### 1.6 ADRs / repo-pattern alignment

- **ADR-1 (verify, don't rebuild):** Terry ruling — Phase B describes/verifies
  `ea31665` + `68f9be0`; no new handler/formatter architecture. Deviations
  found in verification become tasks, not redesigns.
- **ADR-2 (formatter truncation guard, new):** closes Legal 2 / QA 2 — a
  formatter-level 200-char message cap makes AC-7.1 a mechanism, not a
  convention. See §3.6. Type 2 (two-way door), team scope.
- **ADR-3 (retain audit rows on tenant delete):** Terry ruling — keep-for-audit;
  retention intent recorded in §1.9, not locked by omission.
- Pattern alignment: knobs follow existing `knobs.py` schema; migrations follow
  `apply_vN` registry in `state/migrations.py`; audit helpers already carry
  `tenant_id` (v6).

### 1.7 Non-functional approach

- **Security/privacy:** PII inventory (§1.9); fail-closed null tenant; SQL
  tenant filter; paths only; formatter cap + sentinel fixture.
- **Performance:** summaries not per-item `info` (FR-7); `http.request` one
  record per request; no per-record DB lookup beyond boundary slug resolution.
- **Reliability:** idempotent configure + migration; context cleared on exit;
  rotation bounds in both deployment paths.
- **Observability:** stable dotted events; level table (FR-5); golden list (§3.4).

### 1.8 Risks / mitigations

| Risk | Mitigation |
|---|---|
| AC-7.1 passes trivially on a quiet run | Named sentinel fixture + 200-char formatter cap (T-7, TC-US2-06) |
| AC-5.2 judgement drift between reviewers | Frozen golden list of 23 sites + expected levels (§3.4, T-5) |
| Rotation bound inspection-only (AC-13.2/AC-4.1) | Small-`max_bytes` rotation proxy test, not a soak run (T-4, T-12) |
| Backfill mis-attributes a schedule | Preference rule + unresolved → install, stated as one-off assumption (§1.9) |
| Global DEBUG leaks across tenants | Accepted trade-off, recorded (Terry ruling) |

### 1.9 Data / retention / privacy decisions (Phase B must-dos, Legal 1, 3, 4)

- **PII inventory (stream):** caller email (bound at web/MCP auth), tenant
  slug, source/trigger labels. Audit rows additionally carry
  `scheduled_by` (owner) and trigger. Chunk/item text and secret values are
  excluded by FR-7 + the §3.6 guard.
- **Retention intent:** stream = operator diagnostics only, bounded by Docker
  rotation (100 MiB) or file rotation; audit rows = tenant-visible durable
  record, retained on tenant suspend/delete (keep-for-audit, Terry ruling),
  pruned only by a future change.
- **Readership:** stream is operator/Docker only (FR-12, AC-12.1); tenants
  read the audit API, never raw lines.
- **Tenant wording:** this change adds *no new tenant registry fields* —
  it adds `schedules.tenant_id` only.
- **FR-10 backfill:** one-off migration assumption, not a rule for new
  schedules (creation stamps the creator account's tenant).

## 2. LLD

### 2.1 Knobs (FR-1)

`digital_twins/config/knobs.py:426-465` — `logging.level` (default `INFO`),
`logging.format` (`json`), `logging.file` (`""`), `logging.max_bytes`
(`10000000`), `logging.backup_count` (`3`). Resolved via
`config.schema.get(cfg, "logging.<name>")` only; documented in
`config.example.yml`, `.env.example`, `docs/configuration.md` (T-1 verifies all
three + T027).

### 2.2 `configure_logging` (FR-2, FR-4)

Signature: `configure_logging(cfg: dict | None = None) -> logging.Handler`
(`log_setup.py:184`). Validates level ∈ {DEBUG, INFO, WARNING, ERROR, CRITICAL}
and format ∈ {json, console}, raising `ValueError` naming the knob.
Removes prior handlers with `_dt_managed` flag (pytest `caplog` handlers
untouched), then installs one handler: `RotatingFileHandler(path,
maxBytes=max_bytes, backupCount=backup_count)` creating the parent directory,
or `StreamHandler(sys.stderr)`. Sets handler + root level, attaches
`_ContextFilter`. Called once per process from `cli.py` (3 sites),
`mcp/__main__.py:26`, `scheduler/loop.py:455` (fresh config on reload);
web/MCP-HTTP serve via their app entry. Verify harness: subprocess per entry
point for stdio purity (QA 7) — TC-US1-05.

### 2.3 Formatters (FR-3)

`_JsonFormatter.format` emits one JSON object per line: `timestamp` (UTC
ISO-8601 `Z`), `level`, `logger`, `event` (explicit `extra={"event": ...}`
wins, else dotted token before first `:`), `service: "digital-twins"`,
`message`, the six context fields (always present, `null` when unbound),
optional `method/path/status/duration_ms`, `traceback` when `exc_info`.
`_ConsoleFormatter` is the explicit debugging override only.

### 2.4 Event discipline + golden list (FR-5)

One logger per module (`getLogger(__name__)`); no bare `logging.*`, no
`print()` in `digital_twins/` (AC-5.1, AST-verified in
`test_every_log_site_uses_dotted_event_and_module_logger`). AC-5.2 frozen
golden list — the 23 current `.warning(` sites, expected level = current
level unless noted. The 24th former site was already promoted in `ea31665`.

| Site | Event | Expected |
|---|---|---|
| `mcp/dispatch.py:365` | `ingest.qdrant_only_unconfigured` | warning (fallback) |
| `scheduler/loop.py:225` | `schedule.qdrant_only_unconfigured` | warning (fallback) |
| `web/app.py:1219` | `web.qdrant_only_unconfigured` | warning (fallback) |
| `ingest/pipeline.py:366` | `ingest.lock_held` | warning (fallback) |
| `ingest/extract_images.py:176` | `image.pypdf_missing` | warning (fallback) |
| `ingest/extract_images.py:247` | `image.caption_unconfigured` | warning (fallback) |
| `ingest/pipeline.py:176` | `ingest.dedup_lookup_failed` | error (failure) |
| `ingest/pipeline.py:699` | `ingest.extraction_failed` | error (failure) |
| `ingest/pipeline.py:790` | `ingest.image_extraction_failed` | error (failure) |
| `ingest/extract_images.py:134` | `image.unreadable` | error (failure) |
| `ingest/extract_images.py:202` | `image.embedded_too_large` | error (failure) |
| `ingest/extract_images.py:267` | `image.caption_failed` | error (failure) |
| `web/app.py:1236` | `web.qdrant_only_driver_failed` | error (failure) |
| `scheduler/loop.py:242` | `schedule.qdrant_only_driver_failed` | error (failure) |
| `cli.py:564` | `run.qdrant_only_driver_failed` | error (failure) |
| `mcp/dispatch.py:387` | `ingest.qdrant_only_driver_failed` | error (failure) |
| `sources/hermes_profiles.py:110` | `source.hermesprofiles_open_failed` | error (failure) |
| `sources/hermes_profiles.py:144` | `source.hermesprofiles_db_error` | error (failure) |
| `sources/imap_mail.py:72` | `source.imap_unseen_failed` | error (failure) |
| `backfill.py:291` | `backfill.cross_db_unavailable` | error (failure) |
| `research/pipeline.py:125` | `research.provider_unconfigured` | error (failure) |
| `health.py:383` | `preflight.service_unhealthy` | error (failure) |
| `ingest/extract_images.py:139` | `image.too_large` | debug (per-item chatter) |

Per-item chatter: `image.too_large` is the one demotion; other per-item
failures already log at `debug` or as audit rows (AC-7.2). Any new
`.warning(` site must be added to this list with its expected level in the
same change. Task T-5 converts the 16 error-expected + 1 debug-expected
sites still at `warning` (verify count at build time).

### 2.5 Context binding (FR-6)

Six `contextvars` (`_tenant_id`, `_tenant_slug`, `_run_id`, `_trigger`,
`_source`, `_caller`) in `log_setup.py:40-60`. `bind_log_context(*, ...)`
sets only non-`None` values; slug resolved via `tenant_slug_for(db, id)`
when only `tenant_id` + `db` given. `clear_log_context()` resets all to
`None` (called in `try/finally` at every boundary). `_ContextFilter` injects
bound values into records lacking them (explicit extras win). Scheduler tick
binds owner caller + schedule tenant separately from install channel scope.

### 2.6 Secrecy guard (FR-7) — the one real delta

Current `_JsonFormatter` emits `record.getMessage()` untruncated and no
redaction filter exists. Design: **formatter-level truncation cap of 200
characters** on `message` (append `…[truncated]`), applied in both formatters;
sentinel fixture test asserts absence of named sentinels. Named high-risk
sites (inspection, TC-US2-06): `web/app.py` HTTP handlers (path only),
`mcp/dispatch.py` audit/ingest calls, `ingest/pipeline.py` error paths,
`sources/hermes.py` ad-hoc slices. Sentinel fixture values (fixed, in test):
token `dtk_sentinel_TOKEN_7f3a9c`, API key `sk-sentinel-4d2b81`, query
`?q=sentinel-query-9z`, body `sentinel-body-payload-55`. Test drives one run
with these values present in inputs and asserts none appear in parsed records
and every message ≤ 200 chars + marker when truncated.

### 2.7 `http.request` (FR-8)

`web/app.py:2507` and `mcp/http.py:142`: one record per request via
`extra={"event": "http.request", "method": ..., "path": path_only,
"status": ..., "duration_ms": ...}`; query string stripped before logging.
Scheduler status server emits nothing (AC-8.2).

### 2.8 Tenant threading (FR-9)

`run_pipeline(cfg, db, qdrant, ..., tenant_id: int = 1)` binds context
(run_id + tenant, caller = `scheduled_by` unless `"system"`) and passes
`tenant_id` to `start_audit_run` / `finish_audit_run` / `record_audit_item`.
Call sites (MCP, web, scheduler, CLI) pass the resolved tenant; install
default only when genuinely install. Audit rows survive tenant suspend/delete.

### 2.9 `apply_v9` (FR-10)

`state/models.py:512`: `_add_column_if_missing(conn, "schedules",
"tenant_id")` then backfill per distinct `owner` via
`accounts.account_tenant_id(conn, owner) or 1` (Keycloak-mirrored row
preferred, else lowest tenant id, unresolved → install). Registered as
`(9, apply_v9)` in `state/migrations.py:23`. Idempotent. Schedule creation
stamps the creator account's tenant; fires use the stored value.

### 2.10 Audit visibility (FR-11, FR-12)

Visibility from `(role, accounts.tenant_id)`: install admin sees all,
`?tenant=N` narrows (invalid → 400); tenant admin sees only own tenant,
`?tenant` ignored; non-admin 403. Queries filter `WHERE tenant_id = ?` in
SQL, never fetch-all-then-post-filter, never keyed on `scheduled_by` alone.
No per-tenant stream route exists (AC-12.1 inspection). Install-admin
cross-tenant view emits exactly one `audit.cross_tenant_view` naming caller
and target tenant (`web/app.py:1373`).

### 2.11 Docker bounds (FR-13)

`docker-compose.yml:135` app service `logging: json-file, max-size: "20m",
max-file: "5"`; `scripts/redeploy.sh:192` `--log-opt max-size=20m
--log-opt max-file=5`. Qdrant/Neo4j keep image defaults. AC-13.2 proven by
inspection + the small-`max_bytes` rotation proxy (AC-4.1 pattern), not a
soak run (QA 4).

### 2.12 Docs (FR-14) and tests (FR-15)

Docs carry knob rows, level table, watch commands including a debug-level
example; AC-14.2 is a scripted operator task (docs only → enable debug for
one run → debug event visible, no source opened). Tests assert on parsed
JSON: level filtering, context propagation incl. worker thread, idempotency,
tenant threading, stdio purity; T006/T027 guards stay green.

## 3. Failure handling / configuration / security controls

- Configure failure: `ValueError` naming the knob, before any handler
  installs; non-integer `max_bytes`/`backup_count` likewise.
- Unknown tenant: null/null, never guessed install; slug lookup exceptions
  → null (`tenant_slug_for`).
- File sink: parent directory auto-created; handler replacement keeps one
  line per event.
- Secrets: path-only URLs; error strings capped at 200 chars (§2.6).
- Context leak: `try/finally` clear at every boundary; next request starts
  unbound.

## 4. Diagrams (HOW level, critical paths only)

```mermaid title="EYWA-438 LLD: request/run logging sequence"
sequenceDiagram
  participant EP as Entry point
  participant LS as log_setup
  participant CTX as contextvars
  participant DB as state.db
  EP->>LS: configure_logging(cfg) once
  EP->>CTX: bind_log_context(tenant, caller)
  EP->>EP: serve request / run_pipeline(tenant_id)
  EP->>CTX: clear_log_context() in finally
  EP->>DB: audit rows with tenant_id
```

*Figure 3 — Configure-once, bind-at-boundary, clear-on-exit. Covers
FR-2, FR-6, FR-9.*

```mermaid title="EYWA-438 LLD: apply_v9 backfill state"
stateDiagram-v2
  [*] --> v8: user_version 8 (schedules without tenant_id)
  v8 --> v9: apply_v9: add column (DEFAULT 1), backfill by owner
  v9 --> v9: re-run: guard no-op, same stamps (idempotent)
```

*Figure 4 — Additive, idempotent migration. Covers FR-10, AC-10.1.*
