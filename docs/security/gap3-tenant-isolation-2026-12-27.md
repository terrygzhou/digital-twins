# Gap 3 — Shared service token reads personal-kb: hardening plan

**Status:** script + plan only. **No live change made.** Live rotation,
container recreates, and config moves stay Terry-gated.
**Date:** 2026-12-27. **Parent:** EYWA-402 (Gap 3 addendum, Mission Control
live-verification 2026-12-27).

## 1. What was live-verified (booleans / names only, no values)

1. `DT_SERVICE_TOKEN` (plaintext in `~/.hermes/config.yaml`, used by the
   `dt-kb` bridge by default) authenticates as **tenant 1 (install)**.
   Tenant 1's `tenant_stores` is `("", "")`, so `kb_search` falls back
   to the config-default collection — and `kb.local.yml` sets
   `qdrant.collection: personal_kb`. `kb_search` with the service token
   and with the tenant-2 token returned the **identical top result**.
   Any agent holding the shared token can search personal-kb.
2. Direct unauthenticated Qdrant scroll of `personal_kb` succeeded
   (no auth at all). Qdrant bound `0.0.0.0:6333-6334`. — closed by the
   Gap 1 enforcement already in `rotate-eywa-402.sh --qdrant` /
   `--finish` (loopback bind + `QDRANT__SERVICE__API_KEY` + 401 probe);
   kept unchanged by this patch.
3. `keyva-webapp` holds **no** DT token and targets only `kb-keyva`,
   but carries the live Neo4j **admin** password (full graph) and an
   unauthenticated Qdrant URL — backend-level access to every tenant.

## 2. Root cause (code-verified, this repo)

The vulnerability is a three-leg chain. Cutting **any one** leg closes
the specific proof in §1.1; cutting all three is the fix.

- **Leg A — shared install-wide credential.** `mcp/auth.py:94-96`:
  `DT_SERVICE_TOKEN` → `(True, 1, service_account_email)`. One token,
  readable by every agent running as the same OS user (Gap 3 original),
  and it authenticates as tenant 1. `stdio.py:60` and `cli.py:601`
  (`DT_SERVICE_TOKEN` / `DT_PERSONAL_TOKEN` envs) are the same leg.
- **Leg B — empty-store fallback.** `resolve_stores` returns the
  install tenant's stored `("", "")` verbatim (`tenant_service.py:220-260`),
  and every read path treats `""` as "use the config default":
  - `digital_twins/mcp/dispatch.py:962` — `_kb_search_body`:
    `ctx.tenant_stores[0] or qdrant_collection(ctx.config)`
  - `digital_twins/mcp/dispatch.py:1162` — `_kb_chat_body`: same pattern
  - `digital_twins/web/app.py:917` and `:1407` — web search / chat
  - `digital_twins/mcp/dispatch.py:279-311` — `_resolve_qdrant_factory`:
    `if collection:` — an empty collection silently omits
    `collection_name`, so the client falls back to the config default
    on the **write** paths (`kb_ingest`, `kb_ingest_folder`,
    `kb_extraction_heal` pass `ctx.tenant_stores[0]` through).
- **Leg C — config-default collection is a tenant's private
  collection.** `qdrant.collection` defaults to `personal_kb`
  (`config/schema.py:23`, `config/knobs.py:67`) and `health.py:17-18`
  pins `QDRANT_COLLECTION = "personal_kb"`. The live `kb.local.yml`
  sets the same. `personal_kb` is tenant 2's data, not an install
  collection. Legs B + C together turn a tenant-1 credential into a
  tenant-2 read.

Note: per-tenant service tokens already exist and are already
tenant-pinned (`tenant_service.issue_service_token` /
`verify_service_token`, CLI `digital-twins tenant service-token create
--slug <slug>` — plaintext shown once, pbkdf2 hash at rest, C-1). The
migration below uses them; no new token type is needed for the
identity leg. A *search-only* scope is a separate code change: the
`tenant_service_tokens` table has no scope column (Gap 4).

## 3. Fix — part 1: fail-closed empty-store fallback (code)

Do not change `resolve_stores` / the seeded `("", "")` row: other
consumers (ingest pipeline, scheduler) rely on the legacy bridge, and
`("", "")` is the explicit "unbound" sentinel. Change the **consumers**
so an unbound tenant never silently lands on the config default:

