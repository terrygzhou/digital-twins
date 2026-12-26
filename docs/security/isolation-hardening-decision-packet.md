# Decision packet: multi-tenant isolation hardening (digital-twins)

**Status:** Draft for Terry's decision. **Date:** 2026-12-27
**Scope:** Isolation of tenants on shared Neo4j + Qdrant. This is *separate*
from EYWA-402 credential rotation — rotation invalidates leaked copies; it
does not create tenant boundaries. Sequence: EYWA-402 first, then this.

## Live facts (verified 2026-12-27)

- Tenants in `/data/state.db`: `install` (id 1, legacy shared collection +
  default DB) and `personal-kb` (id 2, Qdrant collection `personal_kb`).
  Both have empty `neo4j_database`.
- Neo4j: **Community** (`dbms.components()` → `community`; image
  `neo4j/neo4j:5.18-community` in compose). Only one database exists:
  `neo4j` (default).
- Qdrant: one shared instance (`qdrant/qdrant:v1.18.0`, ports 0.0.0.0:6333-6334),
  collections include `personal_kb`, `kb-keyva`, `mem0_terry`, etc.
- `neo4j.edition` / `neo4j.channel_scope` / `neo4j.tenant_channels` are all
  unset in `kb.local.yml` → FR-7 guard (`digital_twins/guard.py`) is
  **dormant**. Isolation today = Qdrant collection name + app-layer
  channel scope, nothing enforced.
- Credentials are platform-shared: one Neo4j `neo4j` admin user, one
  instance-wide Qdrant API key. Any holder reaches every tenant's data.

## Options

### A — Activate the Community guard (recommended, near term)

Set `neo4j.edition: community` and a per-tenant `neo4j.tenant_channels`
mapping in `kb.local.yml`; restart `digital-twins`. The guard is already
wired at call sites and is fail-closed: a tenant-scoped query without a
resolved channel scope raises `ConfigError`. Qdrant stays
collection-per-tenant (already true for `personal-kb`).

- **Isolation strength:** Query-time only. A buggy query or direct Bolt
  access bypasses it; data remains physically commingled in one DB.
- **Cost / effort:** No licence, no infra change. Effort = defining the
  channel mapping correctly (`prefix*` expands against configured
  `channels`) and verifying existing graph nodes are channel-tagged —
  flipping the guard before that check breaks tenant reads.
- **Rollback:** Unset the three knobs → guard dormant again.

### B — Neo4j Enterprise: per-tenant databases + per-tenant users

Swap to an Enterprise image, `CREATE DATABASE <slug>` per tenant
(`cli.py` already attempts this and degrades gracefully on Community),
pin driver URLs with `?db=<slug>` (`build_tenant_driver_url`), and grant
per-tenant DB users instead of one admin.

- **Isolation strength:** Real database boundary on Neo4j; per-tenant
  users limit cross-tenant access even with a leaked credential.
- **Cost / effort:** Neo4j Enterprise is a commercial licence. Migration
  (`backfill.py` exists, currently a no-op on Community), re-provision
  both tenants, move KeyVA to its own DB. Qdrant isolation unchanged.
- **Rollback:** Revert image, migrate data back to the default DB.

### C — Per-tenant Qdrant instances

One Qdrant container + volume + API key per tenant. Requires
per-tenant `qdrant.url` / `qdrant.api_key` resolution (today the client
reads a single global `qdrant.api_key` in `cli.py`, `health.py`,
`research/pipeline.py`).

- **Isolation strength:** Hard boundary on the vector store (the only
  store currently enforcing any tenant separation).
- **Cost / effort:** RAM/CPU per instance, more backup/restore surface,
  and code changes for per-tenant client construction. Neo4j unchanged.
- **Rollback:** Keep the shared instance running until per-tenant
  instances are verified, then decommission.

### D — Status quo (rotation only)

EYWA-402 rotation + Qdrant key enforcement, no isolation change.
**Not recommended as the end state** for a multi-tenant platform; acceptable
only as the interim step before A.

## Recommendation

1. **Now:** EYWA-402 rotation window (all-tenants outage, per-tenant verify).
2. **Next:** Option A — activate the Community guard once channel-tag
   coverage is verified. Cheap, reversible, and uses code that exists.
3. **Decide B/C later** when a tenant is customer-facing, regulated, or
   the tenant count grows past a handful — B for graph isolation, C for
   vector isolation; they are independent and can be done separately.

## Acceptance criteria (whichever option is chosen)

- A tenant can only read/write its own Qdrant collection(s) and Neo4j
  data — proven by a cross-tenant query test returning no data, not by
  config inspection.
- Provisioning a new tenant creates its isolated stores automatically
  and rejects unscoped access (fail-closed).
- Rotation of one tenant's credentials (where per-tenant credentials
  exist) does not break other tenants.
- KeyVA and host-side scripts still work, or are explicitly migrated.

## Decision needed from Terry

- Approve sequencing (A after EYWA-402; B/C deferred)?
- Is Neo4j Enterprise licence spend on the table at all, or is
  Community + channel partitioning the intended ceiling?
