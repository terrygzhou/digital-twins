# Tasks — EYWA-425 Keycloak Multi-Tenant Access Control

> Derived from `design.md` (HLD + LLD) on the approved SRS IDs.
> Test-first (constitution): each task lands its tests with its
> code. Every task cites TC IDs from `test-cases.md`; a task is
> done only when its tests pass. Owner: Chief Engineer (build),
> unless noted. Max ~2h per task, one build/test cycle each.

## 1. Config, dependency and schema (no Keycloak behaviour yet)

- [ ] 1.1 Add `PyJWT[crypto]>=2.10` to core dependencies; register the 9 `keycloak.*` knobs (design §3.6) in `DEFAULTS` + `KNOBS`; document them in `config.example.yml`, `.env.example` and `docs/configuration.md`. Verify: `pytest tests/unit/test_knob_docs.py tests/integration/test_portability.py -q` passes. TC: TC-US4-05, TC-US4-01.
- [ ] 1.2 Implement `apply_v8` (design §3.9): `accounts` rebuild to `UNIQUE(tenant_id, email)` + `external_realm`/`external_subject` + unique index, `oidc_pending` table (plaintext `verifier`, hashed `state_hash`), `SCHEMA_VERSION` 8, `MIGRATIONS` entry. Verify: migration test asserts 7→8, row/id preservation, `foreign_key_check` clean, same-email-two-tenants insertable, re-run idempotent. TC: TC-US1-08, TC-US3-04, TC-US4-06.
- [ ] 1.3 Add `accounts` helpers (design §3.4): `get_account_by_external`, `get_account_by_tenant_email`, `set_role_for_keycloak` (guard-bypassed), `create_keycloak_account`. Verify: unit tests for lookup miss/hit, guard bypass vs local `set_role` `LastAdminError`. TC: TC-US3-02, TC-US3-04.

## 2. Identity core — new `digital_twins/keycloak/` package

- [ ] 2.1 Build the test fixture: RSA keypair, `FakeJWKS` endpoint with call counting, token factory (RS256/HS256/`none`, controllable claims) in `tests/unit/test_keycloak_fixtures.py`. Verify: fixture mints a token the verifier accepts. TC: TC-US2-02, TC-US2-03, TC-US2-04, TC-US2-05.
- [ ] 2.2 Implement `verifier.py` + `issuers.py` (design §3.2–3.3): RS256-only, `kid` required, leeway 60s, exact-issuer registry from `base_url` + tenants, status mapping (unknown/deleted → 401, suspended → 403), JWKS cache TTL 300s with one refetch on unknown `kid`. Verify: verifier/issuer unit tests pass. TC: TC-US1-02, TC-US1-03, TC-US1-04, TC-US1-05, TC-US2-02, TC-US2-03, TC-US2-04, TC-US2-05, TC-US2-08.
- [ ] 2.3 Implement `mirror.py` + `config.py` (design §3.4, §3.6): highest-role-wins mapping, `(realm, subject)` create/sync, `enabled` handling, fail-fast config accessors. Verify: mirror unit tests pass. TC: TC-US1-08, TC-US3-02, TC-US3-03, TC-US3-04, TC-US2-07.
- [ ] 2.4 Implement `webflow.py` (design §3.3): PKCE `S256` + state/nonce, pending-flow store (10-min, single-use, plaintext verifier deleted before exchange), token exchange, id_token validation, userinfo `enabled`/`email_verified` gate. Verify: webflow unit tests with stubbed token/userinfo endpoints. TC: TC-US1-06, TC-US1-07, TC-US1-10, TC-US1-11.

## 3. MCP integration

- [ ] 3.1 Wire the Keycloak credential as step 4 in `mcp/auth.py` (design §3.5): disabled → skip with zero HTTP; present-but-dead token fails closed; success returns the unchanged 3-tuple after mirroring. `email` required claim; first-call mirror gates on userinfo `enabled`/`email_verified`. Verify: integration tests with the §2.1 fixture against a migrated v8 DB. TC: TC-US2-01, TC-US2-06, TC-US2-07.

## 4. Web sign-in

