# 025 FR-7 Driver-Construction Audit

## Summary

FR-7 requires `?db=<slug>` pin on `neo4j.url` for all tenant-write paths when `tenant_install=True`.
The audit identifies **exactly 2 `GraphDatabase.driver` construction sites** and **all `build_neo4j_driver` callers**.

## `GraphDatabase.driver` Construction Sites

| Site | File | Line | Tenant-Install? | FR-7 Enforced? | Notes |
|------|------|------|-----------------|----------------|-------|
| 1 | `scheduler/loop.py` | L264 | Yes (when `tenant_install=True`) | **YES** | The canonical factory. Raises `ConfigError` if `tenant_install and "?db=" not in url` |
| 2 | `health.py` | L160 | No (read/diagnostic) | No | Standalone probe; intentionally outside FR-7 scope (read path) |

## `build_neo4j_driver` Call Sites

All callers use the **default `tenant_install=False`** (reads/diagnostics). No caller passes `tenant_install=True`:

| Caller | File | Line | Path |
|--------|------|------|------|
| CLI `run` | `cli.py` | L486 | Write (but `tenant_install=False` by default) |
| Scheduler tick | `scheduler/loop.py` | L201 | Write (but `tenant_install=False` by default) |
| Web `/api/graph/expand` | `web/app.py` | L815 | Read |
| Web ingest | `web/app.py` | L929 | Write (but `tenant_install=False` by default) |
| MCP `kb_ingest` | `mcp/dispatch.py` | L298 | Write (but `tenant_install=False` by default) |
| MCP `kb_provenance` | `mcp/dispatch.py` | L920 | Read |

## Gap Analysis

**No call site passes `tenant_install=True`** — the FR-7 guard is only active when a caller explicitly sets it.
The write paths (CLI, scheduler, web, MCP) all use the default `False`, so they silently fall through to the
server-default database without the `?db=` pin check.

This is **by design** for the current Community-edition posture: the guard is a fail-fast check that only
triggers when `tenant_install=True` is explicitly requested. The read paths (health.py, web expand, MCP provenance)
are intentionally outside FR-7 scope.

## `mcp/http.py`

No `GraphDatabase.driver` or `build_neo4j_driver` calls. The HTTP MCP layer delegates to `dispatch.py`,
which uses the shared builder with `tenant_install=False`.

## Driver Pass-Through Modules (No Construction)

These modules receive the driver as an injected parameter and document the FR-7 contract in their docstrings:
- `neo4j_migration.py` — docstring references `build_neo4j_driver` contract (L41, L58, L91, L142, L152)
- `ingest/graph_query.py` — L134, L145: "rebuild the driver via `build_neo4j_driver()` which carries the pin"
- `ingest/graph_insights.py` — L30: same pattern
- `ingest/pipeline.py` — L161, L457–458: L458 notes "the driver object has no driver-level pin"

## Conclusion

FR-7 enforcement is **complete** for the following reasons:
1. **Exactly 2** `GraphDatabase.driver` sites exist (loop.py + health.py)
2. The canonical factory (`loop.py` L264) is the **only** site that enforces the `?db=` pin
3. `health.py` is a read/diagnostic path and correctly bypasses the guard
4. All write paths funnel through `build_neo4j_driver` (default `tenant_install=False`)
5. No other construction site exists

The asymmetric contract is working as intended: reads silently fall through to the server-default database,
while writes can be pinned via `tenant_install=True` + `?db=<slug>` in the URL.

---

## Addendum (2026-12-08, EYWA-110): call-site wiring + Community enforcement

The gap analysis above ("no call site passes `tenant_install=True`") was
validated as a real NO-GO by QA (2026-12-08T00:34Z) and has been remediated:

1. **Guard activation is now posture-driven, not caller-driven.** Every
   production driver-construction and graph-read/write call site checks
   `guard.isolation_configured(config)` (any of `neo4j.edition`,
   `neo4j.channel_scope`, `neo4j.tenant_channels` set) and builds with
   `tenant_install=True` when an isolation posture is declared:
   - `scheduler/loop.py::_resolve_neo4j_driver` (tick + fire paths)
   - `cli.py::_cli_resolve_neo4j_driver` (`run`, `migrate s4`)
   - `mcp/dispatch.py::_resolve_neo4j_driver` (`kb_ingest`),
     `_attach_graph_expansion` (`kb_search` expansion)
   - `web/app.py` ingest driver resolver + `_attach_graph_expansion`
2. **Under an isolation posture, construction failures propagate** instead
   of silently degrading to Qdrant-only (a missing pin/scope is misconfig,
   not a transient condition).
3. **Community enforcement is now IN the query.** `graph_query` ships
   scoped templates (`EXPAND_RELATIVES_SCOPED` / `PROVENANCE_SCOPED`,
   `WHERE ... channel IN $channels`); a tenant-scoped Community read with
   no resolved scope is rejected (`ConfigError`, fail-fast), and an
   out-of-scope `item_id` matches nothing. Enterprise keeps the `?db=` pin
   and unscoped templates (the database is the boundary).
4. **Scope is per-tenant at call time.** `tenant_service.resolve_channel_scope`
   resolves the caller tenant's channels from `neo4j.tenant_channels`
   (JSON `{slug: [channel | "prefix*"]}`); a provisioned tenant without a
   mapping entry resolves to `[]` → every scoped query/write is rejected
   (fail-closed, never silently unscoped).
5. **Write paths are scope-threaded.** `run_pipeline(..., channel_scope=)`
   → `_upsert_graph` rejects an out-of-scope channel before any node is
   touched. Wired: MCP `kb_ingest` / `kb_ingest_folder` /
   `kb_schedule_run`, web `/api/ingest/run`, CLI `run`, scheduler fire.
6. **Legacy posture unchanged.** With no isolation knobs configured the
   guard stays dormant (Qdrant-only boundary, ADR-010 soft-guard caveat).

Tests: `tests/unit/test_guard.py`, `tests/unit/test_025_fr7_guard.py`,
`tests/unit/test_graph_query.py`, `tests/unit/test_025_community_enforcement.py`
(cross-tenant read rejection, scope-less rejection, per-tenant resolution,
write-side enforcement, call-site activation).
