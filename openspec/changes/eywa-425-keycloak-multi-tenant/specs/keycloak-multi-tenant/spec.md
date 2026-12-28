## Purpose

Behavior contract for Keycloak multi-tenant access control (EYWA-425).
Tenancy in storage already exists (025/026); this capability makes
Keycloak the identity source: one realm per tenant slug, tenant
derived from the credential issuer, validated credentials on web and
MCP, local profiles as the identity mirror. Mirrors
`docs/sdlc/EYWA-425-srs.md` with identical US/FR/AC IDs.

## ADDED Requirements

### Requirement: Tenant is derived from the credential issuer (FR-1)
One Keycloak realm exists per tenant slug; the caller's tenant SHALL
be derived from the credential's issuer and looked up in the tenant
registry, never from a client-supplied tenant value.

#### Scenario: Known realm scopes access to its tenant (US-1, US-2, US-3 — AC-1.1)
- **WHEN** a caller presents a credential issued by a known realm
- **THEN** access resolves to that realm's tenant only, on web and MCP

#### Scenario: Unknown or suspended realm fails closed (US-1, US-2 — AC-1.2)
- **WHEN** a caller presents a credential from an unknown realm, or
  from a suspended or deleted tenant
- **THEN** the call is rejected (unknown or deleted) or forbidden (suspended)

### Requirement: Credentials are validated fail-closed (FR-2)
Identity-provider credentials SHALL be validated against the issuing
realm's published signing keys, checking expiry, issued-at,
not-before, audience and issuer, with one pinned algorithm. A failed
identity credential SHALL NOT fall through to the next kind.

#### Scenario: Valid passes, invalid rejected (US-1, US-2 — AC-2.1)
- **WHEN** an expired, tampered, wrong-audience or wrong-issuer
  credential is presented
- **THEN** it is rejected and no other credential kind is tried

#### Scenario: Unexpected algorithm rejected (US-2 — AC-2.2)
- **WHEN** a credential is signed with an algorithm other than the
  pinned one
- **THEN** it is rejected

### Requirement: Web browser sign-in via Keycloak (FR-3)
When enabled, web sign-in SHALL offer a standard code-based redirect
flow through Keycloak ending in a local session; local form sign-in
SHALL remain alongside.

#### Scenario: Keycloak sign-in lands scoped (US-1 — AC-3.1)
- **WHEN** a tenant user completes the Keycloak redirect flow
- **THEN** the user is signed in, scoped to the signing realm's tenant

#### Scenario: Local sign-in retained (US-1 — AC-3.2)
- **WHEN** the identity provider is enabled and a user uses the
  local form sign-in
- **THEN** sign-in succeeds as before

### Requirement: MCP accepts an access token (FR-4)
The MCP endpoint SHALL accept a Keycloak access token as a bearer
credential, tried after the existing service, personal and session
credentials, returning the same caller identity shape as today.

#### Scenario: Realm token resolves to realm tenant (US-2 — AC-4.1)
- **WHEN** an MCP agent presents a valid realm access token
- **THEN** KB tools resolve to that realm's tenant stores only

#### Scenario: Existing credential order preserved (US-2, US-4 — AC-4.2)
- **WHEN** the identity provider is enabled
- **THEN** service, personal and session credentials still work in
  their existing order, with the identity token tried after them

### Requirement: Local profiles mirror Keycloak identity (FR-5)
Local profiles SHALL gain a (realm, subject) link via an additive
migration; first validated sign-in SHALL create a password-less
profile, and the role SHALL be re-synced from realm roles on every
sign-in (`dt-admin` → admin, `dt-scheduler` → scheduler, else
reader).

#### Scenario: First sign-in creates profile (US-1, US-2 — AC-5.1)
- **WHEN** a Keycloak user signs in for the first time
- **THEN** a local profile is created linked to (realm, subject),
  with no password, in the realm's tenant

#### Scenario: Role changes take effect on next sign-in (US-3 — AC-5.2)
- **WHEN** a user's realm role changes and the user signs in again
- **THEN** the local profile's role reflects the new realm role

### Requirement: Identity provider settings are config-first (FR-6)
All identity-provider settings SHALL live in the config layer
(environment → local config file → shipped defaults), defaulting to
disabled, with no host path in shipped code or defaults.

#### Scenario: Disabled by default (US-4 — AC-6.1)
- **WHEN** no identity-provider configuration is present
- **THEN** behaviour is identical to the 1.1.0 baseline and no
  identity-provider contact occurs

#### Scenario: No host paths shipped (US-4 — AC-6.2)
- **WHEN** shipped code and defaults are inspected
- **THEN** every identity-provider setting comes from the config
  layer and no host path appears

### Requirement: Health reports identity-provider state (FR-7)
Health SHALL report the identity provider as unconfigured /
reachable / unreachable and, when enabled, the number of known
realms; disabled SHALL not report as a failure.

#### Scenario: Health states are accurate (US-4 — AC-7.1)
- **WHEN** health is checked with the provider disabled, reachable
  or unreachable
- **THEN** it reports unconfigured, reachable or unreachable
  respectively, and disabled is not a failure

### Requirement: Provisioning creates the realm (FR-8)
Provisioning a tenant SHALL create the tenant record, per-tenant
stores and, when enabled and configured, a matching Keycloak realm
with two per-surface clients (`digital-twins-web` /
`digital-twins-mcp`, distinct audiences) and the three `dt-*`
roles, idempotently; a failed realm step leaves the tenant active
and retryable.

#### Scenario: Provisioning twice creates one of each (US-5 — AC-8.1)
- **WHEN** a new tenant is provisioned twice
- **THEN** exactly one tenant record, one realm, two clients and
  three roles exist, and a first sign-in ingests into its stores

#### Scenario: Realm step failure is retryable (US-5 — AC-8.2)
- **WHEN** provisioning finishes with the realm step failed
- **THEN** the tenant record stays active and the realm step is
  reported pending / retryable
