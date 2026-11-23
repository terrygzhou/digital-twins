# 026 — FR-1/FR-4 Gap Analysis & Wiring Decision

## 1. Classification

The global Qdrant collection on the Web KB read path is **not a T024 regression** —
it is a **spec-wide FR-1/FR-4 gap** (FR-1: "the query/mutation path must resolve the
caller's stores before any filter"; FR-4: "the owner_tag filter is a
within-tenant user filter, distinct from and applied in addition to tenant-level store
scoping"). The gap is symmetric with the MCP `kb_search` path: both transports still
read the shared `personal_kb` collection via `qdrant_collection(config)` +
`owner_tag_for(...)`, and `resolve_stores` has zero callers in shipped retrieval code.

Shipping this state was **spec-permissible under T024** (NFR-13: no host paths / no
config defaults in shipped code; the legacy `("","")` bridge is already encoded in
`resolve_stores`). The follow-up that closes the FR-1/FR-4 gap is **spec 026**.

## 2. Evidence Audit

| # | Claim (from web-kb-tenant T024 verdict) | Code location | Status |
|---|---|---|---|
| E1 | `resolve_caller_stores` docstring overstates usage: "Shared helper for the MCP dispatch bodies and the web KB search surface" | `digital_twins/tenant_service.py` L268-296 | **Confirmed.** Grep for `resolve_caller_stores` returns 34 matches — all in `specs/026-*` docs, the definition itself (uncommitted working tree diff), and `tests/unit/test_tenant_store_binding.py` (5 tests passing in working tree). Zero production call sites. |
| E2 | `_kb_search_body` (MCP) reads the shared collection | `digital_twins/mcp/dispatch.py` L858 `coll = qdrant_collection(ctx.config)`; L862-863 `Filter(must=[FieldCondition(key="meta.owner_tag", ...)])` | **Confirmed.** `caller_tenant_id` is set by auth but is dead data in `MCPContext`; no body consumes it. |
| E3 | Web transport has no tenant binding | `digital_twins/web/app.py` L720-814 `_handle_kb_search`; L747 `owner_tag = owner_tag_for(caller_email)`; L781 `qdrant_collection(self.server.config)` | **Confirmed.** Zero references to `verify_service_token`, `resolve_stores`, `resolve_caller_stores`, or `caller_tenant_id` in `web/app.py`. The only gate is `verify_session` (L259, L391) returning `caller_email`. |
| E4 | Web and MCP KB read paths are symmetric | Both use `qdrant_collection(config)` + `owner_tag_for(caller_email)` | **Confirmed.** Identical pattern on both transports. |
| E5 | No `web.md` contract entry mandates per-tenant binding; `mcp.md` deviations note only unregistered `kb_tenant_*` tools | `specs/026-tenant-store-binding/options.md` L18-21; `mcp.md` (004) deviations section | **Confirmed.** No existing contract requires the wiring; the gap is known but documented as a follow-up, not a regression. |

## 3. Current State: Five MCP KB Bodies

From `digital_twins/mcp/dispatch.py`:

| Body | Line | Collection source | Tenant resolution |
|---|---|---|---|
| `_kb_search_body` | L752 | `qdrant_collection(ctx.config)` (L858) | **None** — `caller_tenant_id` unused |
| `_kb_chat_body` | L936 | N/A (501-surface; no Qdrant call) | N/A |
| `_kb_ingest_body` | L998 | `_resolve_qdrant_factory(merged_cfg)` (L1134) | **None** — tenant id not passed to pipeline |
| `_kb_ingest_folder_body` | L1213 | `_resolve_qdrant_factory(merged_cfg)` (L1321) | **None** |
| `_kb_health_body` | L1440 | `_health_mod.run_health_checks(ctx.config)` (L1469) | **None** — health checks read config-level knobs |

Note: `_kb_chat_body` is a 501-surface (007-R2) — no Qdrant/embedding work — so it
is not affected by FR-1/FR-4 in practice. The four bodies that **do** touch
Qdrant/Neo4j are `_kb_search_body`, `_kb_ingest_body`,
`_kb_ingest_folder_body`, and `_kb_health_body`.

## 4. Current State: Web `_handle_kb_search`

`digital_twins/web/app.py` L720-814:

- L747: `owner_tag = owner_tag_for(caller_email)` — within-user filter only
- L750: `client = self._qdrant_client()` — Qdrant transport
- L765: `self._pooled_embedder()([query])` — embedding
- L781: `qdrant_collection(self.server.config)` — **global collection**, no
  tenant binding on the web transport.
- L784: `Filter(must=[FieldCondition(key="meta.owner_tag", match=MatchValue(value=owner_tag))])`
  — within-user filter only (owner_tag from L747).

The handler does **not** call `resolve_caller_stores` or `resolve_stores`. There is
no tenant resolution on the web transport.

## 5. The Wiring Decision

The helper `resolve_caller_stores(ctx)` (`tenant_service.py` L268-296) is:

```python
def resolve_caller_stores(ctx) -> tuple[str, str]:
    if ctx.db is None:
        raise QdrantUnavailable("ctx.db is None")
    tenant_id = ctx.caller_tenant_id or 1
    return resolve_stores(ctx.db, tenant_id)
```

It is **dead code with an overstated docstring**. Two options:

### Option A — Wire it in now (026 T2/T3)

Rewire the four Qdrant/Neo4j-touching MCP bodies and the web handler to call
`resolve_caller_stores` before any Qdrant/Neo4j work. This is exactly 026 T2 + T3.
The docstring becomes accurate on landing.

**Effort:**
- T2: 4 bodies × (resolve_caller_stores call + exception mapping +
  collection arg swap / pipeline config injection) ≈ 1-2 hours
- T3: web handler (query-param threading + session tenant lookup +
  resolve_caller_stores + collection arg swap + 404/403 mapping) ≈ 1 hour
- Test waves: 8+2 cases ≈ 1-2 hours
- **Total: ~3-5 hours**

### Critical Implementation Caveats for Option A

1. **Empty-String Sentinel Fallback (`("", "")`)**:
    `state/models.py` L224-235 `_INSTALL_TENANT` seeds `id=1` with empty
    string stores (`""`). `resolve_caller_stores` returns `("", "")` for
    install tenant / default callers. Qdrant rejects empty collection
    names, so any consumer MUST apply the fallback:
   ```python
   effective_coll = tenant_collection or qdrant_collection(ctx.config)
   effective_db = tenant_database or "neo4j"
   ```
2. **Ingest Bodies Delegation**:
    `_kb_ingest_body` and `_kb_ingest_folder_body` delegate to
    `run_pipeline(merged_cfg, ...)`; inside, `pipeline.py` L231 resolves
    the target via `qdrant_collection(cfg)`. To bind ingest to the
    tenant collection, the body must set
    `merged_cfg["qdrant"]["collection"] = effective_coll` before
 3. **Web Query String Routing**:
    In `digital_twins/web/app.py` L292, `_dispatch_rest` currently calls
    `self._handle_kb_search(caller_email)` without the `query` argument. `_dispatch_rest`
    must pass `query` so `_handle_kb_search(caller_email, query)` can parse `?tenant=N`.
   can parse `?tenant=N` for admin callers.
4. **Context Adapter for Web**:
   `resolve_caller_stores(ctx)` expects an object with `.db` and `.caller_tenant_id`.
   Web callers can pass a lightweight adapter (e.g. `types.SimpleNamespace(db=self.server.db, caller_tenant_id=tenant_id)`).

### Option B — Soften the docstring, defer wiring

Change L271 from "Shared helper for the MCP dispatch bodies and the web KB
search surface" to "Intended for the MCP dispatch bodies and the web KB
search surface (pending 026 T2/T3)". No code change; the docstring matches
reality; 026 T2/T3 close the gap later.

**Effort:** ~10 minutes.

## 6. Recommendation

**Option A** — wire it in now.

Rationale:
1. The docstring is correct about *intent*; the code just hasn't caught up.
   Once 026 T2/T3 land, the docstring is accurate with no further edits.
2. The FR-1/FR-4 gap is the only remaining retrieval-layer gap in multi-tenancy.
   Shipping 026 closes it; deferring leaves a known isolation hole (cross-tenant
   data visible in the shared collection, filtered only by `owner_tag`).
3. The helper is already implemented and tested (5 cases in `tests/unit/test_tenant_store_binding.py`
   passing in the working tree); T1 code is complete and ready to commit. T2/T3/T4 are the remaining work.
4. NFR-13 is not violated — the helper reads the `tenants` row via the state DB,
   same pattern as `resolve_stores`; no new host paths.

## 7. Action Items (026 T1/T2/T3/T4)

- [ ] **T1** — Commit existing implementation of `resolve_caller_stores` and its
  5 unit tests in `tests/unit/test_tenant_store_binding.py`.
- [ ] **T2** — Rewire MCP KB bodies in `digital_twins/mcp/dispatch.py`:
  - Call `resolve_caller_stores(ctx)` and map `UnknownTenant` → 404, `SuspendedTenant` → 403.
  - In `_kb_search_body`: use `tenant_collection or qdrant_collection(ctx.config)`. Keep `owner_tag` filter.
  - In `_kb_ingest_body` / `_kb_ingest_folder_body`: inject `merged_cfg["qdrant"]["collection"] = tenant_collection or qdrant_collection(merged_cfg)` prior to `run_pipeline`.
  - In `_kb_chat_body`: 501-surface (007-R2) — no Qdrant/embedding work; out of FR-1/FR-4 scope.
  - In `_kb_health_body`: check tenant store status / pass tenant collection to health check.
- [ ] **T3** — Rewire `_handle_kb_search` in `digital_twins/web/app.py`:
  - Update `_dispatch_rest` to pass `query` to `_handle_kb_search(caller_email, query)`.
  - Resolve caller's tenant: non-admin → session's tenant via `accounts` table; admin → `?tenant=N` override (int-parse, 400 on non-int).
  - Call `resolve_caller_stores` with adapted context; map 404/403.
  - Use `tenant_collection or qdrant_collection(self.server.config)`. Keep `owner_tag` filter.
- [ ] **T4** — Regression gate: full `pytest` (1547 baseline + new tests, 0
  failures); `tests/integration/test_portability.py` + `tests/unit/test_knob_docs.py`
  green; `.specify/feature.json` → `specs/026-tenant-store-binding`; commit +
  SDD ledger sync.

## 8. Contract Documentation

Add a "As-built deviations" note to `mcp.md` (004) or create a `web.md` contract
entry documenting that KB vector reads remain global-collection +
`owner_tag`-filtered until 026 T2/T3 land. This closes the documentation gap
that web-kb-tenant flagged.
