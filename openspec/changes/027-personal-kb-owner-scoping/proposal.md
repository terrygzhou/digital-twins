# Change: 027 — Personal KB Owner-Scoping (service-principal search visibility)

## Why
026 shipped the per-tenant Qdrant store gate (`kb-<slug>` hard boundary)
but the owner-filter semantics behind it are still install-global. In
`_kb_search_body` (`mcp/dispatch.py` L836) the filter is:

```
owner_tag = owner_tag_for(ctx.caller_email)   # f"{email}-ingest"
...Filter(must=[FieldCondition(key="meta.owner_tag",
                              match=MatchValue(value=owner_tag))])
```

When a per-tenant service token (auth tier 2) calls `kb_search`,
`ctx.caller_email` is `None` (the token mints no account) and
`owner_tag_for(None)` produces the literal string `"None-ingest"` — a
dead filter that matches no point. Live `kb-kb-pk` carries ~9,415
points stamped `meta.owner_tag = "svc@dt.local-ingest"` by the
install-tenant shared service token, so keyva's per-tenant service
principal ingests fine but retrieves nothing.

## What changes
1. **Search filter semantics (`_kb_search_body`).** When
   `ctx.caller_email is None` the `meta.owner_tag` filter is omitted
   entirely — the tenant collection is already a hard boundary
   (025 T1) so owner post-filtering is redundant at the tenant level.
   Personal callers (tier 3/4) keep the current per-owner filter.
2. **Ingest stamp consistency.** `kb_ingest` / `kb_ingest_folder`
   stamp `owner` as the caller's account email (tier 1/3/4) or
   `None` for a service principal (tier 2). When `owner=None` the
   Qdrant payload key is **omitted** (not `null` or `"None-ingest"`),
   so service principals can search the whole tenant collection
   without a dead-filter edge.
3. **Optional P2 backfill (out of scope for 027).** A one-shot CLI
   `digital-twins tenant reindex-owners <slug>` re-stamps existing
   points with the corrected owner. Shipped only if the P1 fix lands
   and a live tenant still has `"None-ingest"` residue.

## Non-goals
- No cross-tenant owner-visibility rules: tenant isolation remains
  025's hard Qdrant/Neo4j store gate.
- No new auth tier or credential type — service tokens (025 T3)
  stay as-is.
- No new config knobs: the behavior is implicit from the existing
  `ctx.caller_email` distinction.
- No backfill of existing `"None-ingest"` points — a follow-up
  change after 027 ships.
