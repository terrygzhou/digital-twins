# Tasks — 028 Deep Research

> **As-of note (post-implementation).** The core pipeline, providers,
> state table, knobs, and docs shipped as a *practical* implementation
> that diverges from the design described in the T-series below
> (different function name `run_research` vs `run_research_pipeline`,
> different knob set — six shipped knobs vs the design's
> `max_queries`/`timeout_s`/`api_key_env`, table created via
> `digital_twins/research/state.py::create_research_runs_table` rather
> than an `apply_v7` in `state/db.py`, though `apply_v7` in
> `state/migrations.py` *does* exist and wires the table at
> `user_version=7`). Items already implemented are checked `[x]` with
> an "as-built" note; the gaps (MCP tool, Web endpoints, Web UI) are
> the new **S-series** tasks below.

## P1 — Provider layer

- [x] **T001** — Unit test (RED→GREEN): `get_provider(cfg)` returns the
  correct provider instance per `research.web_provider`. As-built in
  `tests/unit/test_research_providers.py` (green).
- [x] **T002** — Unit test (RED→GREEN): provider `.search()` returns
  `list[WebResult]`. As-built in
  `tests/unit/test_research_providers.py` (green).
- [x] **T003** — Implement `digital_twins/research/providers.py`.
  As-built: `WebResult`, `ResearchDisabledError`, `TavilyProvider`,
  `SerpApiProvider`, `SearxngProvider`, `DisabledProvider`,
  `get_provider(cfg)`. **Divergence:** `get_provider` still reads
  un-shipped knobs `research.api_key_env` / `research.timeout_s` —
  reconcile in **S0**.

## P1 — Research pipeline

- [x] **T004** — Unit test (RED→GREEN): pipeline orchestration. As-built
  in `tests/unit/test_research_pipeline.py` under the name
  `run_research(cfg, db, topic, max_results, ingest)` (not
  `run_research_pipeline`). Green.
- [x] **T005** — Unit test (RED→GREEN): `ingest=False` writes nothing.
  As-built in `tests/unit/test_research_pipeline.py` (green).
- [x] **T006** — Implement `digital_twins/research/pipeline.py`.
  As-built: `run_research` + `list_runs` + `_ingest_sources`. Green.

## P1 — State (SQLite)

- [x] **T007** — Unit test (RED→GREEN): `create_research_runs_table`
  creates the table with the expected columns. As-built in
  `digital_twins/research/state.py` (not `state/db.py`). Green.
- [x] **T008** — Implement `research_runs` table + `apply_v7` migration.
  As-built: table created idempotently by
  `research/state.py::create_research_runs_table`; `apply_v7` exists in
  `state/models.py` and is wired in `state/migrations.py`
  (`user_version` 6 → 7). Green.

## P1 — Config knobs

- [x] **T009** — Unit test (RED→GREEN): knob-doc mirror. As-built in
  `tests/unit/test_knob_docs.py` (extends the existing knob-doc test for
  the six shipped research knobs). Green.
- [x] **T010** — Implement `research.*` knobs in `knobs.py`. As-built:
  six knobs under `GROUP_RESEARCH` (`web_provider`, `tavily_api_key`,
  `serpapi_key`, `searxng_url`, `max_results`, `ingest`). Green.

## P1 — MCP tool `kb_deep_research` — **GAP**

- [ ] **T011** — Unit test (RED): `registry.py` exposes
  `kb_deep_research` with inputSchema
  `{topic: string (required), max_results?: integer,
   ingest?: boolean}`.
- [ ] **T012** — Unit test (RED): `dispatch.py::_kb_deep_research_body`
  calls `run_research` and returns
  `{"ok": true, "run_id": "...", "status": "success",
   "answer": "...", "ingested_point_ids": [...]}`.
- [ ] **T013** — Implement `kb_deep_research` in
  `digital_twins/mcp/registry.py` (via `_kb_deep_research_schema()`) +
  `dispatch.py` (role-gated to `trigger_run`). GREEN on T011/T012.

## P1 — Error paths

- [ ] **T014** — Unit test: `kb_deep_research` with
  `research.web_provider="disabled"` returns
  `{"ok": false, "error": "research_disabled"}`.
- [ ] **T015** — Unit test: provider key missing →
  `{"ok": false, "error": "provider_unconfigured"}`.

## P2 — Web endpoints (operator-gated) — **GAP**

- [ ] **T016** — Unit test: `GET /api/research` returns a list of
  `research_runs` rows (any authenticated caller).
- [ ] **T017** — Implement `GET /api/research` in
  `digital_twins/web/app.py::_dispatch_rest` (calls `list_runs`).
- [ ] **T018** — Unit test: `POST /api/research` with body
  `{topic, max_results?, ingest?}` starts a run and returns the run dict
  (operator role required; 403 `permission_denied` otherwise).
- [ ] **T019** — Implement `POST /api/research` in
  `digital_twins/web/app.py::_dispatch_rest` (calls `run_research`).

## P2 — Web UI — **GAP**

- [ ] **T020** — Add a Deep Research panel to the Web UI static assets:
  topic input, ingest toggle, Run button, markdown answer render, source
  list, prior-runs list. Hidden for non-operator roles. Surface the two
  200-error conditions as inline guidance.

## P2 — Scheduler preset (follow-up)

- [ ] **T021** — (P2, out of 028 scope) Add a `research` preset to
  `digital_twins/scheduler/presets.py` that wraps `kb_deep_research`
  with a configurable topic.

## S-series — Surface work (bridges the spec/design vs as-built gap)

These tasks are the *active* scope for closing the user-facing surface
gaps identified by the audit. They depend on S0 (knob reconciliation).

- [ ] **S0** — **Reconcile the provider-knob divergence.** Update
  `digital_twins/research/providers.py::get_provider` (and the provider
  classes) to honor the six shipped knobs (`tavily_api_key`,
  `serpapi_key`, `searxng_url`) instead of the un-shipped
  `api_key_env`/`timeout_s`. Map provider-selection to key resolution:
  `tavily` → `research.tavily_api_key` (fall back to
  `TAVILY_API_KEY` env); `serpapi` → `research.serpapi_key` (fall back
  to `SERPAPI_API_KEY` env); `searxng` → `research.searxng_url`. Add a
  unit test asserting each mapping. This must land before the MCP/Web
  surfaces ship, or the surfaces will honor knobs the provider layer
  ignores.
- [ ] **S1** — Implement the MCP tool `kb_deep_research` (T011–T013
  above) + error-path tests (T014/T015).
- [ ] **S2** — Implement `GET /api/research` (T016/T017) and
  `POST /api/research` (T018/T019) in `web/app.py`.
- [ ] **S3** — Implement the Web UI Deep Research panel (T020).
- [ ] **S4** — Integration test
  `tests/integration/test_deep_research_dedup.py`: run a research
  pipeline twice on the same topic and assert 0 new Qdrant points on the
  second run (NFR-14).
- [ ] **S5** — Add a `research.*` section to `config.example.yml`
  mirroring the six shipped knobs (currently missing from the example).
- [ ] **S6** — Update `docs/configuration.md` if S0 changes any knob
  semantics (the knob table itself already mirrors `knobs.py`).

## Standing guards

- [x] **T022** — Research-scope tests green:
  `pytest tests/unit/test_research_pipeline.py
   tests/unit/test_research_providers.py` → 54 passed (0.29s).
- [ ] **T023** — After S-series lands:
  `pytest tests/integration/test_portability.py
   tests/unit/test_knob_docs.py` green (no portability / knob-doc
  regression).
