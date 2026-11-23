# Design — 031 Graph Analytics Web

## Context
The S4 graph has one `:SourceItem` node per ingested item,
partitioned by `channel` (e.g. `"hermes"`, `"pi"`, `"dsh"`).
The graph has no edges between nodes (the S4 shape is
node-only — relationships are implicit in the channel
partitioning). `graph_query.py` provides item-level reads
(`expand_relatives`, `provenance`) but no channel-level
aggregation. 031 adds that aggregation layer + a web surface.

## Decision: server-side Cypher aggregation, client-side bar chart

### graph_insights.py (new module)

Two public functions, both accepting a driver-shaped object
(same minimal surface as `graph_query.py`: `.session()` →
`.run(query, **params).data()`):

```python
CHANNEL_SUMMARY = (
    "MATCH (si:SourceItem) "
    "RETURN si.channel AS channel, count(*) AS count "
    "ORDER BY count DESC"
)

ISOLATED_ITEMS = (
    "MATCH (si:SourceItem) "
    "WHERE NOT EXISTS { "
    "  MATCH (sib:SourceItem) "
    "  WHERE sib.channel = si.channel AND sib.item_id <> si.item_id "
    "} "
    "RETURN si.item_id AS item_id, si.channel AS channel"
)

def channel_summary(driver, tenant_install: bool = False)
                   -> list[dict]:
    """Return [{"channel": str, "count": int}, ...] sorted by
    count DESC."""
    if tenant_install:
        _guard_db_pin(driver, "channel_summary")
    with driver.session() as session:
        rows = session.run(CHANNEL_SUMMARY).data()
    return [dict(r) for r in rows]


def isolated_items(driver, tenant_install: bool = False)
                  -> list[dict]:
    """Return [{"item_id": str, "channel": str}, ...] for items
    with zero siblings in their channel."""
    if tenant_install:
        _guard_db_pin(driver, "isolated_items")
    with driver.session() as session:
        rows = session.run(ISOLATED_ITEMS).data()
    return [dict(r) for r in rows]
```

The `_guard_db_pin` helper is shared from `graph_query.py`
(imported, not duplicated — same FR-7 guard semantics).

### MCP tool: `kb_graph_insights`

inputSchema:
```json
{
  "type": "object",
  "properties": {
    "channel": {"type": "string", "description": "Optional: filter to one channel."}
  }
}
```

Response:
```json
{
  "ok": true,
  "total_items": 142,
  "channels": [
    {"channel": "hermes", "count": 87},
    {"channel": "pi", "count": 55}
  ],
  "isolated_items": [
    {"item_id": "hermes/2024-01-15-foo.md", "channel": "hermes"}
  ]
}
```

When `channel` is provided, `channels` is filtered to that one
entry and `isolated_items` is filtered to items in that channel.

### Web endpoint: `GET /api/graph/insights`

- Auth: any authenticated session (same gate as `/api/kb/search`).
- Response: same shape as the MCP tool.
- If Neo4j is not configured (`neo4j.url` absent), return
  `200 {"ok": true, "total_items": 0, "channels": [],
  "isolated_items": [], "note": "neo4j not configured"}` —
  the endpoint is always reachable; it just reports an empty
  graph.

### Web UI — "Graph Insights" tab

- A new tab in `web/static/index.html` (vanilla HTML/JS, no
  framework).
- On tab click, `fetch("/api/graph/insights")` and render:
  - A horizontal bar chart (CSS `width: percentage` — no JS
    charting library).
  - A table of isolated items with a warning badge.
- Manual refresh only (no polling, no websocket).

## Test matrix

| Scenario | Expected |
|---|---|
| `channel_summary(driver)` with 3 channels | Returns 3 rows sorted by count DESC |
| `isolated_items(driver)` with 1 isolated item | Returns `[{"item_id": ..., "channel": ...}]` |
| `kb_graph_insights` with no `channel` filter | Returns all channels + all isolated items |
| `kb_graph_insights(channel="hermes")` | Returns only hermes channel + hermes isolated items |
| `GET /api/graph/insights` with Neo4j unconfigured | Returns 200 with empty channels + note |
| `GET /api/graph/insights` with Neo4j configured | Returns 200 with real channel data |

## Files touched (expected)
- `digital_twins/ingest/graph_insights.py` (new)
- `digital_twins/mcp/registry.py` — new tool entry
- `digital_twins/mcp/dispatch.py` — new handler
- `digital_twins/web/app.py` — new route + handler
- `digital_twins/web/static/index.html` + `style.css` — tab + chart
- `tests/unit/test_graph_insights.py`
- `tests/integration/test_graph_insights_e2e.py`

## Consistency Review
- **Qdrant**: No direct changes; the feature reads from the per‑tenant collection via existing `kb_search` logic, which respects the `owner_tag` filter as defined in feature 027.
- **Neo4j**: Introduces aggregation queries (`CHANNEL_SUMMARY`, `ISOLATED_ITEMS`) that reuse the `_guard_db_pin` guard from `graph_query.py`, keeping tenant‑install safety consistent.
- **Graph Schema**: Operates on the existing `SourceItem` nodes, preserving the shape required by other components.
