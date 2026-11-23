# 026 — Tenant Store Binding: Solution Options

## Problem (post-ship audit of 025, 1.0.0 `2cabec4`)

025 shipped the per-tenant **data model** (`tenants` table, `kb-<slug>` /
`<slug>` store pair, `resolve_stores`, install tenant legacy pair `("", "")`)
and the **auth contract** (`MCPContext.caller_tenant_id`, per-tenant service
tokens). But the **query/mutation path was never re-wired**:

| Surface | Status |
|---|---|
| MCP `_kb_search_body` (dispatch.py L752) | `owner_tag_for(ctx.caller_email)` on the **shared** collection. `caller_tenant_id` unused. |
| MCP `_kb_chat_body` (501-surface — no Qdrant work) | Ships only a `not_implemented` stub (007-R2); no store resolution needed in 026. |
| MCP `_kb_ingest_body` / `_kb_ingest_folder_body` / `_kb_health_body` | Same pattern — shared-collection scoping, no store resolution. |
| Web `_handle_kb_search` (app.py L720) | Vector search on `personal_kb` (via `qdrant_collection(config)`), `owner_tag_for(caller_email)`. No tenant resolution. |
| Web `/api/tenants*` (T023) | Works — but it's an admin *provisioning* surface, not the retrieval path. |
| `resolve_stores` (tenant_service.py L220) | Implemented and unit-tested. **Zero callers** in shipped query/mutation code. |

So the "hard boundary" (FR-1) holds at the store layer but not at the
retrieval layer. The workspace AGENTS.md claim *"MCP `kb_search` remains the
canonical retrieval path … not the web API"* is aspirational — both
transports still read the legacy `personal_kb` collection.

## Consequences if left as-is

- A provisioned tenant (`kb-pk`, `keyva`) can be *created* but its
  `kb-<slug>` collection is **never read by any shipped tool** —
  search falls back to the shared `personal_kb` collection, where
  cross-tenant data is visible subject only to `owner_tag`.
- `caller_tenant_id` is set by auth but **dead data** in `MCPContext`.
- The install shared token (`DT_SERVICE_TOKEN`) resolves to tenant 1
  correctly, but tenant service tokens resolve to *their* tenant id
  while the search body ignores it.

## Constraints (from AGENTS.md / constitution)

- Test-First: RED test before implementation.
- 025 is shipped in 1.0.0; this is a **new spec** (026), not a re-litigation.
- Owner decisions Q1–Q10 locked. BR-11 / NFR-12..17 govern scope.
- No host paths in shipped code (NFR-13).
- Install tenant (id 1) must keep resolving to legacy `("", "")` until
  T2 backfill retires it — `resolve_stores` already encodes this.
- 1547 tests pass at 1.0.0; the fix must not regress them.
- `tests/integration/test_portability.py` (T006) and
  `tests/unit/test_knob_docs.py` (T027) must stay green.

## Decision dimensions

| # | Dimension | Options |
|---|-----------|---------|
| D1 | Which surfaces to rewire | (a) MCP only (b) web only (c) both |
| D2 | Where store resolution lives | (a) in each body (b) one shared helper (c) in `MCPContext` |
| D3 | How the web transport learns the tenant | (a) add `X-Tenant` header (b) derive from session token (c) admin-only tenant-scoped endpoint |
| D4 | Whether to migrate live data or point-to-same-collection | (a) migrate existing points to `kb-<slug>` (b) leave data in `personal_kb`, just **read** from `kb-<slug>` (c) hybrid — read both, write to `kb-<slug>` |
| D5 | Error contract when tenant's store is unreachable / suspended / deleted | (a) 503 (b) 403 for suspended, 404 for deleted, 503 for unreachable (c) always 503 |
| D6 | Spec ceremony | (a) full Spec-Kit 026 (b) hotfix slice under 025 ledger |

## Option A — Full store binding, both transports (recommended)

**D1=c, D2=b, D3=b, D4=a, D5=b, D6=a**

### What it does

