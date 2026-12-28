# EYWA-425 — SRS: Keycloak Multi-Tenant Access Control

**Phase:** A (Specify + Plan) · **Status:** Draft, awaiting Terry's approval
**Sources (read only):** issue EYWA-425 description (Terry Zhou, 2026-12-28);
`specs/029-keycloak-multi-tenant/spec.md` and `plan.md` (prior draft,
commit `9c69140`); `AGENTS.md` (025 multi-tenant shipped in 1.0.0,
store-resolution contract, config precedence, NFR-13 no host paths).
**Scope of this revision (PARTIAL gap completion):** the prior draft
already fixed US-1–US-5, FR-1–FR-8, decisions D1–D7 and SC-1–SC-5.
This SRS keeps those IDs and adds only what the Phase A checklist
required and was missing: MoSCoW, Given/When/Then scenarios, AC-x.y
numbering with verification methods, the US→FR→AC traceability table,
NFRs, conceptual data, requirement-level interfaces, separated
constraints/assumptions, and WHAT-level diagrams. Decisions D1–D7 are
carried into the FRs below; the three open questions at the end are
unchanged. No architecture detail (algorithms, key caches, code seams)
is specified here — that is Phase B.

## 1. Purpose, scope, stakeholders

**Purpose.** digital-twins already isolates tenants in storage
(025/026: one vector collection and one graph database per tenant slug,
resolved before any query). Identity, however, is still entirely local:
password accounts, personal tokens and service tokens, every personal
principal pinned to the install tenant, and no connection to the
Keycloak instance already running locally. This SRS specifies how
Keycloak becomes the identity source for tenant users, so that *who*
signs in and *which tenant* they belong to is decided by the identity
provider, while the shipped store layer continues to decide *which
collection / database* is touched. 029 is an identity layer over the
shipped store layer, not a new tenancy model.

**Scope at a glance.** 5 user stories (2 Must, 3 Should), 8 functional
requirements (6 Must, 2 Should), 15 acceptance criteria. Technology-
agnostic: requirements name the identity provider (Keycloak) and the
two stores (Qdrant, Neo4j) because the reporter named them; signing
algorithms, key caching and transport mechanics are Phase B.

**Stakeholders.** Terry (owner, sole approval gate); tenant users
(`personal-kb` / "Eywalink" and `keyva`); MCP-capable agents calling
the KB on behalf of a tenant; the operator running provisioning and
health checks; install admin (local break-glass account).

## 2. User stories

### US-1: Tenant user signs in with Keycloak (web)

**Story:** As a `keyva` user, I want to sign in to the web UI with my
Keycloak account so that I land scoped to the `keyva` tenant only and
my search, ingest and schedules never touch `eywalink`
(`personal-kb`) data, even though both tenants share one Qdrant and
one Neo4j box.

**Priority:** Must

**Independent test:** A `keyva` user signs in through Keycloak and a
search returns only `keyva` points; the same action signed in as a
`personal-kb` user returns only `personal-kb` points.

**Functional requirements:** FR-1 (US-1), FR-2 (US-1), FR-3 (US-1),
FR-5 (US-1)

**Acceptance scenarios**

1. **Scenario:** Keycloak sign-in scopes the session to the realm's tenant
   - Given Keycloak is enabled and a `keyva` user has a Keycloak account
   - When the user signs in through the identity provider redirect
   - Then the session is scoped to `keyva` and KB access resolves to
     `keyva`'s stores only

2. **Scenario:** A credential from one realm does not open another tenant
   - Given a signed-in `personal-kb` session
   - When the user attempts access in a `keyva` context
   - Then access is resolved by the credential's issuer, not by any
     tenant value the client claims

**Acceptance criteria:** AC-1.1, AC-2.1, AC-3.1, AC-5.1

**Out of scope:** Cross-tenant single sign-on (one user in two realms
signs in twice) — Non-goals, §9.

---

### US-2: MCP agent authenticates with a Keycloak access token

**Story:** As an MCP-capable agent for the `eywalink` tenant, I want
to send an access token from Keycloak's `personal-kb` realm as a
bearer credential so that KB search and ingest hit `kb-personal-kb`
with no extra configuration.

**Priority:** Must

**Independent test:** Presenting a valid `personal-kb` realm token to
the MCP endpoint returns `personal-kb` results; the same token with
one character changed is rejected.