1. `_kb_search_body` (`dispatch.py:953-962`) and `_kb_chat_body`
   (`dispatch.py:1161-1162`): if `ctx.tenant_stores[0]` is empty /
   whitespace, return before any embedding or Qdrant call:
   ```json
   {"ok": false, "error": {"code": "tenant_store_unbound",
     "message": "caller tenant has no bound Qdrant collection"}}
   ```
   (HTTP transport: map to 403 in `http.py` alongside the existing
   `tenant_suspended` handling — see step 4.)
2. Web handlers (`web/app.py:917`, `:1407`): same check after
   `resolve_caller_stores` — return `403 {"error": "tenant_store_unbound"}`
   instead of `coll = tenant_collection or qdrant_collection(...)`.
3. `_resolve_qdrant_factory` (`dispatch.py:279`): when called with an
   explicit `collection` argument that is empty (i.e. the tenant-store
   gate ran and the tenant is unbound), raise `ValueError("tenant
   store unbound")` rather than omitting `collection_name`; the
   `kb_ingest*` / heal bodies already map resolver failures to their
   clean error surfaces. **Preserve** the no-argument call
   (`_resolve_qdrant_factory(config)` at `dispatch.py:489`,
   scheduler path) — that is the legitimate config-default path, and
   changing it would break scheduled ingest.
4. `dispatch.py` tenant-store gate (`:2088-2115`): add `tenant_store_unbound`
   to the gate's error mapping only if the bodies in step 1 are not
   reachable before the body — bodies are reachable, so prefer the
   body-level check (single site per tool) over a second gate.
5. Tests: replace `test_kb_search_install_tenant_falls_back_to_config_collection`
   (`tests/unit/test_tenant_store_binding_dispatch.py:146`) with
   `test_kb_search_install_tenant_fail_closed_on_unbound_store` asserting
   `ok is False`, `error.code == "tenant_store_unbound"`, and **zero**
   Qdrant calls; add the same assertion for `kb_chat` and a web-handler
   test for `_handle_kb_search`. Provisioned-tenant tests must stay
   green unchanged — the fix must not touch the `kb-<slug>` path.

**Effect:** with part 1 alone, the shared token can still authenticate
as tenant 1, but tenant 1 has no bound collection, so `kb_search`
returns `tenant_store_unbound` instead of personal-kb results. The
identical-top-result proof can no longer reproduce. Part 1 is the
minimum safe change; part 2 removes the shared credential entirely.

## 4. Fix — part 2: retire the shared `DT_SERVICE_TOKEN` (migration)

No code change is required to *use* per-tenant tokens (they already
authenticate through `auth.py:104-109`). The work is issuance +
consumer repointing, in this order, so live bridge access never goes
dark:

1. **Issue per-tenant tokens** (Terry, on the live state DB, admin
   personal token via `DT_PERSONAL_TOKEN`):
   ```sh
   digital-twins tenant service-token create --slug kb-pk      # tenant 2 / personal-kb
   digital-twins tenant service-token create --slug keyva     # if KeyVA ever needs DT access
   ```
   Record each plaintext **once** in the vault (OpenBao), never in
   git, never in `~/.hermes/config.yaml`. The install tenant needs no
   token — it has no bound store after part 1.
2. **Repoint the `dt-kb` bridge** (the `kbsearch.sh` / `ea-svc-token`
   path and any `DT_SERVICE_TOKEN` env in bridge config): read the
   per-tenant token from a `0600` env file
   (`~/.config/dt-kb/<tenant>.token`, mode `0600` — also apply the
   still-open Gap 2 `chmod 600 ea-svc-token` at the same visit), not
   from `~/.hermes/config.yaml`. One token per tenant; the bridge
   selects by tenant, never a shared default.
3. **Verify before removing anything:** with the new token, `kb_search`
   against the tenant's own collection returns results and
   `kb_search` for a *different* tenant's collection is denied
   (tenant-pinning is in `verify_service_token` + the gate). Also
   verify the stdio transport (`stdio.py:60` currently reads only
   `DT_SERVICE_TOKEN`): stdio consumers must set the per-tenant token
   via the same env-file mechanism or the `_resolve_caller` path must
   be extended to accept a per-tenant token — **do not** retire the
   env var until stdio consumers are repointed or the code accepts
   per-tenant tokens there.
4. **Retire:** unset `DT_SERVICE_TOKEN` from `~/.hermes/config.yaml`
   and from the `digital-twins` container env (recreate without it),
   then `grep -rln DT_SERVICE_TOKEN ~/.hermes/` (Terry-side; the
   agent uid cannot read that dir) must return nothing except this
   doc. Confirm with `rotate-eywa-402.sh --gap3` (read-only, added by
   this patch): both container-env checks and the code-fallback grep
   must pass.
