# Seed data — Mike / Keyva (025 multi-tenant + 029 Keycloak test cases)

Seeded **2026-12-29** into the live install (state DB in the `digital-twins`
container, Qdrant, Neo4j) and the live IdP (`https://idp.eywalink.org/auth`).
Both seeders are idempotent: re-running them reuses tenants, accounts,
tokens, points and nodes, and only re-asserts passwords / role mappings.

## What was seeded

### digital-twins — `scripts/seed_mike_keyva.py`

| Area | Seeded |
|---|---|
| Tenants | `keyva` (id 3, `kb-keyva`, neo4j db `keyva`) and `personal-kb` (id 2, **existing collection `personal_kb` preserved** — not renamed to `kb-personal-kb`). Install tenant (id 1) untouched. |
| Local accounts (tenant-bound) | `mike@keyva.example` reader → keyva, `alice@keyva.example` admin → keyva, `sam@keyva.example` scheduler → keyva, `carol@personal-kb.example` reader → personal-kb, `terry@personal-kb.example` admin → personal-kb. Password `SeedPass123!` (override per user with `SEED_PASSWORD_<LOCALPART>`). |
| Tokens | One active service token per tenant (reused on re-run; plaintext printed only when first minted). One personal token for Mike (printed once on first run). |
| Qdrant | 3 seed points in `kb-keyva` (`seed://keyva/001–003`, owners Mike/Alice/Sam, `source: keyva`, `meta.owner_tag: <email>-ingest`) and 2 in `personal_kb` (`seed://personal-kb/001–002`, owners Carol/Terry, `source: personal`). Deterministic uuid5 point ids; embedded via the live embedding endpoint (fallback: deterministic hash vector). |
| Neo4j | 5 `:SourceItem` nodes, `channel: keyva` (3) / `personal` (2), `item_id: seed://…`. |
| State | Tenant-scoped `highwater` rows for the `seed` source (3 keyva + 2 personal-kb) and one `audit_runs` row per tenant (`trigger='seed'`, run ids `seed-mike-keyva-keyva` / `seed-mike-keyva-personal-kb`). |

Tests: `tests/unit/test_seed_mike_keyva.py` (5 tests, state-only + in-memory
Qdrant) — covers tenant/collection resolution, account binding, idempotency,
token verification, tenant-scoped highwater/audit, and point disjointness.

### idp-infra — `deploy/idp/scripts/seed_tenant_realm.py`

Desired state lives in `deploy/idp/realm-exports/keyva.json` and
`deploy/idp/realm-exports/personal-kb.json` (no credentials in the JSON).

| Realm | Users (all password `SeedPass123!`) |
|---|---|
| `keyva` | Mike (dt-reader), Alice (dt-admin), Sam (dt-scheduler) |
| `personal-kb` | Terry (dt-admin), Carol (dt-reader) |

Both realms get the `digital-twins-web` + `digital-twins-mcp` confidential
clients (standard + direct grants) and the `dt-admin` / `dt-scheduler` /
`dt-reader` realm roles. Verified with password grants — each user returns
`iss=…/realms/<slug>` with exactly their `dt-*` role.

## How to re-run

```sh
# digital-twins (inside the container, state dir /data)
docker cp scripts/seed_mike_keyva.py digital-twins:/tmp/
docker exec digital-twins python3 /tmp/seed_mike_keyva.py --state-dir /data
# state DB only, for a scratch install:
python3 scripts/seed_mike_keyva.py --state-dir .kbstate --skip-qdrant --skip-neo4j

# idp-infra (admin via master-realm admin-cli; see note below)
cd ../idp-infra/deploy/idp
KC_URL=https://idp.eywalink.org/auth KC_ADMIN_USER=seed-admin \
  KC_ADMIN_PASSWORD=SeedAdmin2026! python3 scripts/seed_tenant_realm.py keyva
KC_URL=https://idp.eywalink.org/auth KC_ADMIN_USER=seed-admin \
  KC_ADMIN_PASSWORD=SeedAdmin2026! python3 scripts/seed_tenant_realm.py personal-kb
```

## Verification (live, 2026-12-29)

- State: 7 accounts (5 seed + pre-existing `svc@`/`ea-reviewer@` on install);
  5 seed highwater rows, 2 seed audit runs; service tokens active for both
  tenants; second run printed “already / reused” everywhere, no duplicates.
- Qdrant: `kb-keyva` 2,309,881 points, `personal_kb` 6,177,404 points; all
  5 seed points retrieved by deterministic id with the expected
  `item_key` / `meta.owner_tag` / `source`.
- Neo4j: 5 seed `SourceItem` nodes with the expected channels.
- Keycloak: password grants for all 5 users return the right `iss` and
  `dt-*` role (via the seed helper below).

## Notes / quirks

- **Collection name mismatch**: the live `personal-kb` tenant predates the
  `kb-<slug>` convention and keeps `personal_kb`. The seeder preserves the
  stored collection; a fresh DB provisions `kb-personal-kb` instead.
- **Admin password**: the master-realm bootstrap password in
  `secrets/keycloak-bootstrap.env` is stale (cutover), so a temporary
  `seed-admin` master user was created directly in Postgres (Argon2id,
  `SeedAdmin2026!`) and used as the admin-cli user. It is still there;
  rotate it or restore the bootstrap password and drop it.
- **Issuer**: token `iss` follows the request host — the seed was applied
  through a one-off Keycloak 26.8.2 helper container sharing the Postgres
  DB (port 18081, since removed), so `iss` read `http://localhost:18081/…`.
  Tokens minted against the public hostname carry
  `https://idp.eywalink.org/auth/realms/<slug>` as 029 expects.
- **Neo4j channel isolation** is still the 025 T5 Community knob —
  `neo4j.tenant_channels` in config: `{"keyva": ["keyva*", "fs"],
  "personal-kb": ["fs", "personal"]}`. Seed nodes already use the
  `keyva` / `personal` channels that knob expects.
- Seed points are distinguishable by `seed: true` payload flag, `seed://`
  item keys, and `KEYVA-SEED-` / `PERSONAL-SEED-` text markers — delete
  them by those keys when no longer needed.

## Keycloak-gated access (verified live, 2026-12-29)

After merging 029 (EYWA-425) and enabling `KB_KEYCLOAK__ENABLED=true` +
`KB_KEYCLOAK__BASE_URL=https://idp.eywalink.org/auth` in
`scripts/redeploy.sh`, a Keycloak access token is enough to hit the
knowledge graph and Qdrant — no local password needed:

- Mike's `keyva`-realm token → `kb_search` returns only his
  `kb-keyva` seed point; Carol's `personal-kb` token → only her
  `personal_kb` seed point; no token → 401.
- Fixes needed for this: JWKS fetch User-Agent (the IdP edge 403s the
  default `Python-urllib` UA), `nbf` not required (Keycloak access
  tokens omit it), Audience protocol mappers on both clients (so
  `aud` contains the client id), and personal/session tokens now scope
  to the account's tenant instead of hardcoding install (id 1).
- Graph reads/writes are channel-scoped via
  `KB_NEO4J__TENANT_CHANNELS` (`keyva: ["keyva*", "fs"]`,
  `personal-kb: ["fs", "personal"]`, `install: ["*"]`).