**Functional requirements:** FR-1 (US-2), FR-2 (US-2), FR-4 (US-2),
FR-5 (US-2)

**Acceptance scenarios**

1. **Scenario:** Valid realm token resolves to the realm's tenant
   - Given a valid, unexpired access token issued by the `personal-kb` realm
   - When an MCP agent calls a KB tool with that token
   - Then the call resolves to the `personal-kb` tenant's stores

2. **Scenario:** Bad credentials fail closed
   - Given an expired, tampered, wrong-audience or unknown-realm token
   - When an MCP agent calls a KB tool with that token
   - Then the call is rejected (401-style) and no data is returned

3. **Scenario:** Existing credentials keep their order
   - Given service, personal and session credentials in use today
   - When the identity provider is enabled
   - Then those credentials still work in their existing order, and the
     identity-provider token is tried after them

**Acceptance criteria:** AC-1.1, AC-2.1, AC-2.2, AC-4.1, AC-4.2

**Out of scope:** Minting user tokens for scheduled jobs — machines
keep service tokens (FR-4, US-4 context).

---

### US-3: Tenant admin manages only their tenant

**Story:** As a `keyva` admin (realm role `dt-admin`), I want to
manage `keyva` accounts and schedules but not see or trigger
`eywalink` runs or install-level settings, so that tenant boundaries
hold for administrators too — while the install admin (local account)
can still cross tenants as today.

**Priority:** Should

**Independent test:** A `keyva` `dt-admin` signs in and lists
schedules; only `keyva` schedules appear, and install-level settings
are not reachable.

**Functional requirements:** FR-1 (US-3), FR-5 (US-3)

**Acceptance scenarios**

1. **Scenario:** Realm role maps to the existing role matrix
   - Given a user whose realm roles include `dt-admin`
   - When the user signs in
   - Then the local profile carries the corresponding existing role
     (admin), and capabilities follow the existing role matrix

2. **Scenario:** Role change takes effect on next sign-in
   - Given a user demoted from `dt-admin` to `dt-scheduler` in Keycloak
   - When the user signs in again
   - Then the local profile's role reflects the new realm role

**Acceptance criteria:** AC-1.1, AC-5.2

**Out of scope:** New role concepts — the existing three-role matrix
(admin / scheduler / reader) is reused unchanged.

---

### US-4: Keycloak down or disabled — install still works

**Story:** As an operator, I want local sign-in, personal tokens,
service tokens and the scheduler to behave exactly as today when
Keycloak is disabled (the default) or unreachable, so that turning
the identity provider on is a reversible, zero-risk step.

**Priority:** Should

**Independent test:** With the identity provider off, the full existing
test suite passes and no identity-provider contact is attempted.

**Functional requirements:** FR-4 (US-4), FR-6 (US-4), FR-7 (US-4)

**Acceptance scenarios**

1. **Scenario:** Disabled by default
   - Given a fresh install with no identity-provider configuration
   - When sign-in, tokens and the scheduler run
   - Then behaviour is identical to the 1.1.0 baseline

2. **Scenario:** Unreachable identity provider does not break health
   - Given the identity provider enabled but not responding
   - When the operator checks health
   - Then health reports the identity provider as unreachable and the
     stack itself is not reported as failed

**Acceptance criteria:** AC-4.2, AC-6.1, AC-7.1

**Out of scope:** Automatic fallback of a valid-but-expired identity
token to a local credential — a known-but-dead token fails closed.

---

### US-5: New tenant onboarded by provisioning, not code

**Story:** As an operator, I want to provision a new tenant (e.g.
`acme`) with one command, creating its tenant record, per-tenant
stores and matching identity realm, so that the first `acme` user can
sign in and ingest into `acme`'s stores with no code change.

**Priority:** Should

**Independent test:** Run provisioning twice for `acme`; exactly one
realm, two per-surface clients and the three roles exist, and a first sign-in
creates the local profile and ingests into `acme`'s stores.

**Functional requirements:** FR-1 (US-5), FR-8 (US-5)

**Acceptance scenarios**

1. **Scenario:** Provisioning creates everything once
   - Given a new tenant slug `acme` and the identity provider enabled
   - When the operator provisions `acme`
   - Then the tenant record, per-tenant stores and a matching identity
     realm (with the three roles) exist, and re-running creates no
     duplicates

