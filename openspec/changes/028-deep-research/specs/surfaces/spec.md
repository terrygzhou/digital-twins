## Purpose

User-facing surface contract for Deep Research (028). Bridges the gap
between the as-built core (`digital_twins/research/pipeline.py::run_research`
and `list_runs`) and the three surfaces a user actually touches: the MCP
tool, the Web REST API, and the Web UI. All three surfaces are thin
adapters over the same core pipeline; they MUST NOT re-implement search,
synthesis, or ingestion logic.

This spec is authoritative on the *surface* (tool name, inputSchema,
endpoint paths, response shapes, error codes, role gating). It does not
re-derive the core pipeline contract — that lives in
`specs/deep-research/spec.md`. Where the two files disagree on vocabulary
(e.g. status literal), this file wins for surface responses and the core
file wins for internal behavior.

## As-built core (fixed points the surfaces adapt to)

- Entry: `run_research(cfg, db, topic, max_results=5, ingest=False) -> dict`
- Return dict: `{"run_id", "status", "topic", "provider", "answer",
  "ingested_point_ids", "error"}` where `status ∈ {"success", "failure",
  "disabled"}`.
- List: `list_runs(db, status=None, limit=50) -> list[dict]`
- Shipped knobs (6): `research.web_provider` (str, `"disabled"`),
  `research.tavily_api_key` (str|None), `research.serpapi_key` (str|None),
  `research.searxng_url` (str|None), `research.max_results` (int, `5`),
  `research.ingest` (bool, `False`).

### Known wiring divergence (must be reconciled before surfaces ship)

`digital_twins/research/providers.py::get_provider` still reads the
un-shipped design knobs `research.api_key_env` (default
`"TAVILY_API_KEY"`) and `research.timeout_s` (default `30`), but the
shipped knob set exposes per-provider key knobs
(`tavily_api_key` / `serpapi_key`) and no `api_key_env` / `timeout_s`.
The surfaces below assume this divergence is reconciled so that the
provider selection actually honors the six shipped knobs. Reconciling it
is task S0 (see `tasks.md`).

## ADDED Requirements

### Requirement: MCP tool `kb_deep_research` exposes the research pipeline

An MCP tool named `kb_deep_research` SHALL be registered in
`digital_twins/mcp/registry.py` via a `_kb_deep_research_schema()`
builder and dispatched in `digital_twins/mcp/dispatch.py`. The tool's
`inputSchema` SHALL accept:

- `topic` (string, **required**): the research question.
- `max_results` (integer, optional): override for `research.max_results`;
  MUST be clamped to `[1, 50]`.
- `ingest` (boolean, optional): default `false`. When `true`, source
  pages are ingested into the KB (subject to the core pipeline's
  NFR-14 dedup).

The tool SHALL call `run_research(cfg, db, topic, max_results, ingest)`
and SHALL wrap its return value in the standard MCP envelope
`{"ok": bool, ...}`. On success the envelope SHALL carry the core dict's
fields under top-level keys. The tool SHALL be role-gated to the
`trigger_run` capability (operator/admin), matching the other
run-triggering KB tools (`kb_ingest_folder`, `kb_schedule_run`).

#### Scenario: Tool is registered and discoverable
- **WHEN** the MCP server starts and a client lists tools
- **THEN** `kb_deep_research` appears in the tool list with the
  `inputSchema` above, alongside the existing twelve tools

#### Scenario: Successful run returns answer + sources
- **WHEN** an operator calls `kb_deep_research(topic="vector DB
  benchmarks", max_results=5, ingest=false)` with a configured provider
- **THEN** the tool returns
  `{"ok": true, "run_id": <uuid>, "status": "success", "topic": ...,
   "provider": ..., "answer": <markdown>, "ingested_point_ids": [],
   "error": ""}`

#### Scenario: Disabled provider yields stable error, no LLM call
- **WHEN** `research.web_provider="disabled"` and a caller invokes
  `kb_deep_research(topic="quantum computing")`
- **THEN** the tool returns `{"ok": false, "error": "research_disabled"}`
  and does NOT invoke the LLM or any provider network call, and a
  `research_runs` row with status `disabled` is written

#### Scenario: Missing provider key yields stable error
- **WHEN** `research.web_provider="tavily"` and the Tavily key is unset
  (neither `research.tavily_api_key` nor `TAVILY_API_KEY`)
- **THEN** the tool returns
  `{"ok": false, "error": "provider_unconfigured"}` with HTTP 200
  (a JSON error, not a 500)

#### Scenario: Non-operator is refused
- **WHEN** a caller without the `trigger_run` capability invokes
  `kb_deep_research`
- **THEN** the tool returns
  `{"ok": false, "error": "permission_denied"}` and does NOT call
  `run_research`