- [ ] 4.1 Add `GET /api/auth/keycloak/status` + `GET /api/auth/keycloak` + `GET /api/auth/keycloak/callback` to `web/app.py` (design §3.10): auth-exempt, disabled → 404; browser callback 302s into `/` with the session token in the URL fragment on success, and 302s to `/#kc_error=…` on error (page shows it in `#signin-error`, `role="alert"`) — never raw JSON. Verify: integration tests for success, state/nonce mismatch, exchange failure, disabled user, local-form retention, both 302 shapes, and tenant-admin schedule scoping. TC: TC-US1-01, TC-US1-06, TC-US1-07, TC-US1-08, TC-US1-09, TC-US1-10, TC-US1-11, TC-US3-01.
- [ ] 4.2 Render the "Sign in with Keycloak" entry point only when enabled (design §3.10): real `<a href="/api/auth/keycloak">` below the local form, JS-inserted only when `GET /api/auth/keycloak/status` says enabled, genuinely absent from the DOM when disabled; keyboard-operable, labelled, visible focus. Password-less profile on local form → `sign in with Keycloak` message. Verify: handler/status tests + DOM-absence assertion when disabled, message when `password_hash IS NULL`. TC: TC-US1-09, TC-US1-12, TC-US4-01.
- [ ] 4.3 Add Playwright browser smoke (design §4): `playwright>=1.40` in the `dev` extra; `tests/e2e/test_keycloak_signin.py` (`@pytest.mark.e2e`, `pytest.importorskip("playwright")`) against a local fake-Keycloak HTTP stub (authorize → callback with code, reusing T2.1 fixtures): enabled → link present, keyboard-reachable, labelled, visible focus, click → redirect → session established tenant-scoped; disabled → link absent from DOM; `access_denied` → form + `role="alert"` message. Verify: `pytest tests/e2e -q` passes with Chromium installed (`playwright install chromium`). TC: TC-US1-12.

## 5. Health and provisioning

- [ ] 5.1 Implement `check_keycloak` and append it to `run_health_checks` (design §3.7): `unconfigured`/`reachable`/`unreachable`, always `ok=True`, known-realm count when a db is given, `preflight` unchanged. Verify: unit + integration health tests. TC: TC-US4-02, TC-US4-03, TC-US4-04.
- [ ] 5.2 Implement `provision.py` (design §3.8): master-admin token, idempotent realm (display name, `personal-kb` → "Eywalink"), two clients with distinct audiences, three `dt-*` roles, `pending` on any failure. Verify: contract tests against a stubbed Admin API (GET 200/404, POST 201/409, POST 500). TC: TC-US5-01, TC-US5-02, TC-US5-03.
- [ ] 5.3 Extend `cli.py tenant create` (design §3.8): KC step after tenant/store steps when enabled; `DuplicateSlug` re-run goes straight to the KC step; exit 0 with `pending` reporting; KC disabled → output unchanged. Verify: CLI tests with stubbed provision. TC: TC-US5-01, TC-US5-02.

## 6. Verification

- [ ] 6.1 Full suite + guards green: `pytest -q` (expect all pass / existing skips only), `test_portability.py` (T006) and `test_knob_docs.py` (T027) included; `pytest tests/e2e -q` (TC-US1-12, with Chromium installed) passes; `openspec validate eywa-425-keycloak-multi-tenant` passes. TC: TC-US4-01, TC-US4-05, TC-US1-12 (SC-3, SC-4).
- [ ] 6.2 Live Keycloak smoke (manual, human input: local `KB_KEYCLOAK__*` only): web sign-in scoped to `keyva` (AC-3.1), two-tenant isolation on the same content (SC-1), provision `acme` twice (AC-8.1). Record evidence (commands, screenshots/JSON) in the verify comment; do not commit secrets. Owner: Chief Engineer + Terry (base URL/admin credentials in local config only). TC: TC-US1-01, TC-US5-01.

## Workflow follow-up

- Archive the change with `openspec archive` after BUILD/VERIFY pass; update the SDD ledger (`.superpowers/sdd/029-keycloak-multi-tenant/progress.md`) per repo convention.