2. **Scenario:** Identity step failure is retryable, not half-hidden
   - Given provisioning where the identity-provider step fails
   - When the command finishes
   - Then the tenant record stays active and the identity step is
     reported as pending / retryable

**Acceptance criteria:** AC-8.1, AC-8.2

**Out of scope:** Per-tenant LLM / embedding / store endpoint
overrides (025 T4, unchanged).

---

### Traceability: US → FR → AC

| US | Story | FRs | ACs |
|---|---|---|---|
| US-1 | Tenant user signs in with Keycloak (web) | FR-1, FR-2, FR-3, FR-5 | AC-1.1, AC-2.1, AC-3.1, AC-5.1 |
| US-2 | MCP agent authenticates with a Keycloak access token | FR-1, FR-2, FR-4, FR-5 | AC-1.1, AC-2.1, AC-2.2, AC-4.1, AC-4.2 |
| US-3 | Tenant admin manages only their tenant | FR-1, FR-5 | AC-1.1, AC-5.2 |
| US-4 | Keycloak down or disabled — install still works | FR-4, FR-6, FR-7 | AC-4.2, AC-6.1, AC-7.1 |
| US-5 | New tenant onboarded by provisioning, not code | FR-1, FR-8 | AC-8.1, AC-8.2 |

Every FR appears under at least one US; every US has at least one FR.
Every FR has acceptance criteria in §4.

## 3. Functional requirements

All requirements are verifiable against §4. MoSCoW: **M**ust /
**S**hould. "Tenant" means a row in the shipped tenant registry
(025); "realm" means one identity-provider realm per tenant slug.

- **FR-1 (realm = slug; tenant from issuer) — Must.** One Keycloak
  realm per tenant slug (`personal-kb`, `keyva`, `install`); the
  realm's display name is separate (e.g. `personal-kb` displays as
  "Eywalink"). A caller's tenant is derived from the credential's
  issuer, never from a tenant value the client supplies, and looked
  up in the tenant registry. Unknown issuer → rejected (401-style);
  deleted tenant → rejected (401-style, treated as unknown);
  suspended tenant → forbidden (403-style). *(US-1, US-2,
  US-3, US-5)*
- **FR-2 (credential validation) — Must.** Identity-provider
  credentials are validated against the issuing realm's published
  signing keys, using one pinned algorithm configured for the
  install, checking expiry, issued-at, not-before, audience and
  issuer. A credential that fails any check does not fall through to
  the next credential kind (fail-closed). Algorithm, key caching and
  clock leeway are Phase B details. *(US-1, US-2)*
- **FR-3 (web browser sign-in) — Must.** When enabled, web sign-in
  offers a standard code-based redirect flow through Keycloak,
  resistant to request/callback mix-ups, ending in a local session
  as today. Local form sign-in stays alongside as break-glass.
  *(US-1)*
- **FR-4 (MCP bearer credential) — Must.** The MCP endpoint accepts a
  Keycloak access token as a bearer credential, tried after the
  existing service → personal → session credentials, and returns the
  same caller identity shape as today so the shipped store
  resolution applies unchanged. Machines (scheduler, CLI one-off
  runs, ingest jobs) keep service tokens; no user token is minted
  for a job. *(US-2, US-4)*
- **FR-5 (identity mirror) — Must.** Local profiles gain an identity
  link (realm + subject) via an additive migration; first validated
  sign-in creates the local profile with no password, and the role
  is re-synced from realm roles on every sign-in. Realm roles map
  to the existing role matrix, highest role wins: `dt-admin` →
  admin, `dt-scheduler` → scheduler, anything else → reader.
  Password-less (Keycloak-only) profiles fail fast with a
  "sign in with Keycloak" message on local sign-in. The install
  admin stays a local account (see open question 3). *(US-1, US-2,
  US-3)*
- **FR-6 (configuration knobs) — Must.** All identity-provider
  settings live in the config layer (environment → local config
  file → shipped defaults, existing precedence), defaulting to
  disabled. Settings cover: enabled flag, identity-provider base
  URL, client identity, per-surface audiences, and provisioning
  admin credentials. No host path, username or install location
  appears in shipped code or defaults (NFR-13). *(US-4)*
