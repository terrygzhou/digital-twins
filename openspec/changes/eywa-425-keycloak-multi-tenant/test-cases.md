# Test Cases — EYWA-425 Keycloak Multi-Tenant Access Control (Phase B)

> Source: approved SRS US-1…US-5 / FR-1…FR-8 / AC-1.1…AC-8.2
> (`docs/sdlc/EYWA-425-srs.md`) + `design.md` in this change dir.
> Coverage gate: every US and every SRS acceptance scenario has
> ≥1 TC; every TC cites a US and an AC; every task in `tasks.md`
> cites TC IDs. No TC without a US. Identical copy at
> `docs/sdlc/EYWA-425-test-cases.md`. Status starts `Not run` —
> set only from an actual run.

---

## TC-US1-01: Keycloak web sign-in scopes session to realm tenant

**User story:** US-1

**Traces to:** FR-1 (US-1), FR-3 (US-1), AC-1.1, AC-3.1

**Type:** integration

**Priority:** Must

**Preconditions:** Keycloak enabled; fake JWKS/token/userinfo fixtures (T2.1); migrated v8 DB; tenant `keyva` active with a realm in the issuer registry.

**Steps (Given / When / Then):**

1. Given a `keyva` user completes the OIDC callback with a valid id_token
2. When the web callback exchanges the code and mirrors the profile
3. Then a local session is created scoped to the `keyva` tenant and a KB search resolves to `kb-keyva` only

**Expected result:** Session's account `tenant_id` = `keyva`'s id; no `eywalink` store touched.

**Evidence:** `tests/integration/test_keycloak_web.py` — `test_web_signin_scopes_to_realm_tenant`

**Status:** Not run

---

## TC-US1-02: Credential from one realm does not open another tenant

**User story:** US-1

**Traces to:** FR-1 (US-1), AC-1.1

**Type:** unit

**Priority:** Must

**Preconditions:** Verifier fixture; tenants `personal-kb` and `keyva` both active.

**Steps (Given / When / Then):**

1. Given a valid token issued by the `personal-kb` realm
2. When it is presented with a client-supplied tenant value of `keyva`
3. Then access resolves by issuer to `personal-kb` only

**Expected result:** Resolved tenant is `personal-kb`; the client-supplied value is ignored.

**Evidence:** `tests/unit/test_keycloak_verifier.py` — `test_issuer_wins_over_client_tenant`

**Status:** Not run

---

## TC-US1-03: Unknown realm credential rejected

**User story:** US-1

**Traces to:** FR-1 (US-1), AC-1.2

**Type:** unit

**Priority:** Must

**Preconditions:** Verifier fixture; issuer `…/realms/keyva-evil` not in registry.

**Steps (Given / When / Then):**

1. Given a well-signed token from an unknown issuer
2. When it is verified
3. Then it is rejected (401-class)

**Expected result:** `UnknownIssuer`; no tenant resolved, no fall-through.

**Evidence:** `tests/unit/test_keycloak_verifier.py` — `test_unknown_issuer_rejected`

**Status:** Not run

---

## TC-US1-04: Deleted tenant credential is 401-class

**User story:** US-1

**Traces to:** FR-1 (US-1), AC-1.2

**Type:** unit

**Priority:** Must

**Preconditions:** Tenant row status `deleted`; valid token for its issuer.

**Steps (Given / When / Then):**

1. Given a credential from a deleted tenant
2. When the tenant is resolved
3. Then the call is rejected (401-class), not forbidden

**Expected result:** `UnknownIssuer` (deleted row treated as gone, mirroring service-token path).

**Evidence:** `tests/unit/test_keycloak_issuers.py` — `test_deleted_tenant_is_401`

**Status:** Not run

---

## TC-US1-05: Suspended tenant credential is 403-class

**User story:** US-1

**Traces to:** FR-1 (US-1), AC-1.2

**Type:** unit

**Priority:** Must

**Preconditions:** Tenant row status `suspended`; valid token for its issuer.

**Steps (Given / When / Then):**

1. Given a credential from a suspended tenant
2. When the tenant is resolved
3. Then the call is forbidden (403-class, reason `tenant suspended`)

**Expected result:** `TenantForbidden`; no data returned.

