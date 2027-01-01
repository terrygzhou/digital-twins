# Change: EYWA-438 — Platform Logging (formal Phase A SRS)

## Why
`digital-twins` is multi-tenant (025): one container, one SQLite state
DB, one Qdrant/Neo4j per tenant — but logging was still the
single-tenant starting point. There was no `basicConfig`/handler/format/
level anywhere, no `logging.*` knob, no file, no rotation, and no
Docker `logging:` driver. Python's implicit default applied: root
`WARNING` to stderr, so `info` and `debug` call sites were silently
dropped in production, and the 38 existing call sites split
inconsistently between module loggers and bare `logging.*`.

Worse for tenancy: the stream carried **no tenant, caller, or run_id
at all**. The durable record (`audit_runs`/`audit_items`) was made
tenant-aware in 025/v6, but `run_pipeline` had no `tenant_id`
parameter, so every audit row defaulted to the install tenant (1) —
the tenant filter on `GET /api/audit/recent` only ever returned
install rows.

This change formalises that work as the workflow Phase A SRS
(US-1–US-5, FR-1–FR-15, AC-1.1–AC-15.2), derived from the existing
`platform-logging` draft (PL-01…PL-30, decisions Q1–Q6 recorded
2027-01-01) and its implementation, which landed ahead of the formal
SRS at commits `ea31665` and `68f9be0` on
`agent/enterprise-architect/eywa-438`. The SRS locks the fixed
FR/AC contract for Phase B / BUILD / VERIFY; Phase B will describe
and verify the shipped seams, not re-derive requirements.

## What changes
1. **One configuration definition** (FR-1, FR-2, FR-3, FR-4; PL-01…PL-05):
   `logging.level` / `logging.format` / `logging.file` /
   `logging.max_bytes` / `logging.backup_count` knobs
   (`KB_LOGGING__*`, standard precedence: env → `kb.local.yml` →
   `kb.yml` → defaults), applied by a single idempotent
   `configure_logging()` from every entry point. JSON to stderr by
   default (stdout stays free for the MCP stdio protocol); optional
   `RotatingFileHandler` when `logging.file` is set. Stdlib only.
2. **Event discipline and tenant/run context** (FR-5, FR-6, FR-7, FR-8;
   PL-06…PL-15, PL-19): one logger per module, stable dotted
   `event` names, `contextvars` bound at the MCP, web, scheduler and
   CLI boundaries and by `run_pipeline`, a filter injecting
   `tenant_id`/`tenant_slug`/`run_id`/`trigger`/`source`/`caller`
   into every line. No secrets or payloads. One `http.request`
   record per web/MCP-HTTP request.
3. **Tenant-correct audit rows and visibility** (FR-9, FR-10, FR-11,
   FR-12; PL-16…PL-18, PL-25…PL-30): `run_pipeline(..., tenant_id=...)`
   threaded through the audit calls; `schedules.tenant_id` via
   `apply_v9` (user_version 8 → 9, backfilled from owner accounts);
   audit visibility resolved from `(role, accounts.tenant_id)` in SQL.
   The raw stream stays operator-only; tenants read history from the
   audit API.
4. **Bounded sinks, docs and verification** (FR-13, FR-14, FR-15;
   PL-20, PL-22…PL-24): Docker `json-file` `20m × 5` on the app
   service and `--log-opt` equivalents in `scripts/redeploy.sh`;
   level/format/sink documentation; tests asserting on parsed JSON.

Full requirements: `specs/logging/spec.md` (US-1–US-5, FR-1–FR-15,
AC-1.1–AC-15.2), mirroring `docs/sdlc/EYWA-438-srs.md` with identical
IDs. Decisions Q1–Q6 are carried from the `platform-logging` spec §6
(default `INFO`, JSON everywhere, file knob opt-in only,
`schedules.tenant_id` via `apply_v9`, `20m × 5`, global level only).

## Non-goals
- No log aggregator (Loki/ELK) and no new log table — the stream plus
  `audit_runs`/`audit_items` remain the stores.
- No per-tenant verbosity, handlers, or files (install-global level).
- No change to `keyva-webapp`'s own logging setup, Qdrant, or Neo4j.
- No `logging.yaml` separate file — settings go through the existing
  config layer only.
- Audit retention/pruning is a separate change — audit rows are
  retained (additive-only).
- No architecture detail in Phase A — Phase B derives `design.md`,
  `tasks.md` and `test-cases.md` from this SRS on the same change.

## Impact
- Affected code (already landed, Phase B verifies): new
  `digital_twins/log_setup.py`; entry points in `cli.py`,
  `mcp/__main__.py`, `web/app.py`, `scheduler/loop.py`;
  `ingest/pipeline.py` (tenant param + context binding);
  `state/models.py` (`apply_v9`: `schedules.tenant_id`);
  `config/{knobs,schema}.py`, `config.example.yml`, `.env.example`,
  `docs/configuration.md`; `docker-compose.yml`, `scripts/redeploy.sh`.
- No new dependencies. No API response changes. No schema migration
  beyond the additive `apply_v9`.
- Standing guards stay green: `tests/integration/test_portability.py`
  (T006) and `tests/unit/test_knob_docs.py` (T027).

## Open questions (for Terry)
1. Confirm the implementation-ahead-of-formal-SRS order is acceptable
   and Phase B is a verify/describe pass over `ea31665`/`68f9be0`,
   not a rebuild.
2. Confirm install-global level only (Q6) stands for v1 — per-tenant
   verbosity only if a real need shows up.
