# Platform Logging Requirement

**Status:** IMPLEMENTED — EYWA-438 (2027-01-01). Decisions Q1–Q6
recorded 2027-01-01 (§6); all tasks in `tasks.md` landed. Review
adjustments: entry point is the CLI `web` command (not `web-serve`);
`configure_logging` replaces only its own managed handlers (pytest
`caplog` handlers survive); `record_audit_item` takes a `tenant_id`
param (it had no tenant column before v6 audit_items); the web audit
route resolves the caller's tenant via `account_tenant_id` (sessions
are email-keyed, so the Keycloak-mirrored/lowest-tenant rule applies).
**Created:** 2027-01-01
**Scope:** the whole `digital-twins` package — CLI, scheduler (`serve`),
web app, MCP (stdio + HTTP), ingest pipeline, backfill, research.
`keyva-webapp` (structlog, its own `logging.yaml`) is **not** in scope:
it consumes this platform over MCP and keeps
`keyva-ontology/docs/06-specs/keyva-webapp/LOGGING-REQUIREMENT.md`
(LOG-01…LOG-21) for its own service. This spec is the shared platform
definition every tenant inherits; a tenant adds only overrides that
genuinely differ (e.g. a tenant-specific sink), never a second general
definition.
**Sources read (grounding):** `digital_twins/{cli,__main__}.py`,
`digital_twins/ingest/pipeline.py`, `digital_twins/scheduler/loop.py`,
`digital_twins/web/{app,server}.py`, `digital_twins/mcp/{__main__,dispatch,registry,stdio,http}.py`,
`digital_twins/state/models.py`, `digital_twins/config/{knobs,schema,loader}.py`,
`digital_twins/{health,guard,backfill,neo4j_migration}.py`,
`digital_twins/ingest/{extract_images,graph_query}.py`,
`digital_twins/research/pipeline.py`, `digital_twins/sources/{imap_mail,hermes_profiles}.py`,
`docker-compose.yml`, `docker/docker-compose.infra.yml`, `scripts/redeploy.sh`,
`Dockerfile`, `config.example.yml`, `.env.example`, `docs/configuration.md`,
`tests/unit/test_{knob_docs,web_ingest_logging,secret_hygiene,pipeline_dimension_guard}.py`.

---

## 1. Purpose

Define how `digital-twins` logs are **created, leveled, formatted, and
stored**, so any request, schedule fire, or failure can be found and
filtered from one stream — in Docker, under a process supervisor, and in
local development — and attributed to the **tenant, caller, and run**
that produced it.

## 2. Current state (as-is audit)

| Aspect | Today |
|---|---|
| Application logs | 38 call sites, no configuration anywhere: no `basicConfig`/`dictConfig`, no handler, no format, no level knob. Python default: root `WARNING`, `lastResort` handler to stderr. The 7 `info` and 6 `debug` sites never appear in production. |
| Logger styles | 9 modules use `logging.getLogger(__name__)` (`ingest/{pipeline,extract_images,graph_query}`, `health`, `guard`, `backfill`, `research/pipeline`, `neo4j_migration`); 5 files use bare `logging.*` inside functions (`cli`, `scheduler/loop`, `web/app`, `mcp/dispatch`, `ingest/pipeline`). Only 1 `error` site; 24 `warning`. |
| Tenant context | None in the stream. `run_pipeline` has no `tenant_id` parameter, so `start_audit_run`/`finish_audit_run`/`record_audit_item` always default to tenant 1 (install) — the v6 `audit_runs.tenant_id` column is never populated with a real tenant. |
| User output | 161 `click.echo()` calls (stdout) — user-facing, not logs. 5 stray `print()`s in `sources/{imap_mail,hermes_profiles}.py`. |
| HTTP access logs | Suppressed: `log_message` overridden to `pass` in `web/server.py`, `web/app.py`, `scheduler/status.py` ("no per-request noise"). |
| Sinks | stdout/stderr captured by the host: Docker `json-file` driver **unbounded** (no `logging:` block in `docker-compose.yml`; `redeploy.sh` has no `--log-opt`). No file, no rotation. |
| Config | No logging knob in `KNOBS`, `config.example.yml`, `.env.example`, or any entrypoint. |