5. **Rollback:** the per-tenant token is a *new* credential; the old
   shared token is only removed at step 4 after step 3 passes. If a
   consumer breaks, re-adding `DT_SERVICE_TOKEN` restores the old
   behaviour (and the old exposure) — treat that as a revert, not a
   fix, and re-verify with `--gap3`.

**Search-only credential (Gap 4, separate):** per-tenant tokens today
authenticate as `tenant-admin` / `install-admin` (`http.py:176-178`),
roles absent from `accounts.ROLE_CAPS`, so `guard()` falls back to
`reader` — write gating for service tokens is not currently what the
addendum assumes. A true search-only credential needs a `scope` column
on `tenant_service_tokens`, threaded `verify_service_token` →
`authenticate` → `MCPContext`, plus a tool allowlist
(`kb_search` / `kb_health` only) enforced in `dispatch()` before the
body. Until then, the migration in steps 1–4 is the fix; do not
present a per-tenant token as read-only.

## 5. KeyVA scoped access — assessment (not in this patch)

`keyva-webapp` bypasses the tenant model entirely: it talks directly
to Neo4j (admin user via `KEYVA_GRAPH_NEO4J_USER` / `_PASSWORD`,
`graph_relations.py:35-36`, `KEYVA_GRAPH_<KEY>` env pattern) and to
Qdrant (`KEYVA_GRAPH_QDRANT_API_KEY`, honoured in `vector.py`). It
holds the **admin** password, so its compromise is every tenant's
graph. Scoping it properly takes:

1. **Neo4j:** a dedicated `keyva` user (not `neo4j` admin) with
   `CREATE ROLE` + `GRANT` limited to the `keyva` database
   (Community 5.26: database-level grants only; channel partitioning
   is the in-database scoping — see EYWA-405 for the `Entity` residual).
   This is a **password rotation** — do it only inside the EYWA-402
   window (`rotate-eywa-402.sh` rotate mode), never standalone, and
   only after the grant set is tested against the graph-relations
   queries in `graph.py` / `graph_relations.py`.
2. **Qdrant:** the instance-wide `QDRANT__SERVICE__API_KEY` (Gap 1)
   does not scope collections. Real scoping needs either (a) a
   Qdrant Enterprise / multi-tenant deployment, or (b) KeyVA
   going through the digital-twins MCP with a per-tenant `keyva`
   service token (then collection binding is enforced by the 025
   gate). Option (b) is the smaller change and is consistent with
   the 025 design; option (a) is a platform decision. **Do not
   claim the shared key gives KeyVA tenant isolation.**
3. **Sequencing:** after the EYWA-402 window, with `--finish`
   extended to probe the new `keyva` Neo4j user (a follow-up patch —
   the current `CONSUMER_PROBE` hard-codes user `neo4j`).

Until then, KeyVA's exposure is contained only by the Gap 1 loopback
bind + API key (network + instance-wide auth), not by tenant
scoping. State that honestly in any KeyVA-facing material.

## 6. Verification

- `bash -n scripts/rotate-eywa-402.sh` — clean (checked in this patch).
- `rotate-eywa-402.sh --gap3` (read-only): fails today (expected —
  fallback patterns + `DT_SERVICE_TOKEN` still present); passes only
  after §3 (code) and §4 steps 1–4 (migration).
- `pytest tests/unit/test_tenant_store_binding_dispatch.py` — the
  install-tenant test flips from "falls back to personal_kb" to
  "fail-closed, zero Qdrant calls"; all provisioned-tenant tests
  unchanged.
- Gap 1 `--qdrant` / `--finish` behaviour unchanged by this patch.

## 7. Terry decisions needed

1. Approve the §3 code change (fail-closed `tenant_store_unbound`) —
   it intentionally breaks the legacy install-tenant search fallback
   that `personal_kb` relied on.
2. Approve §4 migration window: issue per-tenant tokens, repoint the
   bridge, recreate `digital-twins` without `DT_SERVICE_TOKEN`.
3. Decide KeyVA scoping route (§5 option a vs b) — do not rotate
   KeyVA's shared password outside the EYWA-402 window.
4. Search-only credential: defer to Gap 4 workstream, or scope it
   into the §4 migration (requires the `scope` column change).