- **FR-7 (health reporting) — Should.** Health reporting states the
  identity provider as unconfigured / reachable / unreachable and,
  when enabled, the number of realms known; disabled reports as
  unconfigured, not a failure. *(US-4)*
- **FR-8 (tenant provisioning) — Should.** Provisioning a tenant
  (extending the shipped 025 provision command) creates the tenant
  record, per-tenant stores, and — when enabled and configured — a
  matching Keycloak realm with two per-surface clients
  (`digital-twins-web` and `digital-twins-mcp`, distinct audiences)
  and the three `dt-*` roles. Re-running is idempotent; a failed realm step
  leaves the tenant active and is reported retryable. *(US-5)*

## 4. Acceptance criteria

Each AC is testable; verification method is **test** (automated),
**demo** (walked through live) or **inspection** (read / config
review). AC-x.y verifies FR-x.

**FR-1**
- **AC-1.1** — A credential issued by a known realm scopes access to
  that realm's tenant only, on both web and MCP surfaces.
  *(test)*
- **AC-1.2** — A credential from an unknown realm is rejected; a
  credential from a suspended tenant is forbidden, on both surfaces.
  *(test)*

**FR-2**
- **AC-2.1** — Valid credentials pass; expired, tampered,
  wrong-audience or wrong-issuer credentials are rejected, and a
  failed identity credential never falls through to the next kind.
  *(test)*
- **AC-2.2** — A credential signed with an unexpected algorithm is
  rejected. *(test)*

**FR-3**
- **AC-3.1** — Browser sign-in through Keycloak completes and lands
  the user signed in, scoped to the signing realm's tenant.
  *(demo)*
- **AC-3.2** — Local form sign-in still works with the identity
  provider enabled. *(test)*

**FR-4**
- **AC-4.1** — An MCP agent presenting a valid realm token resolves
  to that realm's tenant; search and ingest touch only that
  tenant's stores. *(test)*
- **AC-4.2** — Service, personal and session credentials work in
  their existing order; the identity-provider token is tried after
  them. *(test)*

**FR-5**
- **AC-5.1** — First validated sign-in creates a local profile
  linked to (realm, subject), with no password, in the realm's
  tenant. *(test)*
- **AC-5.2** — Role changes in Keycloak take effect on the next
  sign-in (promotion and demotion); local profiles created before
  this feature are untouched. *(test)*

**FR-6**
- **AC-6.1** — With the feature off (the default), behaviour is
  identical to the 1.1.0 baseline and no identity-provider contact
  occurs. *(test)*
- **AC-6.2** — Every identity-provider setting is reachable through
  the config layer; no host path appears in shipped code or
  defaults. *(inspection)*

**FR-7**
- **AC-7.1** — Health reports unconfigured / reachable / unreachable
  as appropriate; disabled is not reported as a failure. *(test)*

**FR-8**
- **AC-8.1** — Provisioning `acme` twice yields one tenant record,
  one realm, two per-surface clients and three roles; a first
  sign-in then ingests into `acme`'s stores. *(demo)*
- **AC-8.2** — If the realm step fails, the tenant record stays
  active and the command reports the realm step retryable. *(test)*

## 5. Non-functional requirements

IDs use the `SRS-NFR` prefix to avoid colliding with the repo's
existing NFR-1..17 in `requirement.md`.

**Performance**
- **SRS-NFR-1** — Steady-state credential validation (signing keys
  already known) adds no network round trip per request; key
  fetching happens only on first use or key rotation. *(test)*
- **SRS-NFR-2** — Enabling the feature does not measurably slow
  existing credential kinds (they are tried first, unchanged).
  *(test)*

**Security / privacy**
- **SRS-NFR-3** — Tenant isolation is fail-closed: any doubt about
  issuer, signature, expiry, audience or tenant status rejects
  rather than defaults. *(test — AC-1.1, AC-2.1)*
- **SRS-NFR-4** — The identity-provider base URL and admin
  credentials live in local configuration only (environment / local
  file), never in shipped code, defaults or docs. *(inspection)*
- **SRS-NFR-5** — The install admin / break-glass path does not
  depend on the identity provider being up. *(test — AC-6.1)*

**Accessibility**
- **SRS-NFR-6** — The Keycloak sign-in entry point is operable by
  keyboard and announced correctly by assistive technology, at the
  same standard as the existing local sign-in form.
  *(inspection + browser e2e, Phase B)*

