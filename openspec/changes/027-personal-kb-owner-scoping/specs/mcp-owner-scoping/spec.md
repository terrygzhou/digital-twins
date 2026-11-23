## Purpose
Behavior contract for owner-scoping on the MCP KB tools
(`kb_search`, `kb_ingest`, `kb_ingest_folder`) when the caller is
a per-tenant service principal (auth tier 2, `caller_email=None`)
on a provisioned tenant's hard Qdrant boundary.

## ADDED Requirements

### Requirement: Service principals see the whole tenant collection
When a caller authenticated by a per-tenant service token
(auth tier 2, `MCPContext.caller_email is None`) invokes
`kb_search` on a provisioned tenant's store, the query SHALL
**not** apply a `meta.owner_tag` filter. The `kb-<slug>`
collection boundary (025 T1) IS the tenant boundary; the
owner post-filter is redundant for service principals.

#### Scenario: Per-tenant service token sees all points
- **WHEN** a keyva per-tenant service token calls `kb_search`
  on collection `kb-keyva` which contains 100 points
  (some stamped `meta.owner_tag = "svc@dt.local-ingest"`, some
  unstamped)
- **THEN** the query returns matches across all 100 points,
  not a dead-filter zero-result

#### Scenario: No `None-ingest` dead filter
- **WHEN** `caller_email is None`
- **THEN** the `query_points` call passes `query_filter=None`
  (or an empty filter with no `meta.owner_tag` condition)

### Requirement: Personal accounts keep per-user owner scoping
When a caller authenticated by a personal or session token
(auth tier 3/4, `caller_email` is a non-null email) invokes
`kb_search`, the query SHALL apply the `meta.owner_tag =
owner_tag_for(caller_email)` filter (unchanged from 003/004
behavior).

#### Scenario: Personal token sees only own points
- **WHEN** `user@x.com` (tier 3) calls `kb_search` on
  `kb-keyva`
- **THEN** only points with `meta.owner_tag =
  "user@x.com-ingest"` are returned

#### Scenario: Shared service token keeps its owner tag
- **WHEN** the install-tenant shared service token
  (`DT_SERVICE_TOKEN`) calls `kb_search` with
  `service_account_email = "svc@dt.local"`
- **THEN** the filter is `meta.owner_tag =
  "svc@dt.local-ingest"` (unchanged, matching the ~9,415
  live points in `kb-kb-pk`)

### Requirement: Ingest owner stamp is consistent with search
`kb_ingest` and `kb_ingest_folder` SHALL stamp the Qdrant
payload `owner` field as `MCPContext.caller_email` (the
service-account email for tier 1/3/4, `None` for tier 2). The
pipeline's derived `owner_tag` is `f"{owner}-ingest"` when
`owner` is truthy, `None` when `owner is None` — **never**
the literal string `"None-ingest"`.

#### Scenario: Per-tenant service token ingest stamps no owner
- **WHEN** a keyva per-tenant service token calls
  `kb_ingest_folder`
- **THEN** each written point's payload has `"owner": None`
  and `"owner_tag": None` (key omitted or null, not
  `"None-ingest"`)

#### Scenario: Personal token ingest stamps own owner
- **WHEN** `user@x.com` calls `kb_ingest_folder`
- **THEN** each written point's payload has `"owner":
  "user@x.com"` and `"owner_tag": "user@x.com-ingest"`

## MODIFIED Requirements

(None — 025/026 requirements unchanged.)

## OUT OF SCOPE (tracked in tasks.md P2)
- Re-stamping existing `"None-ingest"` or null-owner points
  (P2 backfill, `digital-twins tenant reindex-owners`).
- Cross-tenant owner visibility (tenant isolation is 025's
  hard store gate).
- New auth tiers or credential types.
