# Design — EYWA-425 Keycloak Multi-Tenant Access Control (Phase B)

> **Phase B source.** Derived from the approved Phase A SRS
> (`docs/sdlc/EYWA-425-srs.md`, commit `8123a0a`, Terry approval
> "approve" 2026-12-28) and this change's `proposal.md` +
> `specs/keycloak-multi-tenant/spec.md`. Identical US/FR/AC IDs;
> no requirement is re-derived or expanded. `openspec validate
> eywa-425-keycloak-multi-tenant` must pass.
>
> **AC-count correction (no IDs changed).** The SRS header/Part 1
> say "16 acceptance criteria"; §4 enumerates **15** (FR-1×2,
> FR-2×2, FR-3×2, FR-4×2, FR-5×2, FR-6×2, FR-7×1, FR-8×2), as QA
> and Chief Engineer both flagged. Phase B traces against the
> enumerated 15. FR clauses without a dedicated AC (deleted tenant,
> state/nonce, highest-role-wins, realm count, US-3 schedule
> scoping) are closed as test cases against the existing AC of
> their FR — no AC is minted, renumbered or dropped.
>
> **Open questions (Terry's "approve" carried no answers).**
> Defaults from the SRS recommendation are adopted, all reversible
> and flagged as such: Q1 keep realm/slug `personal-kb` with
> display name "Eywalink" (no store move); Q2 Keycloak base URL
> stays in local config/env only; Q3 install admin stays a local
> account (break-glass). If Terry rules otherwise, only the
> issuer-registry seed / provisioning display name changes.

## Context

025/026 shipped tenant isolation in storage: `tenant_service`
derives `kb-<slug>` (Qdrant) + `<slug>` (Neo4j), and
`resolve_caller_stores` binds a caller before any query. Identity
is the gap: `mcp/auth.py` returns a 3-tuple
`(ok, tenant_id, account_email)` from service → personal →
session credentials, every personal principal pinned to tenant 1;
`web/app.py` uses Bearer local sessions (`auth.create_session`,
8h TTL); `accounts` is email-UNIQUE, `tenant_id` defaults to 1
(v6); state DB is at `user_version=7`; `PyJWT` is installed in
the environment but **undeclared** in `pyproject.toml`; there is
no Keycloak/OIDC/JWT code. This design is an identity layer over
the shipped seams — store layer, dispatch/registry, role matrix
(admin/scheduler/reader) and config precedence are untouched.

Advisory reviews addressed (full text on the issue thread):
QA — traceability/count drift, missing-clause ACs, iat/nbf +
leeway pin, token/JWKS fixture; Chief Engineer — PyJWT declaration,
`create_account` tenant gap, web `state`/`nonce` storage, 15-vs-16
count; Legal — PII ownership/residency/retention flags (§2.5);
Safety — RS256 pin, exact issuer match, separate clients,
PKCE/state/nonce, session-TTL role latency, JWKS cache, email
collision, `enabled` check, `LastAdminError` vs Keycloak,
provisioning client, realm display name.

**Design-review revision (CE consolidation, 2026-12-28).** This
revision settles the six BLOCKING findings and folds in the
non-blocking ones, without changing any US/FR/AC ID or technology
choice: (1) PKCE verifier stored **plaintext**, not hashed (§3.3,
§3.9, TC-US1-11); (2) browser-level verification — one Playwright
smoke against a stubbed Keycloak (T4.3, TC-US1-12) including
keyboard/labelling/focus (SRS-NFR-6); (3) callback return pinned:
302 into the app with the session in the URL fragment, errors back
to the sign-in form's `role="alert"` region (§3.10, TC-US1-12);
(4) entry point pinned: real `<a href="/api/auth/keycloak">` below
the local form, JS-inserted only when a status endpoint says
enabled, genuinely absent from the DOM when disabled (§3.10);
(5) deleted tenant → 401, suspended → 403, aligned across SRS,
proposal, delta spec, `resolve_tenant` and TC-US1-04; (6) MCP
`enabled`/`email` pinned: `email` is a required claim on the MCP
path and `enabled` is gated on the first-call mirror via userinfo
(≤8h latency, §3.5, TC-US2-07). Non-blocking: TC-US3-01 pinned to
`test_keycloak_web.py`; TC-US4-06 names the SRS-NFR-8 migration
preservation check; retention rule stated (§2.5); licence note for
`PyJWT[crypto]`/Keycloak (§2.4); health `master`-realm probe noted
(§3.7).

## Goals / Non-Goals

**Goals:** Keycloak as identity source (one realm per tenant
slug); tenant derived from issuer, fail-closed; web code flow +
MCP bearer; identity mirror with role sync; opt-in config +
health; idempotent provisioning — all additive, default-off.

**Non-Goals:** cross-tenant SSO; sync back to Keycloak; per-tenant
LLM/embedding/store endpoints; migrating local passwords; SAML;
Neo4j Enterprise; refresh-token handling in digital-twins (agents
refresh their own tokens); SAML/cross-tenant groups.

## 1. Solution overview — traceability

| US | FR / AC | HLD | LLD | Task | TC |
|---|---|---|---|---|---|
| US-1 | FR-1, FR-2, FR-3, FR-5 / AC-1.1, AC-1.2, AC-2.1, AC-3.1, AC-3.2, AC-5.1 | §2.1, §2.3 | §3.2, §3.3, §3.4, §3.10 | T2.1–T2.4, T4.1–T4.3 | TC-US1-01…-12 |
| US-2 | FR-1, FR-2, FR-4, FR-5 / AC-1.1, AC-2.1, AC-2.2, AC-4.1, AC-4.2, AC-5.1 | §2.1, §2.3 | §3.2, §3.3, §3.5 | T2.1–T2.3, T3.1 | TC-US2-01…-08 |
| US-3 | FR-1, FR-5 / AC-1.1, AC-5.2 | §2.2 | §3.4 | T2.3, T4.1 | TC-US3-01…-04 |
| US-4 | FR-4, FR-6, FR-7 / AC-4.2, AC-6.1, AC-6.2, AC-7.1 | §2.4 | §3.6, §3.7 | T1.1, T1.2, T5.1 | TC-US4-01…-06 |
| US-5 | FR-1, FR-8 / AC-8.1, AC-8.2 | §2.3 | §3.8 | T5.2, T5.3 | TC-US5-01…-03 |

Every US → ≥1 FR → ≥1 AC → ≥1 TC; every TC cites a US and an AC
(`test-cases.md` is the gate). SRS-NFR-1…-12 map as: NFR-1/2 →
§3.2 cache + T3.1 order; NFR-3 → §3.2 fail-closed; NFR-4 → §3.6;
NFR-5 → T4.2 local form retained; NFR-6 → §3.10 entry point +
T4.3 Playwright smoke (TC-US1-12); NFR-7 → §3.5/§3.7 degraded
modes; NFR-8 → v8 additive migration + TC-US4-06; NFR-9/10 →
§3.4 mirror; NFR-11 → T4.2 error message; NFR-12 → T5.1/T5.3
remediations.
SC-1…-5 → TC-US1-01/US2-01 (SC-1), TC-US1-03…-05 + TC-US2-04
(SC-2), TC-US4-01 (SC-3), T6.1 (SC-4), TC-US5-01 (SC-5).

## 2. HLD

### 2.1 System context (C4 L1) — FR-1, FR-2, FR-3, FR-4

```mermaid title="EYWA-425 HLD context: identity layer over shipped stores"
flowchart LR
  U["Tenant user (browser)"] -->|OIDC code + PKCE| KC["Keycloak: one realm per tenant slug"]
  A["MCP agent"] -->|Bearer access token| DT["digital-twins (web + MCP)"]
  KC -->|id_token / access token, iss = realm| DT
  U -->|local form (break-glass)| DT
  DT -->|tenant_id from issuer| S1["Qdrant kb-personal-kb / Neo4j personal-kb"]
  DT -->|tenant_id from issuer| S2["Qdrant kb-keyva / Neo4j keyva"]
  DT -->|tenant_id from issuer| S3["Qdrant kb-install / Neo4j install"]
```

*Covers FR-1, FR-2, FR-3, FR-4; AC-1.1, AC-2.1, AC-3.1, AC-4.1.*
No new infrastructure: the Keycloak instance already runs locally;
Qdrant/Neo4j are the shipped stores. digital-twins never calls
Keycloak per store query — identity resolves once per credential.

### 2.2 Container / component view (C4 L2) — FR-1…FR-8

```mermaid title="EYWA-425 HLD components"
flowchart LR
  subgraph DT["digital-twins process"]
    WEB["web/app.py: OIDC entry + callback"]
    MCP["mcp/auth.py: authenticator (4th credential)"]
    KCID["digital_twins/keycloak/: verifier, JWKS cache, issuer registry, mirror, provision"]
    ACCT["accounts.py + state v8: (realm, subject) mirror"]
    HEALTH["health.py: check_keycloak"]
    CLI["cli.py tenant create: provisioning"]
    STORES["tenant_service.resolve_caller_stores (unchanged)"]
  end
  KC["Keycloak (realms, JWKS, Admin API, userinfo)"]
  WEB --> KCID; MCP --> KCID; CLI --> KCID
  KCID -->|RS256 JWKS / token / userinfo / Admin API| KC
  KCID --> ACCT
  WEB -->|create_session| ACCT
  MCP --> STORES; WEB --> STORES
  HEALTH -->|discovery probe| KC
```

*Covers FR-1…FR-8; AC-1.1…AC-8.2.* One new package
(`digital_twins/keycloak/`) owns all Keycloak knowledge; web, MCP,
health and CLI depend on it, never on `jwt` directly. Existing
modules change only at their seams (see §3).

### 2.3 Data / control flow

1. **MCP (FR-4):** `authenticate(headers)` tries service → personal
   → session (unchanged), then Keycloak (only if enabled). A
   *present* Keycloak-shaped Bearer that fails any check returns
   immediately (fail-closed, no fall-through). Success returns
   the same 3-tuple `(True, tenant_id, email)`; role sync happens
   on the way (see §3.4).
2. **Web (FR-3):** sign-in page offers "Sign in with Keycloak"
   (when enabled, §3.10) beside the local form. Code flow with PKCE
   `S256` + `state` + `nonce`; pending flow stored server-side
   (§3.3). Callback exchanges the code, validates the id_token,
   checks `enabled`, mirrors the profile, mints a local session
   via `create_session` — no cookie is introduced. The browser
   callback 302s into the app with the session token in the URL
   fragment (page JS stores it as local sign-in does); errors
   302 back to the sign-in form, message in the `role="alert"`
   region (§3.10).
3. **Provisioning (FR-8):** `tenant create` runs the shipped
   tenant/store steps, then (if enabled) the Keycloak step;
   a failed realm step leaves the tenant active and reported
   pending/retryable. Re-running is idempotent end-to-end.

### 2.4 Tech choices (rationale each)

| Choice | Rationale / alternative rejected |
|---|---|
| `PyJWT[crypto]>=2.10` as a **core** dependency | CE flagged it undeclared. Core, not an extra: both surfaces need it, and an extra would need a "not installed" fallback on every path. Lazy import inside the keycloak package keeps disabled installs untouched. Hand-rolled base64/JWT parsing rejected (Safety: correctness). Licences: PyJWT is MIT; Keycloak is Apache-2.0 — both permissive, no commercial impact. |
| `requests` (already a dependency) for JWKS/Admin/userinfo | No new HTTP library; matches provisioning precedent. `urllib` rejected — error handling/JSON less uniform. |
| RS256 only (pinned), `kid` required, leeway 60s | Safety flag 1; HS256 rejected (alg-confusion tenant leak). ES256 deferred (Type 2, two-way door). |
| In-process JWKS cache, TTL 300s, one refetch on unknown `kid` | SRS-NFR-1 (no steady-state round trip) + rotation safety. No Redis/shared cache — single process, and `mcp`/`web` are the only consumers. |
| Pending-flow SQLite table (v8) for `state`/`nonce`/verifier | CE flagged: no cookie store exists. Server-side, single-use, 10-min TTL beats a new cookie with `HttpOnly`/`SameSite` plumbing. Verifier stored **plaintext** (a hash cannot be sent to the token endpoint), row deleted before the exchange; only `state` is hashed. |
| v8 `accounts` rebuild to `UNIQUE(tenant_id, email)` + `UNIQUE(external_realm, external_subject)` | Safety flag 7: global `email UNIQUE` cannot hold two realms sharing an email. Rebuild mirrors v6's in-place swaps; `legacy_alter_table` keeps FKs intact. |
| Two Keycloak clients: `digital-twins-web` / `digital-twins-mcp`, distinct audiences | Safety flag 3: one client, two audiences lets an MCP token open the web flow. SRS "the `digital-twins` client" → one per surface. |
| Issuer registry constructed as `f"{base_url}/realms/{slug}"` for tenant rows, **exact string match** | Safety flag 2: no segment parsing, no extra config to drift. Unknown `iss` → 401. |
| Health: `ok=True` for all three states, `status` carries the state; `check_keycloak` in `run_health_checks` | US-4: KC down must not fail the stack or `preflight`. Status, not ok-flag, is the signal (FR-7). |

**ADR / repo-pattern alignment.** Follows 025 patterns: slug →
store derivation, 401 unknown / 403 suspended, additive
migrations (`apply_v8` after `apply_v7`), config-first knobs
(`DEFAULTS` + `KNOBS` + T027 docs), fail-closed auth order.
Deviation: `accounts` rebuild instead of pure `ADD COLUMN` —
justified by the email-collision rule; v6 already set the
rebuild precedent. No new ADR issue needed: the one-way-door
decisions (realm-per-tenant, RS256, two clients) are all
reversible without a store move; Terry's "approve" adopts them.

### 2.5 Non-functional approach

- **Security:** RS256 + `kid`, exact `iss`, per-surface `aud`,
  exp/iat/nbf with 60s leeway, PKCE `S256` + state/nonce,
  `enabled` check on web sign-in, admin credentials local-only,
  secrets never in shipped code/defaults (NFR-13).
- **Performance:** JWKS cached 300s; existing credential kinds
  tried first, unchanged (SRS-NFR-2); role sync is a DB write
  only when the role actually changes.
- **Reliability:** enabled-but-down → local credentials only
  (SRS-NFR-7); v8 additive; KC step retryable.
- **Observability:** `health` reports KC state + known-realm
  count; provisioning prints the exact next step (SRS-NFR-12).
- **Legal (advisions, no gate):** tenant is the Privacy Act
  "organisation" for its own PII (Legal flag 1 — HLD decision,
  recorded here); no PII leaves the box via embedding/LLM
  endpoints (APP 8) — an operator assumption, not a design
  guarantee: a host pointing an embedding/LLM endpoint off-box
  needs its own APP 8 overseas-disclosure check. Retention rule
  (APP 11.2, stated explicitly): suspension keeps the tenant's
  stores and PII untouched (access only is forbidden); deletion
  keeps the stores until the existing tenant lifecycle removes
  them and leaves the Keycloak realm orphaned until `tenant
  create` re-run / manual realm cleanup — no new rule invented,
  no PII is rewritten by this change.

### 2.6 Risks / trade-offs

| Risk | Mitigation |
|---|---|
| Role latency = local session TTL (≤8h) after demotion | Accepted + stated (Safety flag 5): role re-syncs on every sign-in; session revocation deferred (Type 2). |
| `accounts` rebuild breaks an FK | `legacy_alter_table=ON`, copy all columns/ids, `PRAGMA foreign_key_check` in migration test; v6 swap precedent. |
| JWKS cache serves a retired key | TTL 300s + refetch-on-unknown-`kid` once; fetch failure uses cache only if `< TTL`, else fail-closed. |
| Same email in two realms (legacy local account + KC) | Tenant-scoped uniqueness; mirror looks up by `(realm, sub)` first, then `(tenant_id, email)`; collision → new row in the realm's tenant. |
| `LastAdminError` blocks Keycloak demotion of last admin | Keycloak wins for mirrored profiles: `set_role_for_keycloak` bypasses the guard; local `set_role` unchanged (Safety flag 9). |
| Provisioning half-done (tenant exists, realm fails) | Tenant row stays active; CLI reports `pending`, exit 0; re-running `tenant create` retries only the KC step. |

## 3. LLD

### 3.1 Module structure (new package)

```
digital_twins/keycloak/
  __init__.py      # re-exports: verify_token, resolve_issuer_tenant, mirror, provision_realm
  verifier.py      # RS256/JWKS validation, cache, fail-closed claims checks
  issuers.py       # issuer registry from base_url + tenants table
  mirror.py        # (realm, sub) profile create/sync, role mapping
  webflow.py       # OIDC authorization-code + PKCE: start, callback, pending store
  provision.py     # Admin API: realm, two clients, three roles (idempotent)
  config.py        # typed accessors over keycloak.* knobs (fail-fast when enabled but unset)
```

No other module imports `jwt`. `mcp/auth.py`, `web/app.py`,
`health.py`, `cli.py` call only `keycloak/__init__` surface.

### 3.2 Verifier (`verifier.py`) — FR-1, FR-2

```python
class KeycloakError(Exception): ...          # base; subclasses below
class UnknownIssuer(KeycloakError): ...      # -> 401
class InvalidToken(KeycloakError): ...       # exp/iat/nbf/aud/alg/kid -> 401
class TenantForbidden(KeycloakError): ...    # suspended/deleted -> 403

def verify_token(cfg, db, token: str, *, audience: str,
                 surface: str) -> VerifiedIdentity:
    """RS256 only, kid required, leeway=keycloak.clock_leeway_s (60).
    iss must exactly match a registry entry (issuers.py); the
    registry's slug must be a tenants row. exp/iat/nbf/aud checked
    by PyJWT; algorithm must be exactly ["RS256"]. JWKS from cache
    (TTL keycloak.jwks_cache_ttl_s, default 300); unknown kid ->
    one refetch, then fail. Returns VerifiedIdentity(realm_slug,
    subject, email, roles, enabled). Never raises Keycloak down
    as success: no cached key and fetch fails -> InvalidToken.
    `email` is a required claim on both surfaces (the mirror needs
    it; a missing email -> InvalidToken). `enabled` is carried
    through, not gated here: web gates it on userinfo (§3.3),
    MCP gates it on the first-call mirror (§3.5)."""

def fetch_jwks(base_url: str, realm_slug: str) -> dict: ...
```

Key algorithm: `jwt.decode(token, key, algorithms=["RS256"],
audience=audience, issuer=expected_iss, leeway=60,
options={"require": ["exp", "iat", "nbf", "sub", "iss", "aud"]})`.
`kid` read from the unverified header; missing `kid` → reject
before any fetch. Cache key = issuer; entries are
`{"keys": {...}, "fetched_at": monotonic}`.

### 3.3 Issuer registry + web flow (`issuers.py`, `webflow.py`)

```python
def build_issuer_registry(cfg, db) -> dict[str, str]:
    """{f"{base_url.rstrip('/')}/realms/{slug}": slug} for every
    non-deleted tenants row. base_url unset + enabled -> fail-fast
    KeycloakError (config layer, FR-6)."""
def resolve_tenant(db, slug: str) -> int:
    """tenants row lookup: unknown -> UnknownIssuer; deleted ->
    UnknownIssuer (401); suspended -> TenantForbidden (403)."""

def start_flow(cfg, db, *, redirect_uri: str) -> str:
    """Build authorization URL: response_type=code, scope=openid
    profile email, PKCE S256, state+nonce random 32 bytes. Insert
    oidc_pending(state_hash, verifier, nonce, redirect_uri,
    created_at, expires_at=now+10min) — verifier **plaintext**
    (it must be sent back verbatim to the token endpoint), state
    hashed only. Return URL; web handler 302s to it."""

def complete_flow(cfg, db, *, state: str, code: str, error: str | None) -> str:
    """Validate state (single-use delete, row deleted *before* the
    exchange), exchange code at token endpoint with the stored
    plaintext verifier, validate id_token (audience=web),
    fetch userinfo, require enabled + email_verified, mirror
    (mirror.py), create_session(db, email) -> session token.
    Error -> KeycloakError with user-facing message; no session."""
```

Pending-flow state machine: `created → consumed (callback OK)`
or `created → expired (10 min) → purged on next start`. State
hash stored (never plaintext); verifier stored plaintext but
server-side only, single-use, and deleted before the exchange —
never rendered to the browser. `error` from Keycloak (e.g.
`access_denied`) → friendly message, no session, local form
still offered.

### 3.4 Identity mirror (`mirror.py`) + `accounts` changes — FR-5

```python
ROLE_MAP = {"dt-admin": "admin", "dt-scheduler": "scheduler"}
def map_roles(realm_roles: list[str]) -> str:
    """Highest wins: dt-admin > dt-scheduler > reader (anything else)."""
def mirror(db, *, realm_slug: str, tenant_id: int, subject: str,
           email: str, realm_roles: list[str], enabled: bool) -> str:
    """Lookup by (external_realm, external_subject). Found: update
    role only if changed (set_role_for_keycloak, guard-bypassed),
    refresh email if changed. Not found: INSERT password_hash=NULL,
    tenant_id=<realm tenant>, external_* set, role=map_roles.
    Email collision within same tenant -> DuplicateEmailError ->
    surface as 'sign in with Keycloak' conflict (409-class).
    Returns account email. Local (non-KC) rows never touched."""
```

`accounts.py` additions: `get_account_by_external(db, realm,
sub)`, `get_account_by_tenant_email(db, tenant_id, email)`,
`set_role_for_keycloak(db, tenant_id, email, role)` (no
`LastAdminError`), `create_keycloak_account(...)`. Existing
`create_account`/`get_role`/`set_role` unchanged (local path).

### 3.5 MCP integration (`mcp/auth.py`) — FR-4

Insert step 4 after session, before the final `(False, None,
None)`: if `keycloak.enabled`, try `verify_token(audience=mcp)`.
On `VerifiedIdentity`: `resolve_tenant` → status check, mirror,
return `(True, tenant_id, email)`. On any `KeycloakError`:
return immediately — `(False, None, None)` for unknown/expired,
`(False, None, "tenant suspended")` for suspended (mirroring
existing 403-reason shape). If disabled: skip entirely, zero
HTTP. The 3-tuple contract and `resolve_caller_stores` are
unchanged — dispatch needs no edit.

**`enabled` / `email` on the MCP path (pinned).** `email` is a
required claim in `verify_token` (§3.2), so the mirror always
has one. `enabled` is gated on the *first-call mirror only*: a
first MCP call for a new `(realm, sub)` fetches userinfo and
requires `enabled` (and `email_verified`) before creating the
profile; a repeat call uses the token's claims and role-syncs
without a userinfo fetch. Consequence, stated not hidden: a user
disabled in Keycloak keeps working via MCP until their next
first-call / web sign-in — same ≤8h session-latency class as
role sync (§2.6). A disabled first call returns
`(False, None, None)` and creates no profile (TC-US2-07 covers
the enabled case; TC-US1-10 the web case).

### 3.6 Config knobs (`config/schema.py`, `config/knobs.py`) — FR-6

| Knob | Default | Env |
|---|---|---|
| `keycloak.enabled` | `False` | `KB_KEYCLOAK__ENABLED` |
| `keycloak.base_url` | `""` (allow-empty) | `KB_KEYCLOAK__BASE_URL` |
| `keycloak.web_client_id` / `web_audience` | `digital-twins-web` | `KB_KEYCLOAK__WEB_CLIENT_ID` / `__WEB_AUDIENCE` |
| `keycloak.mcp_client_id` / `mcp_audience` | `digital-twins-mcp` | `KB_KEYCLOAK__MCP_CLIENT_ID` / `__MCP_AUDIENCE` |
| `keycloak.admin_username` / `admin_password` | `None` | `KB_KEYCLOAK__ADMIN_USERNAME` / `__ADMIN_PASSWORD` |
| `keycloak.algorithm` | `RS256` (only value accepted; others fail-fast) | `KB_KEYCLOAK__ALGORITHM` |
| `keycloak.clock_leeway_s` | `60` (int) | `KB_KEYCLOAK__CLOCK_LEEWAY_S` |
| `keycloak.jwks_cache_ttl_s` | `300` (int) | `KB_KEYCLOAK__JWKS_CACHE_TTL_S` |

All registered in `DEFAULTS` + `KNOBS` + `config.example.yml` +
`.env.example` + `docs/configuration.md` (T027 guard). Redirect
URI is derived: `web.base_url + /api/auth/keycloak/callback` —
no knob. `keycloak.config.py` raises `KeycloakError` on
enabled-but-unset `base_url` (fail-fast, no silent local fallback).

### 3.7 Health (`health.py`) — FR-7

```python
def check_keycloak(cfg, db=None) -> HealthResult:
    """disabled/unconfigured (enabled False or base_url empty) ->
    HealthResult('keycloak', ok=True, status='unconfigured',
    detail='Keycloak disabled (default)', remediation='set
    KB_KEYCLOAK__ENABLED=true and KB_KEYCLOAK__BASE_URL=...').
    Enabled: GET {base}/realms/master/.well-known/openid-configuration
    (timeout 3s) -> reachable (ok=True) with detail 'known realms:
    N' (N = non-install tenants rows when db given, else 'count
    unavailable') or unreachable (ok=True, remediation names the
    base_url check). Never raises."""
```

Added to `run_health_checks` (appended last). `preflight`
unchanged: `ok=True` always, so KC never gates the pipeline.
Probe scope: the `master` realm only — a missing tenant realm
still reports `reachable`. Accepted for Phase B; a per-realm
probe is the Phase C upgrade.

### 3.8 Provisioning (`provision.py`, `cli.py`) — FR-8

```python
def provision_realm(cfg, *, slug: str, name: str | None) -> RealmResult:
    """Idempotent via GET-then-POST on every step (409 -> exists):
    1. master-realm admin token (password grant, admin_* knobs)
    2. realm: name=slug, displayName=name or slug; personal-kb ->
       displayName 'Eywalink' when name is None.
    3. clients digital-twins-web + digital-twins-mcp (confidential,
       standard flow + direct access grants), each with its
       audience as a default client role.
    4. realm roles dt-admin, dt-scheduler, dt-reader.
    Returns RealmResult(status='created'|'exists'|'pending',
    next_step=str). Any HTTP failure -> pending, no exception."""
```

`cli.py tenant create`: after the shipped tenant/store steps,
if `keycloak.enabled`, call `provision_realm`; print
`keycloak realm: created|exists|pending (retry: digital-twins
tenant create --slug <slug>)`, exit 0 either way (tenant is
active). On `DuplicateSlug` (re-run), skip store steps (already
done) and go straight to the KC step — this is what makes the
retry path real. KC disabled → no KC step, output unchanged.

### 3.9 Data model / migration v8 (`state/models.py`, `migrations.py`)

`apply_v8` (user_version 7 → 8, in the existing `migrate()`
transaction), idempotent via a `sqlite_master` sql check:

1. `PRAGMA legacy_alter_table=ON`; rebuild `accounts` as
   `accounts_new` preserving every row/id/column, with
   `UNIQUE(tenant_id, email)` (was global `email UNIQUE`) and
   new nullable columns `external_realm TEXT`,
   `external_subject TEXT`; add
   `CREATE UNIQUE INDEX idx_accounts_external
   ON accounts(external_realm, external_subject)` (NULLs
   distinct — local rows unaffected). Rename, drop old,
   `PRAGMA legacy_alter_table=OFF`, `PRAGMA foreign_key_check`.
2. `CREATE TABLE IF NOT EXISTS oidc_pending (state_hash TEXT
   PRIMARY KEY, verifier TEXT NOT NULL, nonce TEXT NOT NULL,
   redirect_uri TEXT NOT NULL, created_at TEXT NOT NULL,
   expires_at TEXT NOT NULL)` (TTL enforced in code, §3.3;
   `verifier` plaintext — §3.3 — `state` hashed only).

No existing data rewritten beyond the copy; `password_hash`
already nullable. `SCHEMA_VERSION` 7 → 8, `MIGRATIONS` gains
`(8, apply_v8)`.

### 3.10 Web surface (`web/app.py`) — FR-3

- `GET /api/auth/keycloak/status` (auth-exempt): JSON
  `{enabled: bool}` — the sign-in page's only way to know whether
  to insert the entry point (the page is served static, §3.10
  entry-point pin below).
- `GET /api/auth/keycloak` (auth-exempt): if disabled → 404
  `keycloak_disabled`; else `start_flow` → 302 to Keycloak.
- `GET /api/auth/keycloak/callback` (auth-exempt, browser
  navigation): `complete_flow` → on success **302 to `/` with
  the session token in the URL fragment**
  (`/#session_token=<token>&expires_at=<ts>` — fragments are
  not sent to the server; the existing page JS reads the
  fragment, stores it in `localStorage` exactly as local
  sign-in does, strips the fragment, then bootstraps). On
  error **302 to `/#kc_error=<url-encoded message>`** and the
  page shows the message in the existing `#signin-error`
  `role="alert"` region. Never raw JSON in the browser — the
  JSON `{session_token, expires_at}` shape is the local-signin
  API contract, not a navigation landing. `POST
  /api/auth/signin` untouched (break-glass); password-less
  profile → `sign in with Keycloak` message (SRS-NFR-11) when
  `password_hash IS NULL`.
- **Entry point (pinned).** A real
  `<a href="/api/auth/keycloak">` with the exact text "Sign in
  with Keycloak", rendered by page JS *directly below the local
  sign-in form* as a secondary action (existing ghost-button
  styling, visible focus). JS inserts it only when
  `/api/auth/keycloak/status` says enabled; when disabled the
  element is never inserted — genuinely absent from the DOM,
  not hidden/disabled — so tab order never includes it.
  Keyboard-operable and labelled (SRS-NFR-6); verified in the
  browser by T4.3 / TC-US1-12, not only by handler tests.
  REST handlers unchanged — they already resolve
  `accounts.tenant_id`.

### 3.11 Failure handling & deferred items

| Situation | Behaviour |
|---|---|
| KC down, MCP token presented | fail-closed 401; local kinds still tried first |
| KC down, web | local form only; KC link still shown, callback errors friendly |
| JWKS fetch fails, cache warm (<TTL) | cached key used; cold → 401 |
| Realm deleted in KC, tenant still active | `iss` in registry, tenant row ok → tokens validate; realm recreation via `tenant create` re-run |
| Tenant deleted, token presented | 401 (deleted row); suspended → 403 reason |
| `enabled` False on userinfo | 403, no profile created/updated |
| Deferred to BUILD with reason | ES256; per-realm provisioning service account; session revocation on role change; realm deletion on tenant delete (orphan realm tolerated, noted in output) |

## 4. Test strategy (per component)

- **Unit:** verifier (fake RSA key + stubbed JWKS), issuers,
  mirror/role map, config knobs, health (stubbed HTTP).
  Fixture: `tests/unit/test_keycloak_fixtures.py` — RSA keypair
  generated once per session, `FakeJWKS` serving
  `/.well-known/jwks.json`, token factory minting RS256/HS256/
  `none` tokens with controllable claims.
- **Integration:** MCP authenticator order + tenant resolution
  (in-memory migrated DB at v8); web flow with stubbed token/
  userinfo endpoints; provisioning against a stubbed Admin API
  (GET 200/404, POST 201/409).
- **Browser e2e (CI, stubbed Keycloak):** Playwright smoke
  (T4.3, TC-US1-12) against a local fake-Keycloak HTTP stub
  (authorize → callback with code): entry point visible /
  absent from DOM, keyboard reachability + labelling +
  visible focus, click → redirect → session established and
  tenant-scoped, error landing in the `role="alert"` region.
- **Live demo (not CI):** real Keycloak — web sign-in
  (AC-3.1), provisioning `acme` twice (AC-8.1), two-tenant
  isolation (SC-1). Evidence recorded in the verify comment.
- **Guards:** full `pytest`, `test_portability.py` (T006),
  `test_knob_docs.py` (T027) green; `openspec validate` passes.

## 5. Migration plan

1. Ship v8 with the feature (default-off): existing DBs migrate
   7 → 8 on next `migrate()`; no data change visible.
2. Enable per install: set `KB_KEYCLOAK__*` in local config,
   provision realms for existing tenants with
   `digital-twins tenant create --slug personal-kb` /
   `keyva` (idempotent KC step only), then enable.
3. Rollback: disable the knob — behaviour returns to the
   1.1.0 baseline exactly (AC-6.1); v8 columns stay (additive,
   harmless). Realm rename later = follow-up, not part of this
   change (Q1 decision).

## 6. Open Questions (deferrable only)

- ES256 vs RS256-only: settled RS256-only here; revisit only if
  a realm needs ES256 (two-way door).
- Per-realm provisioning service account vs master admin:
  master admin now; per-realm account after first provisioning
  (Type 2).
- Session revocation on role change: deferred (≤8h latency
  accepted, §2.6).

## Risks / Trade-offs

See §2.6 (table). Migration risk is the only one-way element:
the `accounts` rebuild is data-preserving but is the one step
that touches every existing account — covered by T1.2's
foreign-key and row-count assertions.

## 4. Task plan (from `tasks.md` in the change dir)

Ordered; each task is one build/test cycle, TDD-first, and cites its
TC IDs (full checklist with verification commands in `tasks.md`):

1. **Config, dependency, schema** — T1.1 `PyJWT[crypto]` + 9
   `keycloak.*` knobs; T1.2 migration v8 (`accounts` rebuild +
   `oidc_pending`, plaintext PKCE verifier); T1.3 `accounts` helpers.
2. **Identity core** — T2.1 RSA/JWKS/token fixture; T2.2 verifier +
   issuer registry; T2.3 mirror + config accessors; T2.4 web flow
   (PKCE/state/nonce).
3. **MCP integration** — T3.1 Keycloak as 4th credential in
   `mcp/auth.py` (required `email` claim, first-call `enabled` gate).
4. **Web sign-in** — T4.1 status/entry/callback handlers (302
   fragment landing, error to the sign-in form); T4.2 entry-point
   link + password-less message; T4.3 Playwright browser smoke
   against a stubbed Keycloak.
5. **Health and provisioning** — T5.1 `check_keycloak`;
   T5.2 `provision.py` (realm, two clients, three roles);
   T5.3 `tenant create` KC step.
6. **Verification** — T6.1 full suite + e2e + guards +
   `openspec validate`; T6.2 live Keycloak smoke (human input:
   local `KB_KEYCLOAK__*` base URL + admin credentials only).

Human-input / access needs: only T6.2 (and initial enablement)
need the local Keycloak base URL and admin credentials, kept in
local config/env — never committed. No other task needs human
input; all fixtures are local (generated RSA key, stubbed JWKS /
Admin API / fake-Keycloak HTTP stub for the e2e smoke).
