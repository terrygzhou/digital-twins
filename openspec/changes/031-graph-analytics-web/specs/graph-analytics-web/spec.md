## Purpose
Behavior contract for the Graph Analytics Web surface: a
read-only channel-distribution report over the S4
`:SourceItem` graph, exposed via MCP tool and web endpoint,
with a web tab that visualizes the data.

## ADDED Requirements

### Requirement: `kb_graph_insights` MCP tool
`kb_graph_insights` SHALL return a JSON object with:
- `ok`: `true`
- `total_items`: integer count of all `:SourceItem` nodes
- `channels`: array of `{channel: string, count: int}`, sorted
  by `count` descending
- `isolated_items`: array of `{item_id: string, channel:
  string}` for items with zero siblings in their channel

When `channel` is provided in the input, the response SHALL
filter `channels` to that one entry and `isolated_items` to
items in that channel only.

#### Scenario: No filter
- **WHEN** `kb_graph_insights()` is called with no `channel`
  parameter
- **THEN** the response includes all channels and all isolated
  items

#### Scenario: Channel filter
- **WHEN** `kb_graph_insights(channel="hermes")` is called
- **THEN** the response `channels` array contains only the
  hermes entry, and `isolated_items` contains only hermes items

#### Scenario: Empty graph
- **WHEN** the graph has no `:SourceItem` nodes
- **THEN** the response is `{"ok": true, "total_items": 0,
  "channels": [], "isolated_items": []}`

### Requirement: Web endpoint `GET /api/graph/insights`
The endpoint SHALL return the same shape as the MCP tool's
response. It SHALL require an authenticated session (same gate
as `/api/kb/search`). When Neo4j is not configured, the
endpoint SHALL return 200 with `{"ok": true, "total_items": 0,
"channels": [], "isolated_items": [], "note": "neo4j not
configured"}`.

#### Scenario: Neo4j configured
- **WHEN** `GET /api/graph/insights` is called with a valid
  session and `neo4j.url` is set
- **THEN** the response is 200 with real channel data

#### Scenario: Neo4j not configured
- **WHEN** `GET /api/graph/insights` is called and `neo4j.url`
  is unset
- **THEN** the response is 200 with empty channels + a `note`
  field

### Requirement: Read-only
The graph insights API SHALL be read-only. It SHALL NOT write
to the graph, modify `:SourceItem` nodes, or create edges.

#### Scenario: No mutations
- **WHEN** `kb_graph_insights` is called
- **THEN** the graph state is unchanged (no MERGE, CREATE,
  SET, or DELETE Cypher is executed)

### Requirement: FR-7 tenant guard
When operating on a tenant database, `channel_summary()` and
`isolated_items()` SHALL verify the driver URL carries a
`?db=` pin and raise `ConfigError` if it does not (same
semantics as `graph_query._guard_db_pin`).

#### Scenario: Missing db pin on tenant
- **WHEN** `channel_summary(driver, tenant_install=True)` is
  called with a driver URL that has no `?db=` parameter
- **THEN** a `ConfigError` is raised

## MODIFIED Requirements
(None.)

## OUT OF SCOPE
- Graph editing / mutation.
- Real-time / websocket push.
- Cross-channel relationship discovery (the S4 graph has no
  inter-channel edges).
- Per-item detail page navigation.