#### Scenario: max_results is clamped
- **WHEN** `kb_deep_research(topic="...", max_results=999)` is invoked
- **THEN** the effective search is capped at 50 results and the run
  completes (the caller's value is not honored above the cap)

### Requirement: Web API `GET /api/research` lists recent runs

A `GET /api/research` route SHALL be added to
`digital_twins/web/app.py::_dispatch_rest` and SHALL call
`list_runs(db, status=<query.status>, limit=<query.limit>)`. The route
SHALL return the runs as a JSON array. Query parameters (all optional):

- `status` (string): filter to one of `success` | `failure` | `disabled`.
- `limit` (integer, default 50, max 200): number of rows to return.

Each run object SHALL carry at least `run_id`, `topic`, `provider`,
`status`, `created_at`, `finished_at`, `ingested_point_ids`, `answer`,
`error`. The route SHALL be available to any authenticated caller
(read-scope); it SHALL NOT be admin-gated.

#### Scenario: Default listing
- **WHEN** an authenticated user sends `GET /api/research`
- **THEN** the response is HTTP 200 with a JSON array of up to 50 run
  objects ordered by `created_at DESC`

#### Scenario: Filter by status
- **WHEN** an authenticated user sends `GET /api/research?status=failure`
- **THEN** the response is a JSON array containing only rows whose
  `status` is `"failure"`

#### Scenario: Limit honored
- **WHEN** an authenticated user sends `GET /api/research?limit=5`
- **THEN** the response array has at most 5 elements

### Requirement: Web API `POST /api/research` starts a run

A `POST /api/research` route SHALL be added to
`digital_twins/web/app.py::_dispatch_rest`. The JSON body SHALL accept:

- `topic` (string, **required**).
- `max_results` (integer, optional): clamped to `[1, 50]`.
- `ingest` (boolean, optional): default `false`.

The route SHALL call `run_research(cfg, db, topic, max_results, ingest)`
and SHALL return the resulting run dict wrapped in the standard envelope
`{"ok": bool, ...}`. The route SHALL be gated to the operator role
(i.e. a caller must have the `trigger_run` capability); a non-operator
SHALL receive HTTP 403 with `{"error": "permission_denied"}`. The route
SHALL treat provider-disabled and provider-unconfigured conditions as
HTTP 200 with `{"ok": false, "error": <code>}`, mirroring the MCP tool.

#### Scenario: Operator starts a run
- **WHEN** an operator sends `POST /api/research` with body
  `{"topic": "vector DB benchmarks", "max_results": 5, "ingest": false}`
  and a configured provider
- **THEN** the response is HTTP 200 with
  `{"ok": true, "run_id": <uuid>, "status": "success", "topic": ...,
   "provider": ..., "answer": <markdown>, "ingested_point_ids": [],
   "error": ""}`

#### Scenario: Non-operator is refused
- **WHEN** a caller without `trigger_run` sends `POST /api/research`
- **THEN** the response is HTTP 403 with
  `{"error": "permission_denied"}` and no run is started

#### Scenario: Missing topic is a bad request
- **WHEN** an operator sends `POST /api/research` with body `{}`
- **THEN** the response is HTTP 400 with
  `{"error": "topic required"}` and no run is started

#### Scenario: Disabled provider is a 200 error
- **WHEN** `research.web_provider="disabled"` and an operator sends
  `POST /api/research` with a valid body
- **THEN** the response is HTTP 200 with
  `{"ok": false, "error": "research_disabled"}`

#### Scenario: Provider not configured is a 200 error
- **WHEN** the selected provider has no API key configured and an
  operator sends `POST /api/research`
- **THEN** the response is HTTP 200 with
  `{"ok": false, "error": "provider_unconfigured"}`

### Requirement: Web UI exposes a Deep Research panel

The Web UI (static assets under `digital_twins/web/static/`) SHALL
provide a panel where an authenticated operator can:

1. Type a research topic.
2. Toggle "ingest sources into KB" (default off).
3. Trigger a run via `POST /api/research`.
4. See the returned answer rendered as markdown with the source list.
5. List prior runs via `GET /api/research`.

The panel SHALL be hidden for non-operator roles. The panel SHALL surface
the two 200-error conditions (`research_disabled`,
`provider_unconfigured`) as inline guidance (e.g. "Enable a provider in
config to use Deep Research") rather than as a hard error.

#### Scenario: Operator sees the panel
- **WHEN** an operator signs in to the Web UI
- **THEN** the Deep Research panel is visible

#### Scenario: Non-operator does not see the panel
- **WHEN** a non-operator signs in to the Web UI
- **THEN** the Deep Research panel is not rendered

#### Scenario: Trigger from the panel
- **WHEN** an operator types a topic and clicks Run
- **THEN** the UI calls `POST /api/research`, renders the returned
  `answer` as markdown, and lists the sources

#### Scenario: Disabled provider shows inline guidance
- **WHEN** the operator triggers a run while
  `research.web_provider="disabled"`
- **THEN** the UI displays an inline message explaining that Deep
  Research is disabled and how to enable it, without a browser error

## MODIFIED Requirements
(None — the core pipeline contract in `specs/deep-research/spec.md` is
unchanged; the surfaces compose it.)

## OUT OF SCOPE
- Scheduled research (P2 follow-up).
- Cross-tenant research (rides on 025/026 tenant boundaries).
- Streaming/SSE progress during a run (the run is synchronous in v1).
- Provider key management UI (keys stay in config/env).
