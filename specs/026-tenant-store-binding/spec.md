# 026 — Tenant Store Binding (Query/Mutation Path)

Feature 026. Decision recorded in `options.md`: **Option A** (full store
binding, both transports, full Spec-Kit ceremony).

## Problem

Feature 025 (shipped in 1.0.0, `2cabec4`) wired the per-tenant **data
model** (`tenants` table, `kb-<slug>` / `<slug>` store pair,
`resolve_stores`, install tenant legacy pair `("","")`) and the **auth
contract** (`MCPContext.caller_tenant_id`, per-tenant service tokens).
But the query/mutation path was never re-wired: the five MCP KB bodies
and the web `_handle_kb_search` handler still read the shared
`personal_kb` collection via `qdrant_collection(config)` +
`owner_tag_for(...)`, and `resolve_stores` has zero callers in shipped
retrieval code. `caller_tenant_id` is set by auth but is dead data in
`MCPContext`.

FR-1 ("the query/mutation path must resolve the caller's stores before
any filter") holds at the store layer but not at the retrieval layer.

## User Stories

1. As a service-token principal scoped to a provisioned tenant
   (`kb-pk`, `keyva`), I can run `kb_search` / `kb_chat` / `kb_ingest` /
   `kb_ingest_folder` / `kb_health` and my calls hit **my tenant's**
   `kb-<slug>` collection, not the shared `personal_kb` collection.
2. As a personal-token or session-token caller, I remain on the install
   tenant (id 1), which keeps resolving to the legacy `("","")` pair —
   no migration, no behavior change.
3. As an install-admin on the web UI, I can pass `?tenant=N` to
   `_handle_kb_search` and my search hits tenant N's store; an unknown
   tenant id → 404, a suspended tenant → 403.
4. As a non-admin web caller, the web handler derives my tenant from my
   session (no `?tenant` override allowed) and resolves my store the
   same way.
5. The `owner_tag` filter is kept as a secondary, within-tenant user
   filter in every re-wired body (user isolation inside a tenant).

## Implementation Decisions

- **New shared helper** `digital_twins.tenant_service.resolve_caller_stores(ctx)`
  (composition of the already-shipped `resolve_stores`): takes an
  `MCPContext` (MCP path) or a web adapter
  `types.SimpleNamespace(db=..., caller_tenant_id=...)` (web path —
  single function, the web transport derives the tenant id from its
  session and then passes it), returns `(qdrant_collection,
  neo4j_database)`. Propagates `UnknownTenant` / `SuspendedTenant` so
  the calling body can map to the right status.
- **MCP bodies** — the five KB bodies in `digital_twins/mcp/dispatch.py`
  (`_kb_search_body`, `_kb_chat_body`, `_kb_ingest_body`,
  `_kb_ingest_folder_body`, `_kb_health_body`) resolve the caller's
  store via `resolve_caller_stores` and use the pair in place of the
  global `qdrant_collection(ctx.config)`. Service-token principals
  (tenant N) read `kb-<slug>`; personal/session principals
  (`caller_tenant_id=None`) default to tenant 1 → legacy `("","")`
  bridge. `_kb_chat_body` is a 501-surface (no Qdrant work, out of
  FR-1 scope); the re-wire only verifies it surfaces 404/403
  (via `resolve_caller_stores`) **before** the 501 stub.
- **Web transport** — `web/app.py::_handle_kb_search` resolves the
  caller's tenant: non-admin callers derive it from the session; admin
  callers may override with `?tenant=N`. The handler calls
  `resolve_caller_stores` and uses the pair in place of
  `qdrant_collection(self.server.config)`.
- **Error contract** (Option A D5=b):
  - `UnknownTenant` → 404 `{"error": "unknown_tenant"}`
  - `SuspendedTenant` → 403 `{"error": "tenant_suspended"}`
  - Unreachable Qdrant collection → 503 (existing `QdrantUnavailable`
    path, unchanged).
- `owner_tag` remains a within-tenant user filter; it is distinct from
  (and applied in addition to) the tenant-level store scoping.

## Explicit Non-Goals

- No per-tenant embedding model (the install-global knob governs;
  per-tenant endpoint overrides are out of scope).
- No per-tenant Qdrant host (isolation is by collection name).
- No change to the install tenant's legacy `("","")` pair until T2
  backfill retires it; 026 does not accelerate T2.
- No re-litigation of Q1–Q10 owner decisions; 026 is a *wiring* fix,
  not a *contract* change.
- **No backfill CLI in 026.** The T2 live backfill
  (`digital_twins/backfill.py::backfill_install_tenant`) is already
  shipped; a standalone `digital-twins tenant backfill` command is
  deferred to a later spec.

## Testing Decisions (Constitution Principle III — Test-First)

RED tests are written before any GREEN code (T006 precedent):

- **Wave 1 — `resolve_caller_stores`** (~5 cases): tenant row →
  `(kb-<slug>, <slug>)`; install tenant → `("","")`; unknown → 404
  contract; suspended → 403 contract; unreachable/None conn → 503
  contract.
- **Wave 2 — five MCP KB bodies** (2 cases each: tenant-bound store vs
  install legacy pair): monkeypatch `resolve_stores`, assert the body
  uses the tenant pair for a tenant-2 principal and the legacy pair for
  a personal token; assert `UnknownTenant`/`SuspendedTenant` map to the
  404/403 contract.
- **Wave 3 — web `_handle_kb_search`** (3 cases): session tenant,
  admin `?tenant=N` override, unknown tenant → 404.

Standing guards must stay green: `tests/integration/test_portability.py`
(T006) + `tests/unit/test_knob_docs.py` (T027). Baseline at 1.0.0:
1547 passed / 2 skipped.

## Out of Scope

Backfill CLI; per-tenant embedding endpoints; per-tenant Qdrant hosts;
025 Q1–Q10 re-adjudication; live-data migration (T2 already done).
