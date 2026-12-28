# 029 — Data Model (additive `apply_v8`, `user_version` 7 → 8)

One migration, additive-only (Constitution VI / NFR-15), transactional,
same shape as `apply_v6`/`apply_v7` in `digital_twins/state/models.py`.
No existing row changes value; no table is dropped.

```sql
-- Identity mirror: link a local accounts row to its Keycloak identity.
-- password_hash is already nullable (models.py L20), so Keycloak-only
-- accounts carry NULL; local sign-in checks external_realm IS NOT NULL
-- first and answers "sign in with Keycloak" instead of hashing.
ALTER TABLE accounts ADD COLUMN external_subject TEXT;
ALTER TABLE accounts ADD COLUMN external_realm   TEXT;

-- One Keycloak identity == one local account (JIT provisioning is
-- get-or-create on this pair, not on email — email can change in
-- Keycloak; sub cannot).
CREATE UNIQUE INDEX IF NOT EXISTS idx_accounts_external
    ON accounts (external_realm, external_subject)
    WHERE external_realm IS NOT NULL;
```

No `tenants` change: the realm is derived from the slug (D1), so
`tenants` stays the single source of truth for
slug → `(qdrant_collection, neo4j_database)`. No new tables: sessions,
personal tokens, service tokens and audit rows are reused unchanged.

## Role sync on login

`realm_access.roles` (Keycloak access token) ∩ `{dt-admin, dt-scheduler,
dt-reader}` → highest wins (D5) → `accounts.set_role` if changed, then
`create_session` / MCP return. Role is re-synced every login, so a
Keycloak role change takes effect at next sign-in, not next deploy.