**Reliability**
- **SRS-NFR-7** — Identity-provider unavailability degrades to
  local credentials only; no stored data is rewritten on sign-in
  beyond the profile link and role sync (FR-5). *(test — AC-7.1)*
- **SRS-NFR-8** — All state changes are additive (new profile
  fields / migration); existing accounts, tokens and schedules
  survive enablement unchanged. *(test — Phase B TC-US4-06)*

**Compliance**
- **SRS-NFR-9** — Every action remains attributable to a local
  profile (email + tenant), so audit and `owner_tag` behaviour is
  unchanged for Keycloak users. *(test — AC-5.1)*
- **SRS-NFR-10** — Role authority stays in Keycloak for Keycloak
  users; local profiles never override a realm role. *(test — AC-5.2)*

**Usability**
- **SRS-NFR-11** — A Keycloak-only profile attempting local sign-in
  gets one clear message ("sign in with Keycloak"), not an obscure
  error. *(demo)*
- **SRS-NFR-12** — Health and provisioning output name the exact
  next step when the identity provider is missing or unreachable.
  *(inspection)*

## 6. Success criteria

Measurable and technology-agnostic (IDs SC-1..SC-5 carried from the
prior draft):

- **SC-1** — Two tenants sign in through Keycloak and query the
  same source content: each sees only its own points (extends 025
  SC-001 to the Keycloak path).
- **SC-2** — Changing one character of a valid credential, or
  swapping issuers between realms, rejects the call; suspending a
  tenant forbids it on both web and MCP.
- **SC-3** — With the feature off, the full existing test suite
  passes and no identity-provider contact occurs.
- **SC-4** — The full test suite passes, including the standing
  portability and knob-documentation guards, with new coverage for
  FR-1..FR-8.
- **SC-5** — Provisioning a new tenant twice creates exactly one
  realm, two per-surface clients and three roles; first sign-in
  creates the profile and ingests into that tenant's stores.

## 7. Data / entities (conceptual only — no schema)

- **Tenant** — an existing registered tenant (slug, display name,
  status active/suspended/deleted) that owns one set of stores.
  Already shipped (025); this SRS adds no tenant fields.
- **Identity realm** — one per tenant, named by the tenant slug,
  holding that tenant's users, client and `dt-*` roles. The realm
  is the identity-side counterpart of the tenant.
- **Local profile (identity mirror)** — the existing local account,
  extended with a link to (realm, subject) for Keycloak users.
  Password-less for Keycloak-only profiles; role synced from the
  realm on every sign-in.
- **Credential** — either a local credential (password, personal
  token, service token, session) or an identity-provider token
  (web or MCP). Exactly one resolves per call, in a fixed order.
- **Tenant stores** — the per-tenant vector collection and graph
  database already derived from the slug. Unchanged by this SRS.
- **Role mapping** — the fixed mapping from realm roles
  (`dt-admin` / `dt-scheduler` / other) to the existing three-role
  matrix. No new roles.

## 8. Interfaces (requirement level only)

- **Web browser sign-in** — a sign-in entry point that redirects
  through Keycloak and returns to a local session; local form
  sign-in retained. (FR-3)
- **MCP bearer credential** — callers may present an identity
  provider access token as the bearer credential, alongside the
  existing credential kinds. (FR-4)
- **Health report** — includes identity-provider state and known
  realm count. (FR-7)
- **Provisioning command** — the existing tenant provision command
  additionally creates the realm, client and roles when enabled.
  (FR-8)
- **Identity-provider admin interface** — operator-facing, used by
  provisioning only; day-to-day user/role management happens in
  Keycloak itself. (FR-1, FR-8)

No signatures, payloads or endpoint shapes are fixed here — Phase B.

## 9. Scope: in / explicitly out

**In:** one realm per tenant slug; tenant derived from credential
issuer; browser sign-in via Keycloak; MCP bearer tokens; identity
mirror (profile link + role sync); opt-in config knobs with health
reporting; idempotent provisioning.

**Explicitly out (non-goals, from the prior draft):** single sign-on
across tenants (a user in two realms signs in twice); user/group
sync back from digital-twins to Keycloak (Keycloak wins for Keycloak
users); per-tenant LLM / embedding / store endpoint overrides;
migrating existing local passwords into Keycloak; SAML; Neo4j
Enterprise upgrade (channel partitioning stays until then).