**Evidence:** `tests/unit/test_keycloak_issuers.py` — `test_suspended_tenant_is_403`

**Status:** Not run

---

## TC-US1-06: State or nonce mismatch rejected, no session

**User story:** US-1

**Traces to:** FR-3 (US-1), AC-3.1

**Type:** integration

**Priority:** Must

**Preconditions:** Pending flow created via `start_flow`; callback presented with a tampered state (and, in a second run, a mismatched nonce).

**Steps (Given / When / Then):**

1. Given a pending OIDC flow
2. When the callback arrives with a state/nonce that does not match
3. Then no session is created and the pending row is consumed

**Expected result:** 400-class error; `create_session` never called.

**Evidence:** `tests/integration/test_keycloak_web.py` — `test_state_nonce_mismatch_rejected`

**Status:** Not run

---

## TC-US1-07: Code exchange failure produces no session

**User story:** US-1

**Traces to:** FR-3 (US-1), AC-3.1

**Type:** integration

**Priority:** Should

**Preconditions:** Pending flow valid; token endpoint returns 400 (bad verifier / expired code).

**Steps (Given / When / Then):**

1. Given a valid pending flow
2. When the token endpoint rejects the code
3. Then no session is created and the local sign-in form still works

**Expected result:** Friendly error JSON; no partial profile.

**Evidence:** `tests/integration/test_keycloak_web.py` — `test_code_exchange_failure_no_session`

**Status:** Not run

---

## TC-US1-08: First web sign-in creates password-less profile

**User story:** US-1

**Traces to:** FR-5 (US-1), AC-5.1

**Type:** integration

**Priority:** Must

**Preconditions:** Valid id_token + userinfo for a new `(realm, subject)`; no local account yet.

**Steps (Given / When / Then):**

1. Given a first validated Keycloak sign-in
2. When the profile is mirrored
3. Then a local account exists linked to `(realm, subject)` with `password_hash IS NULL` in the realm's tenant

**Expected result:** Exactly one account row; role mapped from realm roles.

**Evidence:** `tests/integration/test_keycloak_web.py` — `test_first_signin_creates_passwordless_profile`

**Status:** Not run

---

## TC-US1-09: Local form sign-in still works when Keycloak enabled

**User story:** US-1

**Traces to:** FR-3 (US-1), AC-3.2

**Type:** integration

**Priority:** Must

**Preconditions:** Keycloak enabled; local account with a password.

**Steps (Given / When / Then):**

1. Given Keycloak is enabled
2. When the user signs in with the local form
3. Then sign-in succeeds exactly as before

**Expected result:** Local session minted; Keycloak endpoints not contacted.

**Evidence:** `tests/integration/test_keycloak_web.py` — `test_local_signin_unaffected_when_enabled`

**Status:** Not run

---

## TC-US1-10: Disabled user is forbidden at sign-in

**User story:** US-1

**Traces to:** FR-3 (US-1), AC-3.1

**Type:** integration

**Priority:** Should

**Preconditions:** Valid id_token; userinfo reports `enabled: false`.

**Steps (Given / When / Then):**

1. Given a Keycloak user disabled in the realm
2. When they complete the callback
3. Then sign-in is forbidden (403) and no profile is created

**Expected result:** 403; no `create_session`, no account row.

**Evidence:** `tests/integration/test_keycloak_web.py` — `test_disabled_user_forbidden`

**Status:** Not run

---

## TC-US1-11: Token exchange sends the original PKCE verifier, not a hash

**User story:** US-1

**Traces to:** FR-3 (US-1), AC-3.1

**Type:** integration

**Priority:** Must

**Preconditions:** Pending flow created via `start_flow`; stubbed token endpoint recording the `code_verifier` it receives.

**Steps (Given / When / Then):**

1. Given a pending OIDC flow with a plaintext verifier stored server-side
2. When the callback exchanges the code
3. Then the token endpoint receives the original verifier (not its hash), and the pending row is deleted before the exchange

**Expected result:** `code_verifier` matches the value generated at `start_flow`; pending row gone after the exchange.

**Evidence:** `tests/integration/test_keycloak_web.py` — `test_exchange_sends_plaintext_verifier`

**Status:** Not run

---

