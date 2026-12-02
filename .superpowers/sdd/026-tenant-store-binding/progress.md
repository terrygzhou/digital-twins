# SDD ledger: 026 — Tenant Store Binding

## Log

- 2026-12-02 — Spec decided (`specs/026-tenant-store-binding/spec.md` + `plan.md` + `tasks.md`): T1 shared helper `resolve_caller_stores(ctx)` (composition of `resolve_stores(ctx.db, ctx.caller_tenant_id or 1)`, empty-string sentinel for install tenant); T2 five MCP KB bodies resolve `(tenant_collection, tenant_database)` before any Qdrant/Neo4j work; T3 web `_handle_kb_search` resolves tenant (non-admin: account tenant; admin: `?tenant=N` override) via the same helper; T4 regression gate + task sync.
- 2026-12-02 — T1 GREEN: `resolve_caller_stores` in `digital_twins/tenant_service.py`; `tests/unit/test_tenant_store_binding.py` (5 tests). Committed in 86d5ed0.
- 2026-12-02 — T2 GREEN: `_TENANT_STORE_TOOLS` gate in `mcp/dispatch.py` sets `ctx.tenant_stores` before bodies; `_kb_search_body` / `_kb_ingest_body` / `_kb_ingest_folder_body` / `_kb_health_body` read `ctx.tenant_stores[0]` with empty-string fallback; `_kb_chat_body` resolves tenant (404/403) before the 501 surface. `tests/unit/test_tenant_store_binding_dispatch.py` (11 tests). Committed in 86d5ed0.
- 2026-12-02 — T3 GREEN: `web/app.py::_handle_kb_search` resolves tenant via `resolve_caller_stores` (non-admin: account tenant; admin: `?tenant=N` int-parse, 400 on non-int, fallback to account tenant); `_dispatch_rest` passes `query`; empty-string fallback to install collection; owner_tag filter preserved. `tests/unit/test_web_tenant.py` (20 tests). Committed in 86d5ed0.
- 2026-12-02 — T4: full unit suite 1288 passed / 2 failed (both pre-existing `/tmp/cli-cfg` ownership, unrelated to 026); integration 327 passed / 9 failed + 2 errors (all pre-existing 028 staleness: SCHEMA_VERSION 6→7 and 12→13 tool count). Standing guards `tests/integration/test_portability.py` + `tests/unit/test_knob_docs.py` green.
- 2026-12-02 — Phase 1 retrieval (EYWA-76): hybrid retrieval + kb_chat grounding.
  - `digital_twins/retrieval.py`: Okapi BM25 (k1=1.5, b=0.75) over the candidate pool; RRF fusion (k=60) over vector rank + BM25 rank; graph-hop sibling merge.
  - `_kb_search_body`: hybrid fusion as the default path — rows keep vector `score`, gain `rrf_score` + `via`, sorted by `rrf_score`; `expand` opt-in folds graph siblings into the pool.
  - `_kb_chat_body`: both knobs set → tenant-scoped context retrieval (top-5) + SGLang `/chat/completions` via `build_llm_client`; returns `{ok, answer, sources}`. Unset → 501 surface (unchanged). Error mapping: qdrant_unavailable / embedding_unavailable / llm_unavailable.
  - web `_handle_chat`: same grounding path (tenant resolution + context retrieval + SGLang call); 501 surface when knobs unset.
  - Tests: `test_retrieval.py` (7), kb_chat grounding tests (2 new), search exact-field-set updated for `rrf_score`/`via`. Full unit suite: 1297 passed / 2 pre-existing failures (`/tmp/cli-cfg` ownership, unrelated).