## 10. Constraints and assumptions

**Constraints** (fixed by what already shipped or was decided)
- The 025/026 store-resolution contract is unchanged: slug →
  `kb-<slug>` vector collection and Neo4j `<slug>` database,
  resolved before any query; Neo4j Community channel partitioning
  remains the live hard boundary.
- The existing three-role matrix (admin / scheduler / reader) and
  its capability table are reused verbatim; no new role concept.
- Config precedence is environment → local config file → shipped
  defaults, `KB_`-prefixed; no host path, username or install
  location in shipped code (NFR-13).
- Local accounts, personal tokens, service tokens and the scheduler
  keep working unchanged when the feature is off (default).
- Migrations are additive only (constitution VI).
- Identity provider is Keycloak, running locally; one instance
  serves all tenants via realms.

**Assumptions** (to verify, not decided)
- Realm-per-tenant is accepted as the isolation model (prior draft
  D1) — pending open question 1 on the `personal-kb` realm name.
- Access tokens are short-lived; MCP agents refresh them from
  Keycloak themselves (no refresh handling in digital-twins).
- Email is display / attribution only; identity is (realm, subject),
  so an email change never forks a profile.
- The install admin stays a local account (prior draft D5) — pending
  open question 3.
- The Keycloak base URL is host-specific and stays in local config
  only — pending open question 2.

## 11. Diagrams (WHAT level only)

```mermaid title="EYWA-425 system context: identity decides who and which tenant"
flowchart LR
  U["Tenant user (browser)"] -->|sign in| KC["Keycloak: one realm per tenant slug"]
  A["MCP agent"] -->|access token| DT["digital-twins"]
  KC -->|validated credential, issuer = realm| DT
  U -->|local sign-in (break-glass)| DT
  DT -->|tenant from issuer, fail-closed| S1["Tenant stores: personal-kb"]
  DT -->|tenant from issuer, fail-closed| S2["Tenant stores: keyva"]
  DT -->|tenant from issuer, fail-closed| S3["Tenant stores: install"]
```

*Figure 1 — System context. The identity provider decides who and
which tenant; digital-twins resolves per-tenant stores from the
credential's issuer and never from a client-supplied tenant value.
Covers FR-1, FR-2, FR-3, FR-4.*

```mermaid title="EYWA-425 credential validation flow"
sequenceDiagram
  participant C as Caller (web / MCP agent)
  participant DT as digital-twins
  participant KC as Keycloak realm
  participant ST as Per-tenant stores
  C->>DT: Present credential
  DT->>KC: Validate signature, expiry, audience, issuer
  KC-->>DT: Valid for this realm
  DT->>DT: Resolve tenant from issuer; check status; sync role
  alt Tenant active and credential valid
    DT->>ST: Access scoped to this tenant only
  else Unknown, expired, or suspended
    DT-->>C: Reject (401) / forbidden (403)
  end
```

*Figure 2 — Credential validation. Fail-closed at every check; a
dead identity credential does not fall through to the next kind.
Covers FR-1, FR-2, FR-4, FR-5; AC-1.1, AC-1.2, AC-2.1, AC-2.2.*

```mermaid title="EYWA-425 tenant provisioning flow"
flowchart LR
  O["Operator"] -->|provision new tenant| DT["digital-twins"]
  DT --> T["Tenant record (active)"]
  DT --> ST["Per-tenant stores (vector + graph)"]
  DT -->|when enabled| KC["Keycloak realm + client + dt-* roles"]
  KC -->|first sign-in| P["Local profile created (no password)"]
  P --> ST
```

*Figure 3 — Provisioning. Idempotent; a failed realm step leaves the
tenant active and retryable. Covers FR-1, FR-8; AC-8.1, AC-8.2.*

## Open questions for Terry (only these — everything else is specified)

1. **Realm name for the `personal-kb` tenant:** keep the slug/realm
   `personal-kb` (display name "Eywalink", no store move — recommended)
   or rename slug and realm to `eywalink` (needs a
   `kb-personal-kb` → `kb-eywalink` store move)?
2. **Keycloak base URL on the local box** — host-specific; stays in
   local config / environment, never shipped.
3. **Install admin:** strictly local (recommended), or also grantable
   via a realm role?