## 3. Goals / non-goals

**Goals**

- One definition of level/format/destination, applied from every
  entrypoint; no scattered `print()` or per-module handlers.
- Every log line machine-filterable (JSON) and correlatable to a
  tenant, caller, and run.
- Bounded storage in every deployment (no unbounded Docker logs).
- Audit rows carry the real tenant, so `/api/audit/recent` filtering
  works for non-install tenants.

**Non-goals**

- No log aggregator (Loki/ELK) and no new log table in v1 — stdout /
  stderr (Docker driver) plus the `audit_runs`/`audit_items` tables are
  the stores; aggregation is a later phase.
- Stream logs are not the audit trail: `audit_runs` (per-run outcome)
  and `audit_items` (per-item failure ledger) stay the queryable record
  tenants see. Stream logs are operator diagnostics.
- Install-global level only (T4 precedent: embedding is install-global,
  not per-tenant). No per-tenant handlers, files, or verbosity in v1.
- No `logging.yaml` separate file — logging settings go through the
  existing `KNOBS` registry and its env → `kb.local.yml` → `kb.yml` →
  default precedence, like every other knob.

## 4. Definitions

- **Application log:** a `logging` record from `digital_twins` code.
  The first argument is a stable dotted `event` name; details are
  `extra` fields or `%s` arguments (see PL-08).
- **System log:** HTTP access records (PL-19) and startup lines from
  the servers themselves — same stream, same schema.
- **Sink:** where the stream lands: stderr (default), a rotated file
  (`logging.file`), or the Docker log driver capturing stderr.
- **Context:** the tenant/caller/run binding active for the current
  execution (PL-11). Unbound fields are `null` in JSON, never omitted
  silently by guessing.

## 5. Requirements

### 5.1 Configuration (single definition)

| ID | Priority | Requirement | Acceptance criteria |
|---|---|---|---|
| PL-01 | Must | Logging settings are knobs in `digital_twins/config/knobs.py` (new `GROUP_LOGGING = "Logging"`): `logging.level` (str, default `INFO`, env `KB_LOGGING__LEVEL`), `logging.format` (str, default `json`, env `KB_LOGGING__FORMAT`), `logging.file` (str, default `""` = stderr only, env `KB_LOGGING__FILE`), `logging.max_bytes` (int, default `10000000`, env `KB_LOGGING__MAX_BYTES`), `logging.backup_count` (int, default `3`, env `KB_LOGGING__BACKUP_COUNT`). `config.example.yml`, `.env.example`, and `docs/configuration.md` document all five. | `tests/unit/test_knob_docs.py` (T027) green; setting `KB_LOGGING__LEVEL=DEBUG` changes behaviour with no code change. |
| PL-02 | Must | One `configure_logging(cfg)` in `digital_twins/log_setup.py` reads the knobs (no `os.environ` reads of its own), validates `level` (DEBUG/INFO/WARNING/ERROR/CRITICAL) and `format` (`json`/`console`) at startup — invalid values fail fast naming the knob — and is called exactly once per process from every entry point: the CLI group callback, `digital_twins/mcp/__main__.main()`, the web-serve CLI command, and `scheduler.loop.run_serve` (after its first fresh config load). Idempotent: a second call replaces handlers, never duplicates them. | Fresh `digital-twins --version` and `python -m digital_twins.mcp` both emit the same format; calling `configure_logging` twice in a test yields one line per event. |
| PL-03 | Must | The level **filters**, not just tags: one `StreamHandler` (stderr) or `RotatingFileHandler` (PL-05) on the root logger at the configured level; every module logger shares it. `configure_logging` clears any pre-existing root handlers first (so `caplog`/third-party setup cannot double-print). | With `level: WARNING`, `info`/`debug` events are absent; with `DEBUG`, the pipeline's dedup-lookup `debug` line appears. |
| PL-04 | Should | `json` everywhere (Q2): the default format for every entry point and every deployment, including local development. `format: console` (human-readable: timestamp, level, logger, context, message) is only an explicit `KB_LOGGING__FORMAT=console` debugging override, never a deployment default. | Default run output parses as one JSON object per line (`jq -e .` passes); console output readable in a terminal when explicitly selected. |
| PL-05 | Should | If `logging.file` is set, write via `RotatingFileHandler(maxBytes=logging.max_bytes, backupCount=logging.backup_count)` (append mode, UTF-8), creating the parent directory; the file **replaces** the stderr handler (no duplicate stream lines). Empty `file` (Docker default) means stderr only. | With `file: logs/app.jsonl`, lines rotate at `max_bytes` and never exceed `backup_count + 1` files; no duplicate stderr lines. |

