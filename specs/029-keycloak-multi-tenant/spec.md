# Feature Specification: Keycloak Multi-Tenant Access Control

**Feature Branch**: `029-keycloak-multi-tenant`

**Created**: 2026-12-28 (EYWA-425) · **Status**: Draft — Specify + Plan stage, for review

**Input**: "Make digital-twins a multi-tenant platform with underlying storage of
Qdrant and Neo4j, with Keycloak running as a multi-tenant IDP platform locally.
Two tenants already use digital-twins: `personal-kb` (actual tenant name is
`eywalink`) and `keyva`. How to work with Keycloak to realise digital-twins as a
true end-to-end multi-tenant platform access control? Review the repo and draft
a specification of requirements, user stories, architecture and solutions."

## Verified starting state (from shipped code, not assumed)

- **Tenancy already exists (025, shipped 1.0.0; 026 wired the query path).**
  `tenants` table (`digital_twins/state/models.py`, `apply_v6`,
  `user_version` 6 → now 7 via 028): `id, slug, name, status
  (active/suspended/deleted), qdrant_collection = "kb-<slug>",
  neo4j_database = slug`. Live slugs: `install` (id 1, legacy `("","")`
  store bridge), `personal-kb`, `keyva`. `tenant_service.resolve_stores` /
  `resolve_caller_stores` resolve the caller's `(qdrant_collection,
  neo4j_database)` before any filter; `owner_tag` is the within-tenant
  user filter only. Neo4j on the live box is **Community 5.26** (025 T5):
  no multi-DB, isolation degrades to channel partitioning
  (`resolve_channel_scope` / `neo4j.tenant_channels`); Enterprise `?db=`
  pinning activates without code change.
- **Identity is entirely local today.** `accounts` (email, role, nullable
  `password_hash`, `tenant_id` default 1), `auth.py` (pbkdf2 passwords,
  personal tokens, sessions), `accounts.ROLE_CAPS` (admin / scheduler /
  reader × 11 capabilities), `mcp/auth.py::mcp_authenticator` tries, in
  order: per-tenant service token → personal token → session token.
  Every personal/session principal resolves to the **install tenant
  (id 1)** — accounts are install-tenant-only in v1.
- **No Keycloak / OIDC / JWT code anywhere** in `digital_twins/`,
  `docker-compose.yml`, or `config.example.yml` (grep-verified).
  Dependencies are stdlib + `click, PyYAML, python-dotenv, qdrant-client,
  neo4j, requests`. Config is config-first (Constitution IV):
  `KB_<SECTION>__<FIELD>` env → `kb.local.yml` → `kb.yml` → defaults in
  `digital_twins/config/schema.py` `DEFAULTS`, guarded by
  `tests/unit/test_knob_docs.py` (T027).
- **Web sign-in** is local form sign-in (`web/app.py::_handle_signin` →
  `create_session` → `verify_session`); MCP is Bearer-token only.
  Scheduler/ingest use per-tenant service tokens (EYWA-406 retired the
  shared `DT_SERVICE_TOKEN`).

So 029 is an **identity layer over the shipped store layer**, not a new
tenancy model: Keycloak decides *who* and *which tenant*; 025/026 already
decide *which collection / database*.

## Decisions (D1–D7 — proposed, for Terry's review)

| # | Decision | Rationale |
|---|---|---|
| **D1** | **One Keycloak realm per tenant; realm name = tenant slug** (`personal-kb`, `keyva`, `install`). Display name stays separate: `personal-kb`'s display name is "Eywalink". | Keycloak is multi-tenant by realm — users, clients, groups and roles are realm-scoped natively, so a user can never bleed across tenants through a group/role. Matches 025's hard-boundary philosophy (T1) and the existing slug → `kb-<slug>` / Neo4j `<slug>` derivation. **Alternative rejected:** one realm + `tenant` claim — cheaper provisioning, but tenant correctness then depends on one claim-extraction line; a bug or a second group membership silently crosses tenants. No slug rename: renaming `personal-kb` → `eywalink` would rename the Qdrant collection (`kb-personal-kb`) and Neo4j DB and need a store move for zero isolation gain. If Terry prefers realm `eywalink`, that is a rename follow-up, not a 029 blocker. |
| **D2** | **Tenant is derived from the token `iss`, never from a claim.** `iss` must equal `{KB_KEYCLOAK__BASE_URL}/realms/<slug>`; the slug is looked up in `tenants`; unknown → 401, suspended/deleted → 403 (fail-closed, 025 SC-001). | A `tenant` claim is data a mapper could set wrong; `iss` is bound by Keycloak to the realm that signed the token. One lookup, one source of truth (the `tenants` row), no second tenancy state to drift. |
| **D3** | **JWT verification, RS256 only, via JWKS.** New dep `PyJWT[crypto]`. Cache JWKS per realm; on `kid` miss, refresh once; leeway 30 s; check `exp/iat/nbf`, `aud`, `iss`. | RS256 (asymmetric) lets digital-twins verify offline against the public JWKS — no shared secret per realm. HS256 is rejected: a shared secret would have to live in the app and be rotated per realm. |
| **D4** | **Local accounts become the identity mirror; Keycloak is authoritative for Keycloak users.** First validated login JIT-provisions an `accounts` row (`tenant_id` = resolved tenant, `password_hash = NULL`, `external_subject`/`external_realm` set); realm roles map to `ROLE_CAPS` roles. Local password accounts remain — they are the install admin / break-glass path. | `ROLE_CAPS`, `owner_tag`, audit attribution and `verify_session` all key off `accounts.email` today. Mirroring avoids re-plumbing every transport, and keeping local sign-in means Keycloak down ≠ locked out of admin. |
| **D5** | **Role mapping, highest role wins:** realm role `dt-admin` → `admin`; `dt-scheduler` → `scheduler`; anything else → `reader`. `install`-tenant admin stays local-only (no realm grants install-admin). | Reuses the existing 3-role matrix verbatim (Q3 locked); no new role concept. Install-admin crossing tenants is a trust decision, not a Keycloak role — keep it in the local `accounts` row where it already lives. |
| **D6** | **Additive, opt-in, backward-compatible.** `KB_KEYCLOAK__ENABLED` defaults `false`. Existing credential order unchanged; JWT is an additional credential. Local sign-in / personal tokens / service tokens keep working with Keycloak disabled or unreachable. | Constitution VI (upgrade safety) + zero-risk rollout: flip the knob per install after the Keycloak realms are seeded. |
| **D7** | **Machines keep service tokens; users get JWTs.** Scheduler, CLI `--once`, ingest jobs and the MCP service principal stay on `tenant_service_tokens`. No user JWT is ever minted for a job. | Keycloak tokens are short-lived user credentials; a scheduled run should not need a browser session. Service tokens already encode the tenant. |

## User Stories

### US-1 — Tenant user signs in with Keycloak (P1)

As a `keyva` user, I sign in to the web UI with my Keycloak account and
land scoped to the `keyva` tenant only — my KB search, ingest and
schedules never touch `eywalink` (`personal-kb`) data, even though both
tenants share one Qdrant and one Neo4j box.

*Acceptance:* sign-in redirects to `…/realms/keyva/protocol/openid-connect/auth`
(Authorization Code + PKCE); callback validates `id_token`, JIT-creates
an `accounts` row with `tenant_id = keyva`, `external_subject = sub`;
`_handle_kb_search` then resolves `kb-keyva` via the existing
`resolve_caller_stores`. A `personal-kb` token presented to a
`keyva`-realm session is rejected (different `iss` → different tenant).

### US-2 — MCP agent authenticates with a Keycloak access token (P1)

As an MCP-capable agent for the `eywalink` tenant, I send
`Authorization: Bearer <access_token>` from Keycloak's `personal-kb`
realm; `mcp_authenticator` validates it against that realm's JWKS and
returns `(True, <eywalink tenant_id>, <email>)`, so `kb_search` /
`kb_ingest` hit `kb-personal-kb` with no extra configuration.

*Acceptance:* valid token → tenant id of the `iss` realm; expired,
wrong-`aud`, wrong-`iss`, unknown-realm and suspended-tenant tokens →
401/403 fail-closed; legacy service/personal/session tokens still work
in their existing order; JWT tried after the three legacy kinds.

### US-3 — Tenant admin manages only their tenant (P2)

As a `keyva` admin (`dt-admin` realm role), I can manage `keyva`
accounts and schedules but cannot see or trigger `eywalink` runs, and
cannot reach install-level settings. As install admin (local account),
I can cross tenants as today.

*Acceptance:* realm role → `ROLE_CAPS` mapping applied on every login
(role re-synced, not only at JIT); `guard(role, capability)` unchanged;
install-admin check unchanged (local account only).

### US-4 — Keycloak down or disabled: install still works (P2)

As an operator, with `KB_KEYCLOAK__ENABLED=false` (default) or Keycloak
unreachable, local sign-in, personal tokens, service tokens and the
scheduler behave exactly as 1.1.0.

*Acceptance:* full existing test suite green with the knob off; health
check reports Keycloak as `unconfigured` / `reachable` / `unreachable`
(NFR-18 style) without failing the stack when disabled.

### US-5 — New tenant onboarded by provisioning, not code (P2)

As an operator, I provision a new tenant (e.g. `acme`) with one CLI
command and Keycloak gets a matching realm + `digital-twins` client +
`dt-*` roles; the first `acme` user can sign in and ingest into
`kb-acme` with no code change.

*Acceptance:* `digital-twins tenant provision <slug>` creates the
`tenants` row (025), creates the Qdrant collection + Neo4j DB
(025/026 behaviour), and, when Keycloak is enabled, creates the realm
via the Keycloak Admin API (idempotent re-run); failure of the realm
step leaves the row `active` and reports the Keycloak step as retryable
(no half-state hidden).

## Functional Requirements

- **FR-1 (realm = slug).** One Keycloak realm per `tenants.slug`;
  issuer base from `KB_KEYCLOAK__BASE_URL` (no host path in code — NFR-13).
  Tenant resolution is `iss` → slug → `tenants` row (D2).
- **FR-2 (JWT validation).** RS256 only; JWKS fetched from
  `{issuer}/protocol/openid-connect/certs`, cached per realm, one
  refresh on `kid` miss; `exp/iat/nbf` (30 s leeway), `aud` ∈ configured
  audiences, `iss` exact match. Any failure → no fall-through to the
  next credential (fail-closed).
- **FR-3 (web OIDC).** Authorization Code + PKCE (S256) for web sign-in
  when enabled; state + nonce stored server-side; callback validates
  `id_token`, then creates a local session via existing `create_session`.
  Local form sign-in retained alongside (break-glass).
- **FR-4 (MCP JWT).** `mcp_authenticator` accepts a Keycloak access
  token after the three legacy credential kinds; returns the
  `(ok, tenant_id, email)` 3-tuple unchanged; `caller_tenant_id` then
  drives `resolve_caller_stores` as shipped in 026.
- **FR-5 (identity mirror).** `accounts` gains `external_subject` and
  `external_realm` (additive `apply_v8`, `user_version` 7 → 8, NFR-15).
  JIT provisioning on first validated login; role re-synced from realm
  roles on every login (D5). `password_hash` stays `NULL` for
  Keycloak-only accounts; local sign-in for them fails fast ("sign in
  with Keycloak") rather than erroring obscurely.
- **FR-6 (knobs).** `keycloak.enabled` (default `false`),
  `keycloak.base_url` (unset), `keycloak.client_id` (default
  `digital-twins`), `keycloak.mcp_audience` (default `digital-twins-mcp`),
  `keycloak.web_audience` (default `digital-twins-web`),
  `keycloak.admin_url` / `keycloak.admin_token` for provisioning
  (unset → provisioning skips the realm step with a notice). All in
  `config/schema.py` `DEFAULTS` + `KNOBS` (T027 guard).
- **FR-7 (health).** `digital-twins health` / web health reports
  Keycloak `unconfigured` / `reachable` / `unreachable` + realm count
  when enabled; disabled → `unconfigured`, not a failure.
- **FR-8 (provisioning).** `digital-twins tenant provision <slug>`
  (extends the 025 provision CLI) creates the realm + client +
  `dt-admin/dt-scheduler/dt-reader` roles via Admin API, idempotently.
  No per-tenant endpoint overrides (025 T4 unchanged).

## Non-Goals

- No single sign-on across tenants (a user in two realms signs in
  twice; cross-realm session is a later feature).
- No user/group sync back from digital-twins to Keycloak (Keycloak
  wins for Keycloak users; local accounts stay local).
- No per-tenant LLM/embedding/Qdrant endpoints (025 T4).
- No migration of existing local passwords into Keycloak (users set
  their Keycloak password on first use; local accounts remain).
- No SAML, no refresh-token rotation policy work, no Neo4j Enterprise
  upgrade (025 T5 escape hatch unchanged).

## Success Criteria

- **SC-1:** Two tenants, same source, Keycloak sign-in each: each sees
  only its own points (extends 025 SC-001 to the JWT path).
- **SC-2:** Tamper one character of a valid JWT → 401; swap `iss` between
  realms → 401; suspend tenant → 403 on web and MCP.
- **SC-3:** `KB_KEYCLOAK__ENABLED=false`: byte-for-byte 1.1.0 behaviour
  (full suite green, no JWKS fetch).
- **SC-4:** `pytest` green + `test_portability.py` (T006) +
  `test_knob_docs.py` (T027) green; new tests cover FR-1..FR-5.
- **SC-5:** Provision `acme` twice → one realm, one client, three roles;
  first sign-in JIT-provisions and ingests into `kb-acme`.

## Open questions for Terry (only these — everything else is decided above)

1. Realm name for the `personal-kb` tenant: keep `personal-kb` (D1,
   recommended — no store move) or rename realm **and** slug to
   `eywalink` (needs `kb-personal-kb` → `kb-eywalink` move)?
2. Keycloak base URL on the local box — host-specific, so it stays in
   `kb.local.yml`/env, never shipped.
3. Should `dt-admin` in the `install` realm exist, or install admin stay
   strictly local (D5 recommendation)?
