# 029 — Keycloak Multi-Tenant Access Control: Implementation Plan

**Spec:** `specs/029-keycloak-multi-tenant/spec.md` (authority) ·
**Data model:** `specs/029-keycloak-multi-tenant/data-model.md` ·
**Stack:** Python 3.11+, stdlib + `PyJWT[crypto]` (new, only dep) +
existing `requests`, `qdrant-client`, `neo4j`; pytest.

**Goal:** Federate identity into the shipped 025/026 tenancy: one
Keycloak realm per tenant slug, JWT (RS256/JWKS) on MCP, OIDC
Authorization Code + PKCE on web, local accounts as the identity mirror.
Store layer (`resolve_caller_stores` → `kb-<slug>` / Neo4j `<slug>`,
Community channel partitioning) is untouched.

**Architecture:** Three seams, each independently testable, each reusing
an existing contract:

1. **Verify seam** — new `digital_twins/identity.py`: `KeycloakConfig`
   (from knobs), `verify_jwt(token, cfg) -> Claims` (issuer → slug →
   tenant lookup, JWKS cache, FR-2), `map_roles(realm_roles) -> role`
   (D5). No DB writes here except the tenant SELECT.
2. **Mirror seam** — `digital_twins/accounts.py` + `auth.py`:
   `get_or_create_external_account(db, realm, subject, email, roles)`
   (JIT + role re-sync), `apply_v8` migration. Web/MCP call it after
   verification; nothing else changes.
3. **Transport seams** — `web/app.py` gains `/login/keycloak` +
   `/callback` (PKCE, state/nonce, then existing `create_session`);
   `mcp/auth.py` tries JWT fourth, returning the same 3-tuple.
   Provisioning extends the 025 `tenant` CLI with a Keycloak Admin API
   step (idempotent).

## Global constraints

- FR-1..FR-8, D1–D7, SC-1..SC-5 from the spec; Constitution III
  Test-First (RED before GREEN, per task); IV config-first (every knob
  in `schema.py` `DEFAULTS` + `KNOBS`, T027 guard); VI additive `apply_v8`.
- No host path / username / install location in shipped code (NFR-13):
  Keycloak URL lives only in `kb.local.yml` / `KB_KEYCLOAK__BASE_URL`.
- `KB_KEYCLOAK__ENABLED` default `false`; with it off, zero JWKS fetches
  and the suite is byte-for-byte 1.1.0 (SC-3).
- Fail-closed everywhere: unknown realm / bad `iss` / bad `aud` /
  expired → 401; suspended/deleted → 403. Never fall through to the
  next credential on a known-but-dead token (025 SC-001 pattern).
- Standing guards green at every commit: `tests/integration/test_portability.py`
  (T006), `tests/unit/test_knob_docs.py` (T027), full `pytest`.
- `specs/*/tasks.md` checkboxes stay in sync with commits (AGENTS.md).

## Tasks (test-first, in order)

### T1 — Knobs + migration (foundation)
- `config/schema.py`: `keycloak.enabled=False`, `keycloak.base_url=None`,
  `keycloak.client_id="digital-twins"`, `keycloak.web_audience="digital-twins-web"`,
  `keycloak.mcp_audience="digital-twins-mcp"`, `keycloak.admin_url=None`,
  `keycloak.admin_token=None` (+ `_ALLOW_EMPTY` entries).
- `config/knobs.py`: KNOBS entries for all seven (T027 guard).
- `state/models.py::apply_v8` + `state/migrations.py` registry (7 → 8):
  `accounts.external_subject`, `accounts.external_realm`, partial unique
  index (see `data-model.md`).
- *Tests:* migration on a seeded v7 DB preserves every row; knob-docs
  guard; `env_var_for("keycloak.base_url") == "KB_KEYCLOAK__BASE_URL"`.

### T2 — `identity.py`: JWT verification + role mapping
- `verify_jwt(token, cfg, db) -> VerifiedClaims(sub, email, realm_slug,
  tenant_id, roles)`; RS256 only; JWKS via `requests`, cached per realm
  with a single `kid`-miss refresh; `aud`/`iss`/`exp`/`iat`/`nbf`,
  30 s leeway. Issuer → slug → `tenants` SELECT; unknown → `UnknownRealm`,
  suspended/deleted → `TenantNotActive` (→ 401/403 mapping in transports).