### 5.2 Levels and event discipline

| ID | Priority | Requirement | Acceptance criteria |
|---|---|---|---|
| PL-06 | Must | Level semantics: `DEBUG` = dev diagnostics only; `INFO` = lifecycle + successful operations; `WARNING` = recoverable degradation / fallback used; `ERROR` = operation failed, caller may retry; `CRITICAL` = startup or a hard dependency unavailable. | A reviewer can classify every existing event against this table; new events use the matching level. |
| PL-07 | Must | One logger per module via `logging.getLogger(__name__)`; bare `logging.*` sites (currently `cli`, `scheduler/loop`, `web/app`, `mcp/dispatch`, `ingest/pipeline`) migrate to module loggers. No `print()` in `digital_twins/` except the two source modules (`imap_mail`, `hermes_profiles`) until Phase 3 converts them. | `grep -rn 'print(' digital_twins --include='*.py'` returns only the approved exceptions. |
| PL-08 | Must | Event names are stable, dotted, snake_case (`ingest.chunk_dedup_failed`, `schedule.neo4j_unconfigured`, `web.ingest_run_failed`); the first argument is the event name, details go in `extra={...}` or `%s` args — never interpolated into the string. Existing free-form messages are converted in Phase 3 (PL-23). | New events follow the pattern; a grep for `log.warning("... %s` style sites shrinks to zero by Phase 3. |
| PL-09 | Should | Audit the 24 `warning` call sites once: promote true failures (LLM unreachable, Qdrant/Neo4j down, image extraction failure) to `error`, keep genuine fallbacks as `warning`, demote per-item chatter to `debug`. | Audit recorded in the implementing change; `error` is used at least where an operation actually failed (today: 1 of 38). |

### 5.3 Event schema and tenant context

