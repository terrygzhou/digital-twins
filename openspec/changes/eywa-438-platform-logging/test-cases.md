# Test Cases: EYWA-438 — Platform Logging (Phase B)

Coverage gate: every US and acceptance scenario has ≥1 TC; every TC cites a
US and an AC. Types: unit / integration / contract / e2e. All assertions on
parsed JSON records unless the AC is inspection/demo.

## US-1 — Operator configures logging once

- **TC-US1-01** — US-1, FR-1, AC-1.1, Type: unit.
  Preconditions: shipped config + example files + docs.
  Given the five `logging.*` knobs; When inspected via the config layer;
  Then all resolve with stated defaults (INFO / json / empty / 10000000 / 3)
  and appear in `config.example.yml`, `.env.example`, `docs/configuration.md`.
- **TC-US1-02** — US-1, FR-1, AC-1.2, Type: integration.
  Preconditions: default level INFO. Given `KB_LOGGING__LEVEL=DEBUG` set, no
  code change; When a debug call site runs; Then the debug event appears.
- **TC-US1-03** — US-1, FR-2, AC-2.1, Type: integration.
  Preconditions: CLI, MCP stdio, MCP HTTP, web, scheduler entry points.
  Given each started (subprocess) with an invalid level, then an invalid
  format; When they start; Then each applies the same definition once and
  fails fast with `ValueError` naming the knob.
- **TC-US1-04** — US-1, FR-2, AC-2.2, Type: unit.
  Preconditions: `configure_logging` available. Given two consecutive calls;
  When one event is logged; Then exactly one line is emitted. Given level
  `WARNING`, info/debug are absent; given `DEBUG`, they appear.
- **TC-US1-05** — US-1, FR-2, AC-2.1, Type: integration (edge: stdio purity).
  Preconditions: MCP stdio subprocess. Given a JSON-RPC request; When served;
  Then stdout contains only JSON-RPC (no log lines) and one configure call
  ran for the process.
- **TC-US1-06** — US-1, FR-3, AC-3.1, Type: unit.
  Preconditions: default output. Given sampled default lines; When parsed
  line by line; Then each is one JSON object with timestamp, level, logger,
  event, `service: "digital-twins"` and all six context keys present
  (`null` when unbound).
- **TC-US1-07** — US-1, FR-3, AC-3.2, Type: integration.
  Preconditions: no format override, then `logging.format=console`. Given
  default; When any entry point starts; Then output is JSON. Given console
  explicitly; When started; Then output is human-readable.
- **TC-US1-08** — US-1, FR-4, AC-4.1, Type: unit (rotation proxy).
  Preconditions: `logging.file` set with small `max_bytes` / `backup_count`.
  Given a run exceeding `max_bytes`; When rotation triggers; Then the parent
  directory was created, file count never exceeds `backup_count + 1`, and no
  duplicate stderr lines appear. (Proxy for the bound — no soak run, QA 4.)
- **TC-US1-09** — US-1, FR-4, AC-4.2, Type: inspection.
  Preconditions: no `logging.file`. Given a local run; When inspected; Then
  output goes to stderr only and the working tree stays clean (no `logs/`
  or `*.log` tracked).

## US-2 — Operator finds and filters one attributable stream

- **TC-US2-01** — US-2, FR-5, AC-5.1, Type: unit.
  Preconditions: `digital_twins/` tree. Given an AST/grep scan; When run;
  Then no bare `logging.*` site and no `print()` remain and every call
  site's first argument is a dotted snake_case event name.
- **TC-US2-02** — US-2, FR-5, AC-5.2, Type: inspection.
  Preconditions: golden list in `design.md` §2.4 (23 sites). Given the
  golden list; When each site is checked; Then 16 are `error`, 6 stay
  `warning`, `image.too_large` is `debug`.
- **TC-US2-03** — US-2, FR-6, AC-6.1, Type: integration.
  Preconditions: pipeline run + worker thread + follow-up request. Given one
  run logged end to end; When worker thread logs; Then all lines share one
  `run_id` and tenant and the worker inherits context; the next request
  does not inherit the binding.
- **TC-US2-04** — US-2, FR-6, AC-6.2, Type: unit.
  Preconditions: unbound run, `keyva` run, `keyva` schedule fire. Given each
  logged; When inspected; Then unbound binds null/null (never install),
  `keyva` carries `tenant_slug: "keyva"`, and the tick logs owner caller +
  schedule tenant with install channel scope.
- **TC-US2-05** — US-2, FR-6, AC-6.2, Type: unit (edge: slug resolution).
  Preconditions: `tenant_id` bound without slug, `db` supplied, unknown id.
  Given `bind_log_context(tenant_id=..., db=db)`; When slug lookup runs;
  Then a known id resolves its slug and an unknown id binds null (no
  exception, no install guess).
- **TC-US2-06** — US-2, FR-7, AC-7.1, Type: integration.
  Preconditions: formatter 200-char cap (T-7); sentinel fixture:
  `dtk_sentinel_TOKEN_7f3a9c`, `sk-sentinel-4d2b81`, `?q=sentinel-query-9z`,
  `sentinel-body-payload-55` present in inputs. Given a fixture run; When
  parsed records are inspected; Then no sentinel appears, URLs are paths
  only, and every message is ≤200 chars (with `…[truncated]` when capped).