1. **New shared helper** `digital_twins/tenant_service.resolve_caller_stores(ctx)`:
   - Takes a `MCPContext` (or the web's verified session + tenant id).
   - Resolves `caller_tenant_id` → `tenant_service.resolve_stores(db, tenant_id)`.
   - Returns `(qdrant_collection, neo4j_database)` ready to plug into
     the Qdrant client and Neo4j driver.
   - Propagates `UnknownTenant` / `SuspendedTenant` up so the body can
     map to the right HTTP status.
2. **MCP bodies** (`_kb_search_body`, `_kb_chat_body`, `_kb_ingest_body`,
   `_kb_ingest_folder_body`, `_kb_health_body`) switch from
   `owner_tag_for(ctx.caller_email)` on the shared collection to
   `resolve_caller_stores(ctx)` → `kb-<slug>`.
   - `owner_tag` filter is **kept as a secondary, within-tenant filter**
     (user isolation inside a tenant), matching the spec's intent.
   - Service-token principals (`caller_email=None`) resolve via
     `caller_tenant_id` to their tenant's `kb-<slug>`.
   - Personal / session tokens (`caller_tenant_id=None`) default to
     tenant 1, which resolves to the legacy `("", "")` pair —
     **backward compatible** with existing installs.
3. **Web transport**: extend the session token's verified row to carry
   the account's `tenant_id` (003 already has a `tenants` table, but the
   session→account→tenant join is not currently materialised in
   `verify_session`). Add a `?tenant=N` query param **only for
   admin callers**; non-admin callers derive the tenant from the
   session. The web `_handle_kb_search` then calls
   `resolve_caller_stores` with the derived tenant id.
4. **Data migration** (deferred to a later spec — see spec.md
   non-goals): a one-shot backfill job
   (`digital-twins tenant backfill <slug>` or `run --once` over
   `personal_kb` → `kb-<slug>`) that copies existing points from the
   legacy shared collection into each tenant's collection.
   Idempotent (content-hash dedup already in NFR-1).
   **026 does not ship the CLI**; the backfill runs before cutover
   when it is adopted. The install tenant (id 1) keeps reading the
   legacy pair until T2 retires it.
5. **Error contract**:
   - `UnknownTenant` → 404 `{"error": "unknown_tenant"}`
   - `SuspendedTenant` → 403 `{"error": "tenant_suspended"}`
   - Unreachable Qdrant collection → 503 (existing `QdrantUnavailable`
     path, unchanged)
6. **Spec 026** via the full Spec-Kit workflow:
   - `specify` → `clarify` → `plan` → `tasks` → `implement`
   - Constitution Test-First gate applies: RED test for each
     `resolve_caller_stores` contract before the bodies are re-wired.
   - Two waves of tests:
     - **Wave 1 (MCP)** — *reconciled with spec.md/plan.md: this is
       actually Wave 2 there; spec.md Wave 1 is the helper*.
       monkeypatch `resolve_stores`, verify each of
       the 5 KB bodies uses `kb-<slug>` for a tenant-2 principal and
       the legacy pair for a personal token.
     - **Wave 2 (web)**: same, plus verify the session→tenant join
       does not regress 003's 1547 tests.

### Why recommended

- **Closes the hole in one shot.** Both transports are aligned, so the
  "MCP is canonical, web is not" asymmetry disappears.
- **Uses the already-shipped `resolve_stores`** instead of
  duplicating logic in 5+ bodies.
- **Backward-compatible**: tenant-1 callers keep the legacy pair;
  no install tenant migration needed.
- **Matches the spec's intent** (FR-1: "query/mutation path must
  resolve caller's stores before any filter").
- **Test-First** is cleanly satisfied: `resolve_stores` is already
  unit-tested; the new surface is `resolve_caller_stores`, which is
  a thin composition and easy to pin with RED tests.
- **Backfill is idempotent** (content-hash dedup) and runs as a
  one-shot `run --once`, consistent with the pipeline model.
- **No host paths** (NFR-13): the helper reads the `tenants` table
  via the SQLite state DB; the Qdrant collection name is a string,
  not a host path.

### Risks / mitigations