| ID | Priority | Requirement | Acceptance criteria |
|---|---|---|---|
| PL-10 | Must | Every application log line is one JSON object containing at least: `timestamp` (UTC ISO-8601), `level`, `logger`, `event` (the PL-08 name, or the formatted message when the site is not yet converted), `service: "digital-twins"`, and the context fields from PL-11 (`tenant_id`, `tenant_slug`, `run_id`, `trigger`, `source`, `caller` — `null` when unbound). | `jq -e '.timestamp and .level and .service == "digital-twins"'` passes on sampled output; context keys are always present. |
| PL-11 | Must | Context is propagated via `contextvars` (`digital_twins/log_setup.py`: `bind_log_context(...)` / `clear_log_context()`), set at the boundaries: MCP auth (`ctx.caller_tenant_id` + `ctx.caller_email`), web auth resolution (`accounts.tenant_id` / admin `?tenant` override), scheduler tick (schedule owner → tenant via `account_tenant_id`, plus the effective tenant — see PL-13), CLI `--as`, and `run_pipeline` (`run_id` + `tenant_id`). A `logging.Filter` injects the bound values into every record. | Logs from one run share one `run_id` and tenant; no tenant leaks into the next request (clear on exit, `try/finally`); a pipeline worker thread inherits the run's context. |
| PL-12 | Must | `tenant_slug` is resolved from the `tenants` table when a tenant id is bound; a `null`/`unknown` tenant binds `tenant_id: null` and `tenant_slug: null` — never guess `1` (install) unless the caller really resolved to install. | A log line for a `keyva` run carries `tenant_id` of the keyva row and `tenant_slug: "keyva"`; install runs carry slug `"install"` only when actually install. |
| PL-13 | Must | Scheduler ticks fire as the **install** tenant for channel scope (025 T5, `scheduler/loop.py`), but the run's audit tenant is the schedule's own tenant (PL-30). Log `caller` (schedule owner), `tenant_id` (schedule tenant, for audit), and `source`; never present the channel scope as the run's tenant. | A schedule fire for a keyva-owned schedule shows `caller: <owner email>` and `tenant_id: <keyva>` (audit), while the graph channel scope resolves as install. |
| PL-14 | Must | Never log secrets or payloads: no tokens, passwords, API keys, query strings, or request/response bodies. URLs are paths only; error strings truncated to 500 chars. Tenant content (chunk text, item text) is never logged — ids, hashes, counts, and statuses only. | A sample run's `caplog` output contains no `KB_*` secret values; grep shows no token/password values; the existing `test_secret_hygiene.py` discipline extends to captured logs. |
| PL-15 | Should | High-volume paths log summaries, not per-item noise: per-item failures are `debug` (or `audit_items` rows); `info` is for run start/completion and job-level outcomes. | A 200-item ingest does not emit one `info` line per item. |

### 5.4 Tenant-correct audit rows

| ID | Priority | Requirement | Acceptance criteria |
|---|---|---|---|
| PL-16 | Must | `run_pipeline(..., tenant_id: int = 1)` threads the tenant through `start_audit_run`, `finish_audit_run`, and every `record_audit_item` call; the pipeline binds `tenant_id` into log context (PL-11) for its whole run. The default `1` remains only for callers that genuinely run as install. | `tests/unit/test_*` proves a `tenant_id=2` run writes `audit_runs.tenant_id = 2` and matching `audit_items` rows. |
| PL-17 | Must | Call sites pass the resolved tenant: MCP dispatch — `ctx.caller_tenant_id or 1`; web ingest — the account tenant resolved in `_handle_ingest_run` (not a re-lookup by email alone, since 029 allows one email in two tenants); scheduler — `schedules.tenant_id` (PL-30, set at schedule creation, no runtime lookup); CLI `--as` — tenant of the `--as` account, else install. | `GET /api/audit/recent` for a keyva caller returns keyva rows (previously always install); a schedule fire for a keyva owner writes a keyva audit row. |
| PL-18 | Should | Audit retention is unchanged by this change (rows retained, NFR-15 additive-only; deleting a tenant keeps its audit rows). Stream logs do not need to survive tenant deletion — they are ephemeral operator diagnostics. | No audit row is lost by a tenant suspend/delete; `tenant_service` lifecycle tests unchanged. |
| PL-30 | Must | `schedules.tenant_id` (Q4): new `apply_v9` (`user_version` 8 → 9) adds `tenant_id INTEGER NOT NULL DEFAULT 1` (guarded `_add_column_if_missing`, idempotent), backfilling each schedule from its owner's account — Keycloak-mirrored row preferred, else lowest tenant id, unresolved owner → 1 (the `account_tenant_id` rule). Schedule creation stamps the `--as` account's tenant; `serve` fires use the stored value (PL-17). | Migrating a v8 DB preserves all schedules and stamps owner tenants; a new schedule for a keyva account fires with `tenant_id = <keyva>` and no runtime lookup. |

