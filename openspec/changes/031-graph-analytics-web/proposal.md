# Change: 031 — Graph Analytics Web

## Why
The S4 graph (`:SourceItem` nodes, channel-partitioned) is written by
the ingest pipeline and read by `graph_query.expand_relatives` /
`provenance`, but **no user-facing surface** exposes graph
structure. The web app has no "graph insights" tab, and there is no
MCP tool to query graph statistics. Operators cannot see *what* is in
the graph, *how many* items per channel, or *which* items are
isolated (no siblings). 031 adds a server-side graph-insights API
and a web tab that visualizes the channel distribution + top items.

## What changes
1. **New MCP tool `kb_graph_insights`**:
   - inputSchema: `{tenant_id?: integer, channel?: string}`
   - Returns:
     ```json
     {
       "ok": true,
       "total_items": 142,
       "channels": [
         {"channel": "hermes", "count": 87, "top_items": [
           {"item_id": "...", "content_hash": "..."}, ...
         ]},
         ...
       ],
       "isolated_items": [
         {"item_id": "...", "channel": "..."}, ...
       ]
     }
     ```
   - "isolated" = items with zero siblings in their channel
     (no other `:SourceItem` in the same channel).
2. **Web endpoint `GET /api/graph/insights`**:
   - Same shape as the MCP tool's response.
   - Auth: any authenticated session (same gate as `/api/kb/search`).
3. **Web UI — "Graph Insights" tab**:
   - Renders the channel distribution as a bar chart (pure HTML/CSS,
     no JS library).
   - Lists top items per channel (expandable).
   - Highlights isolated items (warning badge).
4. **New `digital_twins/ingest/graph_insights.py`**:
   - `channel_summary(driver, tenant_install=False) -> list[dict]`
     — Cypher: `MATCH (si:SourceItem) RETURN si.channel AS
     channel, count(*) AS count` +
     `MATCH (si:SourceItem) WHERE NOT EXISTS { MATCH (sib:SourceItem)
     WHERE sib.channel = si.channel AND sib.item_id <> si.item_id }
     RETURN si.item_id, si.channel`.
   - `top_items(driver, channel, limit=5, tenant_install=False)
     -> list[dict]` — Cypher: top-N by `item_id` (the graph has no
     timestamp; item_id is the only ordering key).
5. **Config knobs**: none — this is a pure read surface over
   existing graph data.

## Non-goals
- **No graph editing** — read-only insights.
- **No real-time / websocket push** — the tab is a manual-refresh
  page.
- **No cross-channel relationship discovery** — the S4 graph has no
  inter-channel edges; this is a channel-distribution report, not a
  relationship explorer.
- **No per-item detail page** — clicking an item_id does not
  navigate to a detail view (that's a P2 follow-up).

## Capabilities
- **Added Capability**: `graph-analytics-web` — a read-only
  server-side graph-insights API (MCP tool + web endpoint) and a
  web tab that visualizes channel distribution + isolated items.

## Impact
- Affected code: new `digital_twins/ingest/graph_insights.py`,
  `digital_twins/mcp/registry.py` + `dispatch.py` (new tool),
  `digital_twins/web/app.py` (new route + handler),
  `digital_twins/web/static/index.html` + `style.css` (Graph
  Insights tab), tests.
- Unaffected: graph write path (pipeline), `graph_query.py`
  (read path unchanged — this feature adds a *new* read path,
  does not modify the existing one), auth tiers, ingest pipeline.
- Semver: **MINOR** (new read-only surface; no existing contract
  changes).