- **TC-US2-07** — US-2, FR-7, AC-7.2, Type: inspection.
  Preconditions: 200-item ingest. Given a 200-item ingest; When logs are
  counted; Then there is no per-item `info` line; per-item failures are
  `debug` or audit rows.
- **TC-US2-08** — US-2, FR-8, AC-8.1, Type: integration.
  Preconditions: web and MCP-HTTP servers. Given one request each; When
  served; Then exactly one `http.request` JSON line per request (method,
  path only, status, duration) with no duplicate text access line.
- **TC-US2-09** — US-2, FR-8, AC-8.2, Type: unit.
  Preconditions: scheduler status server. Given health probes; When served;
  Then no per-request record is emitted.

## US-3 — A tenant sees their own audit history only

- **TC-US3-01** — US-3, FR-9, AC-9.1, Type: integration.
  Preconditions: pipeline run with a non-install tenant. Given a run
  completes; When audit rows are read; Then the audit run and every audit
  item carry that tenant.
- **TC-US3-02** — US-3, FR-9, AC-9.2, Type: integration (edge: delete).
  Preconditions: MCP, web, scheduler, CLI call sites; a tenant to suspend
  and delete. Given runs via each call site; When audited, then the tenant
  is suspended and deleted; Then each call site passed the resolved tenant
  (not install default) and audit rows survive both lifecycle events.
- **TC-US3-03** — US-3, FR-10, AC-10.1, Type: integration.
  Preconditions: user_version-8 database with schedules whose owners hold
  Keycloak-mirrored, multi-tenant, and unresolvable accounts. Given
  migration to v9; When `apply_v9` runs; Then all schedules are preserved
  and stamped by the preference rule (Keycloak-mirrored > lowest tenant id
  > install); re-running is a no-op.
- **TC-US3-04** — US-3, FR-10, AC-10.2, Type: integration.
  Preconditions: `keyva` account. Given a schedule created for `keyva`;
  When created and fired; Then creation stores `keyva` and the fire uses
  the stored value with no runtime lookup.
- **TC-US3-05** — US-3, FR-11, AC-11.1, Type: integration.
  Preconditions: `keyva` admin, install admin, non-admin. Given `keyva`
  admin with `?tenant=<install>`, install admin with `?tenant=<keyva>`,
  non-admin; When audit history is requested; Then `keyva` admin sees only
  `keyva` rows, install admin only `keyva` rows, non-admin gets 403.
- **TC-US3-06** — US-3, FR-11, AC-11.2, Type: inspection.
  Preconditions: newer rows from another tenant present. Given the audit
  query; When inspected and run for a tenant; Then SQL filters
  `WHERE tenant_id = ?` and returns zero rows from any other tenant.
- **TC-US3-07** — US-3, FR-12, AC-12.1, Type: inspection.
  Preconditions: web routes. Given route inspection and a non-install
  caller asking for log history; When inspected; Then no route returns raw
  log lines; history comes from the audit API only.
- **TC-US3-08** — US-3, FR-12, AC-12.2, Type: integration.
  Preconditions: install admin viewing another tenant's audit. Given the
  request; When history is served; Then exactly one
  `audit.cross_tenant_view` line names caller and target tenant.

## US-4 — Operator deploys with bounded, documented logs

- **TC-US4-01** — US-4, FR-13, AC-13.1, Type: inspection.
  Preconditions: `docker-compose.yml`, `scripts/redeploy.sh`. Given
  `docker compose config` rendered and the script inspected; When checked;
  Then the app service shows `max-size: "20m"` / `max-file: "5"` and the
  script passes `--log-opt max-size=20m --log-opt max-file=5`.
- **TC-US4-02** — US-4, FR-13, AC-13.2, Type: inspection (proxy).
  Preconditions: AC-4.1 rotation proxy green. Given the bounds in both
  paths; When inspected; Then the app container's logs stay bounded at
  100 MiB (inspection + small-`max_bytes` rotation proxy, not a soak run)
  and Qdrant/Neo4j keep image defaults.
- **TC-US4-03** — US-4, FR-14, AC-14.1, Type: inspection.
  Preconditions: configuration doc + README. Given inspection; When read;
  Then knob rows, level table and watch commands (including a debug-level
  example) are all present.
- **TC-US4-04** — US-4, FR-14, AC-14.2, Type: demo (scripted operator task).
  Preconditions: new operator with only the docs, no source access. Given
  the task "enable debug logging for one run"; When attempted from the docs
  alone; Then a debug event is visible and no source file was opened.

## US-5 — Developer verifies logging behaviour on parsed records

- **TC-US5-01** — US-5, FR-15, AC-15.1, Type: unit/integration.
  Preconditions: logging test suite. Given the suite runs; When asserted on
  parsed JSON; Then level filtering, context propagation (including a
  worker thread), idempotency, tenant threading and stdio purity are all
  asserted on parsed records.
- **TC-US5-02** — US-5, FR-15, AC-15.2, Type: integration.
  Preconditions: full test suite. Given the full suite runs; When complete;
  Then it passes, including T006 portability and T027 knob-documentation
  guards.