## TC-US1-12: Browser sign-in entry point and callback landing (Playwright)

**User story:** US-1

**Traces to:** FR-3 (US-1), AC-3.1, SRS-NFR-6

**Type:** e2e

**Priority:** Must

**Preconditions:** Playwright (dev extra) + Chromium installed; web app served locally; fake-Keycloak HTTP stub serving authorize → callback with a code and the T2.1 token/userinfo fixtures; tenant `keyva` active.

**Steps (Given / When / Then):**

1. Given Keycloak enabled, a browser opens the sign-in page
2. When the page loads, the "Sign in with Keycloak" link is present below the local sign-in form, keyboard-reachable in tab order, labelled for assistive technology, and shows visible focus; clicking it redirects through the stub and lands signed in, tenant-scoped to `keyva` (no raw JSON shown)
3. Then, with Keycloak disabled, the link is absent from the DOM entirely, and an `access_denied` callback returns to the sign-in form with the message in the `role="alert"` region

**Expected result:** Enabled → accessible link → session established, tenant-scoped; disabled → no element; error → form + alert message, no session.

**Evidence:** `tests/e2e/test_keycloak_signin.py` — `test_keycloak_entry_point_and_callback_landing`

**Status:** Not run

---

## TC-US2-01: Valid MCP realm token resolves to realm tenant stores

**User story:** US-2

**Traces to:** FR-4 (US-2), FR-1 (US-2), AC-4.1, AC-1.1

**Type:** integration

**Priority:** Must

**Preconditions:** Keycloak enabled; valid `personal-kb` token (audience `digital-twins-mcp`); migrated v8 DB.

**Steps (Given / When / Then):**

1. Given an MCP agent presents a valid realm access token
2. When `authenticate` runs and a KB tool resolves stores
3. Then the caller resolves to the `personal-kb` tenant (`kb-personal-kb` / `personal-kb`) only

**Expected result:** `(True, personal_kb_tenant_id, email)`; store resolution returns only that tenant's pair.

**Evidence:** `tests/integration/test_keycloak_mcp.py` — `test_mcp_token_resolves_to_realm_tenant`

**Status:** Not run

---

## TC-US2-02: Tampered token rejected

**User story:** US-2

**Traces to:** FR-2 (US-2), AC-2.1

**Type:** unit

**Priority:** Must

**Preconditions:** Token factory; valid token, then one character changed in the payload.

**Steps (Given / When / Then):**

1. Given a valid token with one character changed
2. When it is verified
3. Then it is rejected and no other credential kind is tried

**Expected result:** `InvalidToken`; authenticator returns `(False, None, None)`.

**Evidence:** `tests/unit/test_keycloak_verifier.py` — `test_tampered_rejected`

**Status:** Not run

---

## TC-US2-03: Expired, future iat and future nbf rejected

**User story:** US-2

**Traces to:** FR-2 (US-2), AC-2.1

**Type:** unit

**Priority:** Must

**Preconditions:** Token factory with controllable `exp`/`iat`/`nbf`; leeway pinned at 60s.

**Steps (Given / When / Then):**

1. Given tokens expired by 61s, with `iat` 61s in the future, and with `nbf` 61s in the future
2. When each is verified
3. Then each is rejected; a token 30s inside leeway still passes

**Expected result:** Boundary behaviour matches leeway 60s on all three claims.

**Evidence:** `tests/unit/test_keycloak_verifier.py` — `test_exp_iat_nbf_boundaries`

**Status:** Not run

---

## TC-US2-04: Wrong audience or wrong issuer rejected

**User story:** US-2

**Traces to:** FR-2 (US-2), AC-2.1

**Type:** unit

**Priority:** Must

**Preconditions:** Token factory; web-audience token presented to MCP and vice versa; token signed for another realm's issuer.

**Steps (Given / When / Then):**

1. Given a token with audience `digital-twins-web` on the MCP surface (and a `keyva` token with `personal-kb` issuer)
2. When verified for the MCP audience / expected issuer
3. Then both are rejected

**Expected result:** `InvalidToken` in both cases.

**Evidence:** `tests/unit/test_keycloak_verifier.py` — `test_wrong_audience_and_issuer_rejected`

**Status:** Not run

