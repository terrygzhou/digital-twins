# Change: EYWA-425 — Keycloak Multi-Tenant Access Control

## Why
025/026 shipped tenant isolation in storage: one Qdrant collection
(`kb-<slug>`) and one Neo4j database (`<slug>`) per tenant, resolved
before any query. Identity is still entirely local — password
accounts, personal tokens and service tokens, every personal
principal pinned to the install tenant — and there is no connection
to the Keycloak instance already running locally. Two tenants are in
live use: `personal-kb` (display name "Eywalink") and `keyva`.

## What changes
1. **One Keycloak realm per tenant slug** (FR-1). The caller's tenant
   is derived from the credential's issuer (`iss`), never from a
   client-supplied tenant value. Unknown issuer → 401; deleted
   tenant → 401 (treated as unknown); suspended tenant → 403.
2. **Credential validation (FR-2, FR-3, FR-4).** Identity-provider
   credentials are validated against the issuing realm's published
   signing keys (expiry, issued-at, not-before, audience, issuer),
   fail-closed. Web sign-in gains a standard code-based redirect
   flow; MCP accepts an access token after the existing
   service → personal → session credentials.
3. **Identity mirror (FR-5).** Local profiles gain a (realm, subject)
   link via an additive migration; first sign-in creates a
   password-less profile and the role is re-synced from realm roles
   on every sign-in (`dt-admin` → admin, `dt-scheduler` →
   scheduler, else reader).
4. **Opt-in config + health (FR-6, FR-7).** All settings live in the
   config layer, defaulting to disabled; health reports the identity
   provider as unconfigured / reachable / unreachable.
5. **Provisioning (FR-8).** The shipped tenant provision command
   also creates the realm, two per-surface clients
   (`digital-twins-web` / `digital-twins-mcp`) and three `dt-*`
   roles, idempotently.

This change is the OpenSpec source for the Phase A SRS
(`docs/sdlc/EYWA-425-srs.md`, US-1–US-5, FR-1–FR-8, AC-1.1–AC-8.2).
Phase B (design.md, tasks.md, test-cases.md) continues this change
after Terry's approval.

## Non-goals
- Single sign-on across tenants; user/group sync back from
  digital-twins to Keycloak; per-tenant LLM/embedding/store
  endpoints; migrating local passwords into Keycloak; SAML; Neo4j
  Enterprise upgrade.

## Open questions (for Terry)
1. Realm/slug `personal-kb` (recommended, no store move) or rename
   to `eywalink`? 2. Keycloak base URL (local config only).
3. Install admin strictly local (recommended) or realm role?
