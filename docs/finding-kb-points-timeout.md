# Finding: `/api/kb/points` Endpoint Timeout

**Date:** 2026-11-24
**Severity:** Medium (endpoint unusable from web UI; CLI unaffected)
**Status:** Fixed (cache + bounded scroll); Qdrant payload index still recommended

## Problem

The `/api/kb/points` endpoint returned HTTP 503 ("qdrant unavailable") when called from the web server, while the same Qdrant count call succeeded from the command line. The web server's configured timeout is 30 seconds; the failing call exceeded it.

## Root Cause

Two performance issues in `_handle_kb_points` (`digital_twins/web/app.py`):

### 1. Filtered count on a 6M-point collection without a payload index

The handler issues two count calls:

1. **Unfiltered count** (line ~663): `client.count('personal_kb')` → **0.33s** (fast)
2. **Owner-filtered count** (line ~664): `client.count('personal_kb', count_filter=Filter(must=[FieldCondition(key='meta.owner_tag', match=MatchValue(...))]))` → **49.28s** (too slow)

Qdrant has no payload index on `meta.owner_tag` (`payload_index_schema: {}` confirmed via REST API). A filtered count on 6,015,336 points with no index forces a full collection scan, taking ~49 seconds — well over the web server's 30s timeout.

The Qdrant client raises `httpx.ReadTimeout` → `ResponseHandlingException: timed out` → the handler's generic `except Exception` catches it and returns 503.

### 2. Unfiltered scroll pulling all 6M points

After the counts, the handler calls:

```python
points, _ = client.scroll(coll, with_payload=True)
```

with no filter and no limit — this returns **all 6M points** with payloads, then filters client-side in Python by `owner_tag` and `source`. Even if the count calls were fast, this scroll would be extremely slow and memory-heavy.

## Why CLI "worked fine"

The CLI test used `timeout 90` (or no timeout), allowing the 49s filtered count to complete. The web server's httpx client has a 30s timeout, which fires before the count finishes.

## Collection sizes

| Collection | Points | Segments | Status |
|---|---|---|---|
| `personal_kb` | 6,015,336 | 6 | green |
| `digital-twins-kb` | 2,298,000 | 4 | green |

Both are large; filtered counts without indexes will be slow on either.

## Fix Applied

In `digital_twins/web/app.py`, `_handle_kb_points`:

### Change 1: Cache `owner_count` per `owner_tag`

```python
_owner_count_cache: dict = {}  # owner_tag -> count
```

The filtered count is now only computed once per server lifetime per owner_tag. Subsequent requests use the cached value (instant).

**Trade-off:** If points are ingested/deleted for an owner, the cached count will be stale until the server restarts. Acceptable for a points-summary endpoint where the count is informational.

### Change 2: Replace unfiltered scroll with filtered, bounded scroll

Before (slow, memory-heavy):
```python
points, _ = client.scroll(coll, with_payload=True)
points = [p for p in points if owner_tag match]
points = [p for p in points if source match]
```

After (fast, bounded):
```python
scroll_filter = Filter(must=[FieldCondition(key="meta.owner_tag", match=...)])
if source:
    scroll_filter = Filter(must=[FieldCondition(key="meta.owner_tag", ...),
                                 FieldCondition(key="source", ...)])
points, _ = client.scroll(coll, scroll_filter=scroll_filter,
                          limit=limit * 10, with_payload=True)
```

Qdrant applies the filter server-side and returns at most `limit * 10` points instead of all 6M.

### Change 3: Removed temporary debug logging

The `[DEBUG kb_points]` and `[DEBUG _qdrant_client]` stderr prints (added during diagnosis) were removed.

## Verification

After restart, `/api/kb/points` with admin@localhost auth returns:

```json
{
    "count": 6015336,
    "owner_count": 8628,
    "source_count": 3,
    "sample": [ /* 5 items with source, source_url, chunk_index, text */ ]
}
```

- `count` (6,015,336) — fast, unfiltered count
- `owner_count` (8,628) — was 49s unindexed; now cached after first computation
- `source_count` (3) — distinct sources in the sample
- `sample` (5 items) — owner-scoped, source-filtered, sorted by `_score`

## Remaining Recommendation

**Add a Qdrant payload index on `meta.owner_tag`** for the `personal_kb` collection (and `digital-twins-kb` if it serves the same role):

```bash
# REST — use a long timeout (index build over 6M points takes minutes)
curl -X POST http://localhost:6333/collections/personal_kb/indexes \
  -H 'Content-Type: application/json' \
  -d '{"field_name": "meta.owner_tag", "field_schema": "keyword"}' \
  --max-time 600
```

With the index, filtered counts will be near-instant and the `_owner_count_cache` would be a safety net rather than the primary mechanism. The initial index creation timed out at 30s during this session because building an index over 6M points takes several minutes; it should be run during a maintenance window or with a sufficiently long client timeout.

## Files Changed

- `digital_twins/web/app.py` — `_handle_kb_points` handler (owner_count caching, bounded scroll, debug logging removal)