---

## TC-US2-05: Unexpected algorithm rejected

**User story:** US-2

**Traces to:** FR-2 (US-2), AC-2.2

**Type:** unit

**Priority:** Must

**Preconditions:** Token factory minting HS256 and `none` tokens (valid claims).

**Steps (Given / When / Then):**

1. Given tokens signed with HS256 and with `none`
2. When verified
3. Then both are rejected before any key fetch

**Expected result:** `InvalidToken`; algorithm is pinned to RS256 only.

**Evidence:** `tests/unit/test_keycloak_verifier.py` — `test_unexpected_algorithm_rejected`

**Status:** Not run

---

## TC-US2-06: Credential order preserved, dead Keycloak token fails closed

**User story:** US-2

**Traces to:** FR-4 (US-2), AC-4.2

**Type:** integration

**Priority:** Must

**Preconditions:** Keycloak enabled; service, personal and session tokens valid; one expired Keycloak token.

**Steps (Given / When / Then):**

1. Given all four credential kinds available
2. When each is presented in turn
3. Then service → personal → session resolve first, Keycloak is tried fourth, and the expired Keycloak token does not fall through to another kind

**Expected result:** Order preserved; expired KC token → `(False, None, None)`.

**Evidence:** `tests/integration/test_keycloak_mcp.py` — `test_credential_order_and_fail_closed`

**Status:** Not run

---

## TC-US2-07: MCP first sign-in creates profile and syncs role

**User story:** US-2

**Traces to:** FR-5 (US-2), AC-5.1, AC-5.2

**Type:** integration

**Priority:** Must

**Preconditions:** Valid MCP token carrying `realm_access.roles = ["dt-scheduler"]` for a new subject.

**Steps (Given / When / Then):**

1. Given a first MCP call with a `dt-scheduler` token
2. When the token validates
3. Then a password-less profile is created in the realm's tenant with role `scheduler`

**Expected result:** One account row; role `scheduler`.

**Evidence:** `tests/integration/test_keycloak_mcp.py` — `test_mcp_first_call_creates_profile`

**Status:** Not run

---

## TC-US2-08: JWKS cache avoids per-request network, refetch on unknown kid

**User story:** US-2

**Traces to:** FR-2 (US-2), AC-2.1

**Type:** unit

**Priority:** Should

**Preconditions:** Fake JWKS endpoint counting calls; cache TTL 300s.

**Steps (Given / When / Then):**

1. Given a warm JWKS cache
2. When the same token is validated twice, then a token with an unknown `kid` arrives
3. Then the second validation makes no HTTP call; the unknown `kid` triggers exactly one refetch

**Expected result:** Call counts 1 → 1 → 2; expired cache (past TTL) fails closed when the refetch fails.

**Evidence:** `tests/unit/test_keycloak_verifier.py` — `test_jwks_cache_and_unknown_kid_refetch`

**Status:** Not run

---

## TC-US3-01: Tenant admin sees only own tenant schedules

**User story:** US-3

**Traces to:** FR-1 (US-3), FR-5 (US-3), AC-1.1, AC-5.2

**Type:** integration

**Priority:** Should

**Preconditions:** `keyva` admin signed in (role `admin` via `dt-admin`); schedules exist in both `keyva` and `install` tenants.

**Steps (Given / When / Then):**

1. Given a `keyva` `dt-admin` signs in
2. When they list schedules and request install-level settings
3. Then only `keyva` schedules appear and install settings are unreachable

**Expected result:** Schedule list scoped to `keyva`; install settings 403/404.

**Evidence:** `tests/integration/test_keycloak_web.py` — `test_tenant_admin_schedule_scope`

**Status:** Not run

---

## TC-US3-02: Role change takes effect on next sign-in

**User story:** US-3

**Traces to:** FR-5 (US-3), AC-5.2

**Type:** integration

**Priority:** Should

**Preconditions:** Mirrored profile with role `admin`; realm role changed to `dt-scheduler`.

**Steps (Given / When / Then):**

1. Given a user demoted from `dt-admin` to `dt-scheduler` in Keycloak
2. When the user signs in again
3. Then the local profile's role is `scheduler`

**Expected result:** Role updated on sign-in; pre-existing local (non-KC) accounts untouched.

