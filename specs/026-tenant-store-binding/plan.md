# 026 — Implementation Plan

Feature 026 — Tenant Store Binding. Tech stack unchanged from 1.0.0:
Python 3.12, standard library + `qdrant-client` + `neo4j` (runtime),
`pytest` (unit + integration). No new dependencies.

## Conventions

- **Test-First** (Constitution III): RED tests land in the same commit
  wave as their GREEN, per T006/T027 precedent.
- **No host paths** (NFR-13): the helper reads the `tenants` row via
  the state DB (same pattern as `resolve_stores`); the Qdrant
  collection name is a string, not a host path.
- **Zero-regression gate**: full `pytest` suite (1547 baseline) + the
  two standing guards (`tests/integration/test_portability.py` T006,
  `tests/unit/test_knob_docs.py` T027) must stay green at each commit.

## Step 1 — Shared helper `resolve_caller_stores`

`digital_twins/tenant_service.py`: new public function

```python
def resolve_caller_stores(ctx) -> tuple[str, str]:
    """Return ``(qdrant_collection, neo4j_database)`` for the caller.

    ``ctx`` is an ``MCPContext`` (MCP path).  The tenant id is taken
    from ``ctx.caller_tenant_id``; ``None`` (personal / session
    principals) resolves to the install tenant (id 1) → the legacy
    ``("","")`` bridge.  Propagates :class:`UnknownTenant` (→ 404)
    and :class:`SuspendedTenant` (→ 403) so the calling body can map
    to the right status.
    """
```

- Uses `ctx.db` (the state-DB connection already carried on the
  context) + `ctx.caller_tenant_id` (1 if `None`).
- Composition: `resolve_stores(ctx.db, ctx.caller_tenant_id or 1)`.
- No new I/O; one SELECT per call (already shipped, already tested).
- **Empty-string sentinel contract**: Install tenant (id 1) returns `("", "")`.
  Consumers must apply the fallback:
  `coll = tenant_collection or qdrant_collection(ctx.config)`
  `database = tenant_database or "neo4j"`
  because Qdrant rejects empty collection names.

Web-side callers get the equivalent by passing an adapter object
(e.g. `types.SimpleNamespace(db=self.server.db, caller_tenant_id=tenant_id)`) —
keep the helper a single source of truth: same function, the web transport
resolves its tenant from session / `?tenant=N` and then calls it with that id.

## Step 2 — Five MCP KB bodies (`digital_twins/mcp/dispatch.py`)

For each of `_kb_search_body`, `_kb_chat_body`, `_kb_ingest_body`,
`_kb_ingest_folder_body`, `_kb_health_body`:

- After `ctx.db` is resolved (fail-closed `config_not_loaded` guard
  unchanged), call `resolve_caller_stores(ctx)` and capture
  `(tenant_collection, tenant_database)` **before** any Qdrant /
  Neo4j work.
- Map exceptions to the error contract:
  - `UnknownTenant` → `{"ok": False, "error": {"code":
    "unknown_tenant", ...}}` (auth maps to 404)
  - `SuspendedTenant` → `{"ok": False, "error": {"code":
    "tenant_suspended", ...}}` (auth maps to 403)
- Store resolution & injection per body:
  - `_kb_search_body`: use `tenant_collection or qdrant_collection(ctx.config)`.
    The `owner_tag` filter (`meta.owner_tag = owner_tag_for(
    ctx.caller_email)`) **stays** — it is now the within-tenant user
    filter on top of the tenant-level store scoping.
  - `_kb_ingest_body` / `_kb_ingest_folder_body`: inject
    `merged_cfg["qdrant"]["collection"] = tenant_collection or qdrant_collection(merged_cfg)`
    prior to calling `run_pipeline(merged_cfg, ...)` so pipeline writes
    to the caller's collection.
  - `_kb_chat_body`: validate tenant status via `resolve_caller_stores`
    (propagating 404/403) before returning the 501 `not_implemented` response.
  - `_kb_health_body`: pass tenant store info or evaluate collection health for
    the tenant collection.
- Service-token principals: `caller_email` may be `None`; the
  `owner_tag` filter then resolves to the install-global tag / no-op
  (existing `owner_tag_for(None)` behavior) — unchanged from 1.0.0,
  the tenant store scoping is what carries the isolation.

## Step 3 — Web transport (`digital_twins/web/app.py`)

`_handle_kb_search` (L720):

- Update `_dispatch_rest` (L292) to pass `query` to `self._handle_kb_search(caller_email, query)`.
- Resolve the caller's tenant:
  - Non-admin → session's tenant via `SELECT tenant_id FROM accounts WHERE email = ?`.
  - Admin → `?tenant=N` query override (int-parse, 400 on non-int); falls back to account's tenant.
- Call `resolve_caller_stores` with an adapter context; map
  `UnknownTenant` → 404 `{"error": "unknown_tenant"}`,
  `SuspendedTenant` → 403 `{"error": "tenant_suspended"}`.
- Replace `qdrant_collection(self.server.config)` (L781) with
  `tenant_collection or qdrant_collection(self.server.config)`.
  The `owner_tag` filter (`owner_tag_for(caller_email)`, L747) stays.

## Step 4 — Test waves

- **Wave 1** `tests/unit/test_tenant_store_binding.py`: 5 RED cases
  for `resolve_caller_stores` (tenant row, install pair, unknown →
  404, suspended → 403, None-conn → 503).
- **Wave 2** (same file, or `tests/unit/test_dispatch_tenant_binding.py`
  alongside the existing dispatch tests): 2 cases per MCP body
  (tenant-2 principal → `kb-<slug>`; personal token → legacy pair).
- **Wave 3** `tests/unit/test_web_kb_search_tenant.py` (or extend the
  existing web tests): 3 cases (session tenant, admin `?tenant=N`
  override, unknown → 404).

## Step 5 — Regression gate

- `pytest` full run: 1547 baseline + new tests, 0 failures.
- `tests/integration/test_portability.py` + `tests/unit/
  test_knob_docs.py` green (T006 / T027 standing guards).
- No new host paths in shipped code (`test_portability` enforces).

## Step 6 — Task sync

- `.specify/feature.json` → `specs/026-tenant-store-binding`.
- `.superpowers/sdd/026-tenant-store-binding/progress.md` created.
- `specs/026-tenant-store-binding/tasks.md` checkboxes kept in sync
  with commits (SDD ledger-first).

## Risks / Mitigations

| Risk | Mitigation |
|------|-----------|
| Re-wiring 5 bodies breaks existing dispatch tests that hard-code `personal_kb` in a tenant context | Each RED test lands before its body change; existing tests updated to expect `kb-<slug>` where the principal is tenant-bound. |
| `resolve_stores` conn not on `MCPContext` today | The context already carries `ctx.db` (025); no new I/O. |
| Web admin `?tenant=N` widens the attack surface | Non-admin callers cannot override (session tenant only); the 404/403 mapping keeps the error contract identical to MCP. |
