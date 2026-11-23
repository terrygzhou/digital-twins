# Tasks — 031 Graph Analytics Web

## P1 — graph_insights module

- [ ] **T001** — Unit test (RED):
  `graph_insights.channel_summary(driver)` with a mocked driver
  returning 3 channel rows returns them sorted by count DESC.
  Place in `tests/unit/test_graph_insights.py`.
- [ ] **T002** — Unit test (RED):
  `graph_insights.isolated_items(driver)` with a mocked driver
  returning 1 isolated item returns `[{"item_id": ..., "channel":
  ...}]`.
- [ ] **T003** — Unit test (RED): `channel_summary(driver,
  tenant_install=True)` with a driver URL missing `?db=` raises
  `ConfigError` (FR-7 guard).
- [ ] **T004** — Implement `digital_twins/ingest/graph_insights.py`
  with `channel_summary()` and `isolated_items()`. GREEN on
  T001–T003.

## P1 — MCP tool `kb_graph_insights`

- [ ] **T005** — Unit test (RED): `registry.py` includes a
  `kb_graph_insights` entry with inputSchema `{channel?: string}`.
- [ ] **T006** — Unit test (RED): `dispatch.py::_kb_graph_insights_body`
  with no `channel` filter returns
  `{"ok": true, "total_items": N, "channels": [...],
  "isolated_items": [...]}`.
- [ ] **T007** — Unit test (RED): `_kb_graph_insights_body` with
  `channel="hermes"` filters `channels` to the hermes entry only.
- [ ] **T008** — Implement `kb_graph_insights` in
  `digital_twins/mcp/registry.py` + `dispatch.py`. GREEN on
  T005–T007.

## P1 — Web endpoint

- [ ] **T009** — Unit test (RED): `GET /api/graph/insights`
  returns 200 with `{"ok": true, ...}` when Neo4j is configured.
- [ ] **T010** — Unit test (RED): `GET /api/graph/insights`
  returns 200 with empty channels + a note when Neo4j is not
  configured.
- [ ] **T011** — Implement the route + handler in
  `digital_twins/web/app.py`. GREEN on T009/T010.

## P2 — Web UI

- [ ] **T012** — Add a "Graph Insights" tab to
  `web/static/index.html` + `style.css`. On tab click, fetch
  `/api/graph/insights` and render a CSS bar chart + isolated-items
  table.

## P2 — Integration test

- [ ] **T013** — Integration test:
  `tests/integration/test_graph_insights_e2e.py` — ingest a
  document → verify the item appears in `channel_summary` →
  verify `kb_graph_insights` returns the channel.

## Standing guards

- [ ] **T014** — `pytest tests/unit/test_graph_insights.py`
  green.
- [ ] **T015** — `pytest tests/integration/test_portability.py
  tests/unit/test_knob_docs.py` green.