- `map_roles(realm_roles) -> "admin"|"scheduler"|"reader"` (D5).
- *Tests:* sign tokens with a test RSA key (no Keycloak needed);
  valid / expired / wrong `aud` / wrong `iss` / unknown realm / suspended /
  `kid` refresh / HS256 rejected.

### T3 — Identity mirror (JIT + role re-sync)
- `accounts.get_or_create_external_account(db, realm, subject, email,
  realm_roles)`: SELECT by `(external_realm, external_subject)` → update
  email + role if changed; else INSERT with `password_hash=NULL`,
  `tenant_id` from the realm's tenant row. Duplicate email from a
  different realm → `DuplicateEmailError` surfaced as 409, not a crash.
- `auth.authenticate` guard: Keycloak-only account (external_realm set,
  `password_hash` NULL) → named "sign in with Keycloak" path.
- *Tests:* first login creates, second login updates role, role demotion
  syncs, local accounts untouched.

### T4 — MCP JWT credential
- `mcp/auth.py`: try JWT fourth (after service → personal → session),
  only when `keycloak.enabled`; on success return
  `(True, tenant_id, email)`. `dispatch`/`registry` unchanged —
  `caller_tenant_id` already drives `resolve_caller_stores` (026).
- *Tests:* JWT → correct tenant + `kb_search` resolves `kb-<slug>`;
  expired/unknown-realm → 401; suspended → 403; knob off → legacy order
  only; JWT + personal token both present → personal wins (documented).

### T5 — Web OIDC sign-in
- `web/app.py`: `GET /login/keycloak` (build authorize URL: PKCE S256,
  `state`+`nonce` in a short-lived cookie/session row), `GET /callback`
  (verify state/nonce, code exchange via `requests`, `id_token`
  verification via T2, mirror via T3, `create_session`, redirect).
  Local `/signin` unchanged. `health.py` + web health: Keycloak
  `unconfigured|reachable|unreachable` (FR-7).
- *Tests:* mock the authorize/callback round-trip; state mismatch →
  400; `id_token` with wrong nonce → 401; callback creates session +
  mirrored account; health reports disabled as `unconfigured`.

### T6 — Provisioning (realm per tenant)
- Extend the 025 `tenant` CLI (`digital_twins/cli.py`): after the
  `tenants` row + Qdrant collection + Neo4j DB, if Keycloak enabled and
  `admin_url`/`admin_token` set, create realm `<slug>` (idempotent:
  `409` = exists), client `digital-twins`, roles `dt-admin`,
  `dt-scheduler`, `dt-reader`. Realm failure → exit 0 with a
  "realm step pending — re-run" notice (no rollback of the row).
- *Tests:* mocked Admin API — fresh provision, re-run idempotent,
  realm-step failure leaves row `active`, knob off → no HTTP calls.

### T7 — Docs + release notes
- `README.md` multi-tenant section: Keycloak setup (realm per tenant,
  knobs, `KB_KEYCLOAK__BASE_URL` in local config only); `config.example.yml`
  Keycloak block (commented, disabled); `CHANGELOG.md` entry
  (MINOR — opt-in, additive migration; no MAJOR: store contract unchanged
  since 025).
- *Tests:* T006/T027 + full `pytest`; manual smoke against the local
  Keycloak: sign in as `keyva` user → `kb_search` hits `kb-keyva`.

## Risks / notes

- **Community Neo4j (025 T5):** 029 changes nothing here — channel
  partitioning stays the live hard boundary until Enterprise. Do not
  promise `?db=` in the review.
- **Keycloak token lifetime:** access tokens are short-lived by design;
  MCP agents re-fetch from Keycloak. No refresh handling in 029 (agents
  use the Keycloak refresh flow themselves).
- **Email as display only:** identity is `(realm, sub)`; email is
  denormalised for `owner_tag`/audit. A changed email updates the mirror
  on next login, never forks the account.