| Risk | Mitigation |
|------|------------|
| Backfill cost on a large `personal_kb` | `run --once` is already streaming; add a `--dry-run` and a `--where` clause to slice by `owner_tag` so the install-tenant backfill can be done in batches. |
| Live tenants (`kb-pk`, `keyva`) have points in `personal_kb` **and** in `kb-<slug>` | The dedup hash handles it; write points to `kb-<slug>` and **leave** the legacy copy until T2 retires it. |
| Web session→tenant join regresses 003 | 003's tests only cover session verification, not tenant; the join is additive. Run the full 1547-test suite before cutover. |
| `owner_tag` filter + `kb-<slug>` filter double-narrow on install tenant | Tenant 1 resolves to `("", "")` which means "no collection filter, no DB filter" — the install pair is a **no-op** bridge, so `owner_tag` is the only effective filter. Document this in the spec. |
| 1547 tests pass at 1.0.0; re-wiring 5 bodies could break assumptions | Each RED test is written *before* the body change; existing tests that hard-code `personal_kb` in a tenant-2 context are updated to expect `kb-<slug>`. |

### Effort estimate

- ~3 days: helper + 5 MCP body re-wires + 1 web handler.
- ~2 days: backfill CLI + dry-run + batch slicing.
- ~1 day: Spec-Kit ceremony (specify/clarify/plan/tasks) + test waves.
- **~6 days total**, including RED-test-first cycles.

---

## Option B — MCP-only, leave web as legacy (fastest close)

**D1=a, D2=b, D3=skipped, D4=b, D5=b, D6=b**

### What it does

- Same helper `resolve_caller_stores` (D2=b), but **only** the 5 MCP
  bodies are re-wired.
- Web `/api/kb/*` continues to read `personal_kb` with `owner_tag`
  (unchanged from 1.0.0).
- No backfill (D4=b) — the web transport reads the legacy pair;
  provisioned-tenant *search* works only through MCP.
- Landed as a **hotfix slice under the 025 SDD ledger**
  (`.superpowers/sdd/025-multi-tenant/progress.md`) rather than a
  new spec, like 012/013.

### Why consider it

- **Smallest surface area**: only the MCP side, which is the "canonical
  retrieval path" per the AGENTS.md claim.
- **No web contract change**: the web UI continues to serve the
  install admin's personal dashboard, which is the pre-025 behaviour
  and still correct for the install tenant.
- **Hotfix slice** is cheaper ceremony than a full Spec-Kit 026.
- **No backfill** needed because the web path stays on the legacy pair.

### Why **not** recommended

- **Leaves the web hole open**: an install-admin browsing the web UI
  in a provisioned-tenant context still sees `personal_kb`, which
  includes cross-tenant data.
- **Inconsistent**: two retrieval paths, one hardened, one not. The
  AGENTS.md claim "MCP is canonical, web is not" is a *roadmap intent*,
  not a hard invariant — Option B hard-codes the asymmetry instead of
  closing it.
- **Future re-work**: when 027+ ships the web-side fix, the helper
  and 5 bodies will be re-touched, doubling the diff.

### Effort estimate

- ~2 days: helper + 5 MCP bodies.
- ~0.5 days: hotfix slice + RED tests.
- **~2.5 days total.**

---

## Option C — Web-only, leave MCP as legacy

**D1=b, D2=b, D3=c, D4=b, D5=b, D6=b**

### What it does

- Rewire **only** the web `/api/kb/*` handlers through
  `resolve_caller_stores`; MCP bodies remain on `personal_kb` with
  `owner_tag`.
- Web admin callers get a `?tenant=N` param (D3=c); non-admins
  derive from session.
- No MCP change, no backfill.

### Why consider it

- If the install admin's **web dashboard** is the primary surface
  (e.g. the personal KB UI) and MCP is secondary, this is the
  faster close.

### Why **not** recommended

- **Inconsistent with the AGENTS.md claim**: "MCP `kb_search` remains
  the canonical retrieval path" — Option C inverts the intent by
  hardening the web side first while MCP stays on the shared
  collection.
- **Worse for provisioned tenants**: the 025 contract (per-tenant
  service tokens, `caller_tenant_id`) is an **MCP** feature; a
  tenant using a service token to call `kb_search` would still hit
  `personal_kb` under Option C.
- **No spec backing** for a web-only tenant binding; the 025 spec's
  FR-1 is phrased around the MCP contract.

### Effort estimate

