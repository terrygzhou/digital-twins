# EYWA-438 — Architecture Solution: Platform Logging (Phase B)

**Phase:** B (Architecture Solution) · **Status:** Derived from approved
Phase A SRS `docs/sdlc/EYWA-438-srs.md` @ `b995020` (5 US / 15 FR / 30 AC,
identical IDs throughout).
**Nature of this pass:** verify/describe, not rebuild — Terry's ruling:
describe and verify the shipped commits `ea31665` + `68f9be0` (already
ancestors of `b995020`, so CE finding 1 needs no bring-in). One real delta:
the formatter-level truncation guard (T-7). All other tasks verify.
**OpenSpec source:** `openspec/changes/eywa-438-platform-logging/`
(`design.md` + `tasks.md` + `test-cases.md`). The `openspec` CLI is not
installed in this runtime — hand-authored in the standard layout;
`openspec validate eywa-438-platform-logging` to run when available.

## 1. Solution overview

One config definition, applied once per process from every entry point,
producing one JSON stream (stderr by default, optional rotating file)
whose every record carries tenant/caller/run context; audit rows carry
the resolved tenant; Docker storage is bounded in both deployment paths.
Traceability (full table in `design.md` §0):

| US | FR / AC | HLD | LLD | Task | TC |
|---|---|---|---|---|---|
| US-1 | FR-1 / AC-1.1–1.2 | config layer | knobs | T-1 | TC-US1-01, 02 |
| US-1 | FR-2 / AC-2.1–2.2 | one definition | `configure_logging` + entry points | T-2 | TC-US1-03, 04, 05 |
| US-1 | FR-3 / AC-3.1–3.2 | record schema | formatters | T-3 | TC-US1-06, 07 |
| US-1 | FR-4 / AC-4.1–4.2 | sinks | rotating file handler | T-4 | TC-US1-08, 09 |
| US-2 | FR-5 / AC-5.1–5.2 | event discipline | golden list (§2.4) | T-5 | TC-US2-01, 02 |
| US-2 | FR-6 / AC-6.1–6.2 | context binding | contextvars + filter | T-6 | TC-US2-03, 04, 05 |
| US-2 | FR-7 / AC-7.1–7.2 | secrecy guard | truncation guard + sentinel fixture | T-7 | TC-US2-06, 07 |
| US-2 | FR-8 / AC-8.1–8.2 | access record | `http.request` handlers | T-8 | TC-US2-08, 09 |
| US-3 | FR-9 / AC-9.1–9.2 | tenant threading | `run_pipeline` + audit helpers | T-9 | TC-US3-01, 02 |
| US-3 | FR-10 / AC-10.1–10.2 | migration | `apply_v9` + `account_tenant_id` | T-10 | TC-US3-03, 04 |
| US-3 | FR-11, FR-12 / AC-11.1–12.2 | visibility / operator-only | audit query | T-11 | TC-US3-05–08 |
| US-4 | FR-13 / AC-13.1–13.2 | bounded sinks | Docker bounds | T-12 | TC-US4-01, 02 |
| US-4 | FR-14 / AC-14.1–14.2 | docs | configuration doc / README | T-13 | TC-US4-03, 04 |
| US-5 | FR-15 / AC-15.1–15.2 | parsed-record tests | logging test suite | T-14 | TC-US5-01, 02 |

Review dispositions: CE PASS (verify pass confirmed); QA CONCERNS all
pinned (AC-7.1 sentinel + bound, AC-5.2 golden list, AC-13.2/AC-4.1
rotation proxy, subprocess entry-point harness); SAFETY CONCERNS all
recorded (install-global trade-off, retention, operator-only by control);
LEGAL CONCERNS all closed (§2.6 privacy decisions).

## 2. HLD

**Context (C4 L1).** Entry points (CLI, MCP stdio/HTTP, web, scheduler)
load config and call `log_setup.configure_logging` once. The stream goes
to stderr (Docker `json-file` driver, `20m × 5`) or an opt-in rotating
file; audit rows go to SQLite `state.db`. Full diagram: `design.md` §1.1.

**Components (C4 L2).** Config layer (`knobs.py` + `schema.get`) owns the
five `logging.*` knobs; `log_setup.py` owns handler, formatters, context
filter and bind/clear; `ingest/pipeline.py::run_pipeline` binds context
and threads `tenant_id` into audit calls; `state/models.py::apply_v9`
adds `schedules.tenant_id`; web audit handlers resolve visibility from
`(role, accounts.tenant_id)` in SQL. Full diagram: `design.md` §1.2.

**Tech choices.** Stdlib `logging` only (no new dependency, T006);
`contextvars` + root filter for context injection; JSON Lines to stderr
(stdout free for MCP JSON-RPC); `RotatingFileHandler` when
`logging.file` is set; install-global level (Q6 — conscious trade-off:
one tenant's DEBUG exposes all tenants' diagnostics; per-tenant verbosity
only on real need). Flow, NFR approach and risks: `design.md` §1.4–1.8.

**Privacy / retention decisions (Legal 1, 3, 4).** PII inventory: caller
email, tenant slug, source/trigger labels (stream); `scheduled_by` +
trigger (audit). Stream = operator/Docker diagnostics only, bounded by
rotation; audit rows = tenant-visible record, **retained on tenant
suspend/delete (keep-for-audit)**, pruned only by a future change.
No new tenant *registry* fields — only `schedules.tenant_id`. FR-10
backfill is a one-off migration assumption, not a rule for new schedules.

## 3. LLD

Per-component detail is in `design.md` §2 (signatures, contracts, errors,
state, config, failure handling). Highlights:

- **`configure_logging(cfg)`** (`log_setup.py:184`): fail-fast level/format
  validation naming the knob; replaces `_dt_managed` handlers (idempotent);
  stderr or `RotatingFileHandler` with parent-dir creation; sets root level
  and `_ContextFilter`.
- **Formatters:** `_JsonFormatter` — timestamp/level/logger/event/
  `service: "digital-twins"` + six context fields always present, optional
  method/path/status/duration_ms, traceback. `_ConsoleFormatter` is the
  explicit debug override. **Delta (T-7):** both cap `message` at 200
  chars with a `…[truncated]` marker.
- **Context:** six contextvars, bind-only-non-None, slug resolved from
  `tenants` when only `tenant_id` + `db` given (unknown → null, never
  install), cleared in `try/finally`; worker threads via `copy_context()`.
- **Golden list (AC-5.2):** 23 `.warning(` sites frozen with expected
  levels — 16 `error`, 6 `warning`, 1 `debug` (`image.too_large`).
  Full table: `design.md` §2.4.
- **`apply_v9`** (`state/models.py:512`): additive column + per-owner
  backfill via `account_tenant_id` (Keycloak-mirrored > lowest tenant id
  > install); idempotent. Schedule creation stamps creator tenant; fires
  use the stored value.
- **`http.request`:** one JSON record per web/MCP-HTTP request, path only;
  scheduler status server silent.

## 4. Task plan

Ordered T-1…T-14 in `openspec/changes/eywa-438-platform-logging/tasks.md`
(verify tasks first, T-7 guard delta after T-3, full suite last). No human
input needed; `openspec validate` waits for the CLI. Build/verify consume
`docs/sdlc/EYWA-438-test-cases.md` (identical to the change's
`test-cases.md`).
