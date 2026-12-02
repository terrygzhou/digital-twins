# 026 — Task List

Feature 026 — Tenant Store Binding. Keep checkboxes in sync with commits
(SDD ledger-first; see `.superpowers/sdd/026-tenant-store-binding/progress.md`).

## T1 — Shared helper `resolve_caller_stores`

- [x] T1.1 RED: 5 test cases in `tests/unit/test_tenant_store_binding.py`
  (provisioned tenant row → `("kb-kb-pk", "kb-pk")`; install tenant →
  `("","")`; unknown tenant id → `UnknownTenant`; suspended status →
  `SuspendedTenant`; None/absent conn → `QdrantUnavailable`).
- [x] T1.2 GREEN: implemented `resolve_caller_stores(ctx)` in
  `digital_twins/tenant_service.py` as composition of
  `resolve_stores(ctx.db, ctx.caller_tenant_id or 1)`; propagates
  `UnknownTenant`, `SuspendedTenant`, and `QdrantUnavailable`.
  (Unit test passes: 5 passed. Uncommitted in working tree, lands with 026 wave).

## T2 — Five MCP KB bodies (`digital_twins/mcp/dispatch.py`)

- [x] T2.1 RED: test cases for MCP bodies:
  - `_kb_search_body`: tenant-2 principal queries `kb-<slug>`, personal token queries default collection.
  - `_kb_ingest_body` & `_kb_ingest_folder_body`: verify `merged_cfg["qdrant"]["collection"]` is set to tenant collection.
  - `_kb_chat_body`: out of FR-1 scope (501-surface, no Qdrant work).
    Verify the body surfaces 404/403 (via `resolve_caller_stores`)
    **before** returning the 501 stub.
  - `_kb_health_body`: verify tenant check mapping.
- [x] T2.2 GREEN: each body resolves `(tenant_collection, tenant_database)`
  via `resolve_caller_stores` **before** any Qdrant/Neo4j work;
  applies empty-string fallback (`tenant_collection or qdrant_collection(...)`);
  `owner_tag` filter kept as within-tenant user filter;
  `UnknownTenant`/`SuspendedTenant` map to 404/403 error contract.

## T3 — Web transport (`digital_twins/web/app.py`)

- [x] T3.1 RED: 3 cases for `_handle_kb_search` — session tenant from `accounts`,
  admin `?tenant=N` override, unknown tenant → 404.
- [x] T3.2 GREEN:
  - Update `_dispatch_rest` to pass `query` to `_handle_kb_search(caller_email, query)`.
  - Handler resolves tenant (non-admin: account tenant via DB lookup; admin: `?tenant=N` override, int-parse, 400 on non-int).
  - Calls `resolve_caller_stores` with context adapter; maps 404/403.
  - Uses `tenant_collection or qdrant_collection(self.server.config)` (empty-string fallback).
  - Preserves `owner_tag` filter.

## T4 — Regression gate + task sync

- [x] T4.1 Full `pytest` run: 1547 baseline + new tests, 0 failures;
  `tests/integration/test_portability.py` + `tests/unit/test_knob_docs.py`
  green.
- [x] T4.2 `.specify/feature.json` → `specs/026-tenant-store-binding`;
  create `.superpowers/sdd/026-tenant-store-binding/progress.md`.
- [x] T4.3 Commit: mark all checkboxes; sync the SDD ledger.
