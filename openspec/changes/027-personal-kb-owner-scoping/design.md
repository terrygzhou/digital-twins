# Design — 027 Personal KB Owner-Scoping

## Context
025 T1 created the hard per-tenant Qdrant boundary
(`kb-<slug>` collection). 026 wired `ctx.tenant_stores` into the
five `_TENANT_STORE_TOOLS` bodies. But the **owner** filter inside
those bodies was still install-global:

```
# mcp/dispatch.py L836 (_kb_search_body)
owner_tag = owner_tag_for(ctx.caller_email)
# accounts.py L120: f"{email}-ingest"
```

For a per-tenant service token (auth tier 2) `caller_email=None`,
so `owner_tag_for(None)` → the literal string `"None-ingest"` —
a filter that matches no point in `kb-kb-pk`.

The ~9,415 live points in `kb-kb-pk` all carry
`meta.owner_tag = "svc@dt.local-ingest"` (stamped by the
install-tenant shared service token `svc@dt.local`). The keyva
tenant ingests via `kb_ingest_folder` with the same shared token,
so all of keyva's content lives under that owner tag too.

## Decision: drop the filter when `caller_email is None`

```python
# _kb_search_body (post-fix)
owner_tag = (
    None if ctx.caller_email is None
    else owner_tag_for(ctx.caller_email)
)
if owner_tag is not None:
    query_filter = Filter(must=[FieldCondition(
        key="meta.owner_tag",
        match=MatchValue(value=owner_tag))])
else:
    query_filter = None  # tenant boundary is enough
```

- **Service principals (tier 2):** no owner filter. The
  `kb-<slug>` collection **is** the tenant boundary; the
  `tenant_stores` gate (026 FR-1) already guarantees the right
  collection. Searching the whole tenant collection is the
  intended behavior — service principals are agents, not users
  with per-user visibility.
- **Personal accounts (tier 3/4):** unchanged. `caller_email` is
  set, `owner_tag_for` produces a real tag, the filter is
  applied.
- **Shared service token (tier 1):** `caller_email =
  "svc@dt.local"`, `owner_tag = "svc@dt.local-ingest"`.
  Behavior unchanged — the filter matches the 9,415 points.

### Edge case: install tenant with `kb_ingest` via service token

When a shared service token (tier 1) calls `kb_ingest` /
`kb_ingest_folder`, the pipeline runs with `owner =
"svc@dt.local"`, stamping `meta.owner_tag =
"svc@dt.local-ingest"`. A subsequent `kb_search` by the same
service token filters on that tag → matches. No dead-filter path.

### Edge case: per-tenant service token ingest + search

When a per-tenant service token (tier 2) calls `kb_ingest`,
`caller_email=None` → pipeline runs with `owner=None` →
`"owner_tag": None` in the payload. The P1 fix drops the owner
filter on `kb_search` for this caller, so all points in
`kb-kb-pk` are visible, including those stamped by the shared
service token. This is the **intended** behavior: the tenant's
content is the tenant's, and the service principal operates on
the tenant's behalf.

## Pipeline owner-tag stamp (unchanged, clarified)

```python
# ingest/pipeline.py L345-346
"owner": owner,
"owner_tag": f"{owner}-ingest" if owner else None
```

When `owner=None` the payload key `owner_tag` is `None` (not
omitted). Qdrant stores `None` as a missing field; the
`FieldCondition` filter for `meta.owner_tag` matches only
points whose value is non-null. This is acceptable: the P1
filter-omission path is the search contract, and existing
points with `owner_tag=None` are invisible to personal
account searches (as intended — they belong to no user).

A P2 backfill (out of 027 scope) can re-stamp `"None-ingest"`
or `null` points with a tenant-appropriate owner tag if a
tenant needs per-user visibility within its own collection.

## Test matrix

| Caller credential | `caller_email` | `kb_search` filter | `kb_ingest` owner | Expected |
|---|---|---|---|---|
| Shared svc token (tier 1) | `"svc@dt.local"` | `"svc@dt.local-ingest"` | `"svc@dt.local"` | Own points match; dead-filter path closed |
| Per-tenant svc token (tier 2) | `None` | (none) | `None` | Whole tenant collection visible; no `"None-ingest"` |
| Personal token (tier 3) | `"user@x.com"` | `"user@x.com-ingest"` | `"user@x.com"` | Per-user slice, unchanged |
| Session token (tier 4) | `"user@x.com"` | `"user@x.com-ingest"` | `"user@x.com"` | Per-user slice, unchanged |

## Files touched (expected)
- `digital_twins/mcp/dispatch.py` — `_kb_search_body`
  (filter-omission branch)
- `tests/unit/test_mcp_dispatch.py` or equivalent — new
  scenario for `caller_email=None` search returning
  `query_filter=None`
- `tests/integration/` — per-tenant service token end-to-end
  search visibility test (existing points visible)

## Consistency Review
- **Qdrant**: Uses the per‑tenant collection `kb-<slug>` as defined in feature 025, matching the Qdrant design.
- **Owner‑tag handling**: The filter is omitted when `caller_email` is `None`; Qdrant stores a missing field for `None`, so the query correctly matches all points in the tenant collection.
- **Neo4j**: No modifications; therefore fully compatible with the existing Neo4j schema.