### 5.5 Sinks, rotation, retention

| ID | Priority | Requirement | Acceptance criteria |
|---|---|---|---|
| PL-19 | Should | HTTP servers emit **one structured access record per request** (`event: http.request`, `method`, `path` only, `status`, `duration_ms`) instead of the silent `log_message: pass`. The status server keeps its quiet default (health probes would flood it). | One web/MCP request → one `http.request` JSON line, no duplicate text access line; scheduler status probes stay silent. |
| PL-20 | Must | Docker: `logging: {driver: json-file, options: {max-size: "20m", max-file: "5"}}` (Q5: 100 MiB) on the app service in `docker-compose.yml`; `scripts/redeploy.sh` passes `--log-opt max-size=20m --log-opt max-file=5` to its `docker run` (the live container is created there, not by Compose). Infra services (Qdrant/Neo4j) keep their image defaults. | `docker compose config` shows the options; `docker inspect digital-twins` shows the log opts; container logs are bounded. |
| PL-21 | Must | Local development writes to the terminal (stderr) only by default; `logs/` and `*.log` stay gitignored (already in `.gitignore`). | `git status` stays clean after a local run with no `logging.file` set. |

### 5.6 Access control — cross-tenant logs

The stream is shared and operator-only; the audit tables are the
per-tenant view. Visibility is resolved from **`(role, accounts.tenant_id)`**,
never from role alone and never from a log line's `tenant_id` (PL-28).

| ID | Priority | Requirement | Acceptance criteria |
|---|---|---|---|
| PL-25 | Must | Audit visibility rule (single definition, used by `/api/audit/recent` and any future history view): an **install admin** (`role == "admin"` *and* `accounts.tenant_id == 1`) sees all tenants' rows, with `?tenant=N` narrowing to one tenant (invalid → 400, as today). An `admin` belonging to tenant *T* ≠ 1 sees **only tenant *T*'s rows**: `?tenant=N` is ignored for them (the existing search-handler precedent), not an error and not a widening. Non-admin callers keep the current 403 `permission_denied`. | A keyva admin sees only `tenant_id = <keyva>` rows even with `?tenant=1`; an install admin with `?tenant=<keyva>` sees only keyva rows; an install admin without `?tenant` sees all (NFR-16 overview, unchanged). |
| PL-26 | Must | No cross-tenant leakage by construction: every audit query filters in SQL (`WHERE tenant_id=?`) against the resolved tenant — never fetch-all-then-post-filter, and never key on `scheduled_by` alone (029: one email can live in two tenants). The same rule binds `audit_items` lookups and any future log-history view. | A query for tenant *T* returns zero rows with `tenant_id != T` even when another tenant's runs are newer; the SQL in `_handle_audit_recent` is `WHERE tenant_id=?` for non-install callers. |
| PL-27 | Must | Stream logs are operator-only in v1: there is no per-tenant stream-log endpoint. Tenants read their history from the audit API (PL-25); the raw Docker/journal stream belongs to the install admin, because a line may mention a neighbour tenant's ids or the install-scoped scheduler context (PL-13). If a per-tenant stream view is ever added, it applies PL-25 scoping and PL-14 secrecy (ids/counts only, no chunk text). | No route in `web/app.py` returns raw log lines to a non-install caller; `docker logs` remains the only full-stream surface. |
| PL-28 | Must | Context is labelling, not authorization: `contextvars` (PL-11) stamp `tenant_id` for filtering downstream, but visibility is always resolved from auth at the handler (`MCPContext.caller_tenant_id`, web account tenant, scheduler owner resolution) and applied in SQL (PL-26). Context is cleared on exit (PL-11), so a tenant-B request never inherits tenant-A's binding. | A handler test that binds tenant A then serves tenant B shows B's lines only; swapping `?tenant` never changes the `WHERE` for a non-install caller. |
| PL-29 | Should | Cross-tenant reads are themselves logged: when an install admin views another tenant's audit (`?tenant=N`, *N* ≠ their own), emit an `info` `audit.cross_tenant_view` record with `caller` and the target `tenant_id`. | An install admin requesting `?tenant=<keyva>` leaves exactly one `audit.cross_tenant_view` line naming both tenants. |