**Evidence:** `tests/integration/test_keycloak_mirror.py` — `test_role_change_on_next_signin`

**Status:** Not run

---

## TC-US3-03: Highest realm role wins

**User story:** US-3

**Traces to:** FR-5 (US-3), AC-5.2

**Type:** unit

**Priority:** Should

**Preconditions:** `map_roles` unit under test.

**Steps (Given / When / Then):**

1. Given realm roles `["dt-admin", "dt-scheduler"]` (and separately `["dt-scheduler"]`, and `[]`)
2. When the role is mapped
3. Then admin wins; scheduler alone → scheduler; no recognised role → reader

**Expected result:** `admin` / `scheduler` / `reader` respectively.

**Evidence:** `tests/unit/test_keycloak_mirror.py` — `test_highest_role_wins`

**Status:** Not run

---

## TC-US3-04: Keycloak demotion of last local admin bypasses guard

**User story:** US-3

**Traces to:** FR-5 (US-3), AC-5.2

**Type:** unit

**Priority:** Should

**Preconditions:** Mirrored profile is the only local admin; realm role demoted to `dt-scheduler`.

**Steps (Given / When / Then):**

1. Given the last local admin is demoted in Keycloak
2. When the profile syncs via `set_role_for_keycloak`
3. Then the role updates without `LastAdminError` (Keycloak wins)

**Expected result:** Role `scheduler`; no exception. Local `set_role` still raises for local edits.

**Evidence:** `tests/unit/test_keycloak_mirror.py` — `test_keycloak_last_admin_bypass`

**Status:** Not run

---

## TC-US4-01: Disabled by default — baseline behaviour, no Keycloak contact

**User story:** US-4

**Traces to:** FR-6 (US-4), FR-4 (US-4), AC-6.1

**Type:** integration

**Priority:** Must

**Preconditions:** Fresh config, no `keycloak.*` settings; HTTP stub counting all calls.

**Steps (Given / When / Then):**

1. Given no identity-provider configuration
2. When sign-in, tokens and the scheduler run
3. Then behaviour matches the 1.1.0 baseline and zero Keycloak HTTP calls occur

**Expected result:** Full existing suite passes; HTTP call count for Keycloak = 0.

**Evidence:** `tests/integration/test_keycloak_disabled.py` — `test_disabled_no_keycloak_contact`

**Status:** Not run

---

## TC-US4-02: Health reports unconfigured when disabled

**User story:** US-4

**Traces to:** FR-7 (US-4), AC-7.1

**Type:** unit

**Priority:** Must

**Preconditions:** Keycloak disabled.

**Steps (Given / When / Then):**

1. Given Keycloak disabled
2. When `check_keycloak` runs
3. Then status is `unconfigured`, `ok=True`, and it is not reported as a failure

**Expected result:** `HealthResult(endpoint='keycloak', status='unconfigured', ok=True)`.

**Evidence:** `tests/unit/test_keycloak_health.py` — `test_health_unconfigured_when_disabled`

**Status:** Not run

---

## TC-US4-03: Health reachable reports known realm count

**User story:** US-4

**Traces to:** FR-7 (US-4), AC-7.1

**Type:** unit

**Priority:** Should

**Preconditions:** Keycloak enabled; discovery endpoint stubbed reachable; DB with two non-install tenants.

**Steps (Given / When / Then):**

1. Given Keycloak enabled and reachable
2. When `check_keycloak` runs with a db
3. Then status is `reachable` and the detail reports 2 known realms

**Expected result:** `status='reachable'`; detail contains the known-realm count.

**Evidence:** `tests/unit/test_keycloak_health.py` — `test_health_reachable_reports_realm_count`

**Status:** Not run

---

## TC-US4-04: Health unreachable does not fail the stack

**User story:** US-4

**Traces to:** FR-7 (US-4), AC-7.1

**Type:** integration

**Priority:** Must

**Preconditions:** Keycloak enabled; discovery endpoint stubbed down; local credentials available.

**Steps (Given / When / Then):**

1. Given Keycloak enabled but not responding
2. When health and `preflight` run
3. Then health reports `unreachable`, `preflight` still passes, and local sign-in works