- ~2 days: web handler re-wire + `?tenant=` param + session join.
- ~0.5 days: hotfix slice + RED tests.
- **~2.5 days total.**

---

## Decision matrix

| Criterion | A (both, full) | B (MCP-only) | C (web-only) |
|-----------|:---:|:---:|:---:|
| Closes FR-1 (hard boundary at retrieval) | ✅ | ⚠️ (MCP only) | ⚠️ (web only) |
| Backward-compatible with install tenant | ✅ | ✅ | ✅ |
| No cross-tenant data leak on *any* surface | ✅ | ⚠️ | ⚠️ |
| Uses shipped `resolve_stores` | ✅ | ✅ | ✅ |
| Consistent with "MCP is canonical" claim | ✅ | ✅ | ❌ |
| Backward-compatible with 1547-test baseline | ✅ | ✅ | ✅ |
| No host paths (NFR-13) | ✅ | ✅ | ✅ |
| Test-First (constitution) | ✅ | ✅ | ✅ |
| Backfill needed | ✅ (one-shot, idempotent) | ❌ | ❌ |
| Spec ceremony | 026 (Spec-Kit) | 025 hotfix slice | 025 hotfix slice |
| Re-work cost for a future full fix | Low | High | High |
| **Total effort** | **~6 days** | **~2.5 days** | **~2.5 days** |

## Recommendation

**Option A.**

Rationale:

1. **025's FR-1 is a data-isolation guarantee, not a "MCP-only"
   guarantee.** A hard boundary that leaks on one of two
   transports is a hard boundary that doesn't exist.
2. **The AGENTS.md claim is a roadmap, not a contract.** "MCP is
   canonical, web is not" is the *desired end state*; Option A
   achieves it by making both transports go through
   `resolve_caller_stores` so the "canonical" label is earned,
   not assumed.
3. **The helper is a thin composition** of already-shipped
   `resolve_stores`; the 5 MCP body re-wires are mechanical
   (swap one expression). The web re-wire is the only
   non-trivial work (session→tenant join).
4. **Backfill is idempotent** and runs as a `run --once`,
   consistent with the pipeline model; it's a one-shot op, not a
   migration in the cutover path.
5. **Spec 026 is the right ceremony** for a new spec-bearing
   feature (A5: 025 was a MAJOR; 026 is a MAJOR follow-on that
   re-wires the retrieval path). A hotfix slice (Option B/C)
   would be *underspec* for the scope of the change.
6. **6 days is ~2× the Option B/C effort** but avoids a second
   re-wire when the web side is eventually addressed.

### Sequencing (inside Option A)

1. **RED tests first** (constitution):
   - `resolve_caller_stores` contract: 5 cases
     (tenant-1 personal token → legacy pair; tenant-2 service
     token → `kb-<slug>`; tenant-3 suspended → 403; unknown → 404;
     unreachable → 503).
   - Each of the 5 MCP bodies: 2 cases each (tenant-2 uses
     `kb-<slug>`; tenant-1 uses legacy pair).
   - Web `_handle_kb_search`: 3 cases (admin `?tenant=N` → tenant N;
     admin no param → install tenant; non-admin → session tenant).
2. **Implement helper** `resolve_caller_stores`.
3. **Re-wire 5 MCP bodies** (mechanical).
4. **Re-wire web** (session join + `?tenant=` param).
5. **Backfill CLI** (`digital-twins tenant backfill`), dry-run +
   batch slicing.
6. **Spec 026 ceremony** (specify → clarify → plan → tasks →
   implement) lands alongside the code, not after.
7. **Run full 1547-test baseline** before cutover; the two standing
   guards (T006 portability, T027 knob docs) must stay green.

### Explicit non-goals

- **No per-tenant embedding model.** The install-global embedding
  knob (T4 / NFR-13) governs; per-tenant endpoint overrides are out
  of scope.
- **No per-tenant Qdrant host.** All tenants share the same Qdrant
  cluster; isolation is by collection name, not by cluster.
- **No change to the install tenant's legacy pair.** `("", "")`
  stays until T2 backfill retires it; 026 does not accelerate T2.
- **No re-litigation of Q1–Q10 owner decisions.** The scope is
  BR-11 / NFR-12..17; 026 is a *wiring* fix, not a *contract*
  change.