### 5.7 Testing and documentation

| ID | Priority | Requirement | Acceptance criteria |
|---|---|---|---|
| PL-22 | Must | Tests assert on parsed JSON, not string matching: level filtering (`DEBUG` off at `INFO`), context propagation (request → downstream service log; pipeline worker thread), `configure_logging` idempotency, `run_pipeline` tenant threading (PL-16/17), and stdio purity — `python -m digital_twins.mcp` writes nothing but JSON-RPC to stdout. | New tests pass under `pytest tests/unit/ -q`; existing `test_web_ingest_logging.py`, `test_pipeline_dimension_guard.py`, `test_preflight_gate.py` still pass. |
| PL-23 | Must | Phase-3 cleanup: convert the 5 `print()` sites to module loggers; convert free-form messages to PL-08 event names; run the PL-09 warning→error audit. | `grep -rn 'print(' digital_twins --include='*.py'` returns nothing; every call site's first argument is a dotted event name. |
| PL-24 | Should | Document the knobs, level table, and watch commands (`docker logs -f digital-twins`, `journalctl` equivalent if run under systemd, `KB_LOGGING__LEVEL=DEBUG digital-twins …`) in `docs/configuration.md` (knob rows via PL-01) and `README.md`. | A new operator can find level/format/sink controls without reading source. |

## 6. Decisions (recorded 2027-01-01)

1. **Q1 — Default level: `INFO`.** Surfaces the currently-dropped lifecycle lines; the Docker bound (PL-20) caps volume.
2. **Q2 — Format: `json` everywhere.** Default for every entry point and deployment, including local development; `console` only as an explicit `KB_LOGGING__FORMAT=console` debugging override (PL-04).
3. **Q3 — `logging.file`: keep, opt-in only (advice).** The canonical deployment is Docker (`scripts/redeploy.sh` / `docker-compose.yml`) and no systemd unit ships in the repo, so stderr + the Docker driver is the primary sink. A rotated file is worth keeping for bare-metal / `supervisord` hosts where stdout goes to a terminal or journald and a persistent, self-rotating file is wanted — but it stays default-empty (stderr only) and never duplicates the stream (PL-05).
4. **Q4 — Add `tenant_id` to `schedules`.** New `apply_v9` (user_version 8 → 9): the fire's tenant is stored at schedule creation (PL-30), not re-resolved from the owner email at tick time (029 ambiguity gone).
5. **Q5 — Retention: `20m × 5` (100 MiB)** for the app container (PL-20).
6. **Q6 — Global level only in v1.** No per-module levels; revisit if `digital_twins.ingest` chatter ever drowns the rest.

## 7. Implementation phasing (suggested)

1. **Phase 1 — Core:** PL-01…PL-05, PL-22 (knobs, `log_setup.py`, entry points, JSON/console formatters, idempotency tests).
2. **Phase 2 — Tenancy:** PL-10…PL-18, PL-30 (contextvars, boundary binding, `run_pipeline` tenant threading, `schedules.tenant_id` migration, audit tests).
3. **Phase 3 — Polish:** PL-19, PL-23, PL-24 (access records, print/event-name conversion, warning audit, Docker bounds PL-20/21, docs).

## 8. Review

| Role | Name | Decision | Date |
|---|---|---|---|
| Requester | Terry Zhou | ☑ Approved ☐ Approved with changes ☐ Changes requested | 2027-01-01 |
| Reviewer | Enterprise Architect | ☑ Approved ☐ Approved with changes ☐ Changes requested | 2027-01-01 |

*End of draft — no code yet; decisions in §6 block Phase 1 defaults.*