**Expected result:** `status='unreachable'`; no `ServiceDependencyError`.

**Evidence:** `tests/integration/test_keycloak_disabled.py` — `test_unreachable_health_does_not_fail_preflight`

**Status:** Not run

---

## TC-US4-05: All Keycloak settings via config layer, no host paths

**User story:** US-4

**Traces to:** FR-6 (US-4), AC-6.2

**Type:** unit

**Priority:** Must

**Preconditions:** `keycloak.*` knobs registered in `DEFAULTS`/`KNOBS`; T027 guard inputs updated.

**Steps (Given / When / Then):**

1. Given a fresh install
2. When `tests/unit/test_knob_docs.py` and the portability guard run
3. Then every `keycloak.*` knob is documented and no host path/username appears in shipped code or defaults

**Expected result:** Both guards pass; `get(cfg, 'keycloak.*')` resolves via env → local file → default.

**Evidence:** `tests/unit/test_knob_docs.py` — `test_all_knobs_documented` (plus `tests/integration/test_portability.py`)

**Status:** Not run

---

## TC-US4-06: Existing accounts, tokens and schedules survive the v8 migration

**User story:** US-4

**Traces to:** FR-6 (US-4), AC-6.1, SRS-NFR-8

**Type:** integration

**Priority:** Must

**Preconditions:** Migrated v7 DB seeded with local accounts, personal/service tokens and schedules; `apply_v8` run.

**Steps (Given / When / Then):**

1. Given a v7 database with existing accounts, tokens and schedules
2. When `apply_v8` migrates it to v8
3. Then every row and id is preserved, `foreign_key_check` is clean, and the existing accounts/tokens still authenticate

**Expected result:** Row counts and ids unchanged; no data rewritten beyond the `accounts` copy; local sign-in and tokens work as before.

**Evidence:** `tests/unit/test_migration_v8.py` — `test_v8_preserves_existing_rows`

**Status:** Not run

---

## TC-US5-01: Provisioning acme twice creates one of each

**User story:** US-5

**Traces to:** FR-8 (US-5), FR-1 (US-5), AC-8.1

**Type:** integration

**Priority:** Should

**Preconditions:** Keycloak enabled; stubbed Admin API (GET 200/404, POST 201/409); tenant `acme` does not exist.

**Steps (Given / When / Then):**

1. Given a new tenant slug `acme` with Keycloak enabled
2. When `digital-twins tenant create --slug acme` runs twice
3. Then exactly one tenant record, one realm, one web + one MCP client and three `dt-*` roles exist, and a first sign-in ingests into `acme`'s stores

**Expected result:** Idempotent counts; first sign-in creates the profile and ingest resolves to `kb-acme`.

**Evidence:** `tests/integration/test_keycloak_provision.py` — `test_provision_twice_idempotent` (+ live demo record for AC-8.1)

**Status:** Not run

---

## TC-US5-02: Realm step failure is retryable, tenant stays active

**User story:** US-5

**Traces to:** FR-8 (US-5), AC-8.2

**Type:** integration

**Priority:** Should

**Preconditions:** Stubbed Admin API failing the realm POST (500); tenant/store steps succeed.

**Steps (Given / When / Then):**

1. Given provisioning where the realm step fails
2. When the command finishes
3. Then the tenant record stays active and the output reports the realm step pending/retryable

**Expected result:** Exit 0; tenant `active`; `keycloak realm: pending` in output.

**Evidence:** `tests/integration/test_keycloak_provision.py` — `test_realm_failure_retryable`

**Status:** Not run

---

## TC-US5-03: Provisioning creates two clients with distinct audiences

**User story:** US-5

**Traces to:** FR-8 (US-5), AC-8.1

**Type:** contract

**Priority:** Should

**Preconditions:** Stubbed Admin API recording client POSTs.

**Steps (Given / When / Then):**

1. Given provisioning runs for a new tenant
2. When clients are created
3. Then `digital-twins-web` and `digital-twins-mcp` exist with distinct audiences and the three `dt-*` roles

**Expected result:** Two client POSTs with distinct audience roles; three role POSTs.

**Evidence:** `tests/integration/test_keycloak_provision.py` — `test_two_clients_distinct_audiences`

**Status:** Not run
