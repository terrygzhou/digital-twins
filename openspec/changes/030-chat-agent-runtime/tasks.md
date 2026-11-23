# Tasks — 030 Chat Agent Runtime

## P1 — Agent package core

- [ ] **T001** — Unit test (RED): `agent.runtime.AgentRuntime.run(query,
  owner_tag, tenant_stores, cfg)` with mocked retrieval + synthesis
  returns an `AgentResponse` with `answer` and `sources`. Place in
  `tests/unit/test_agent_runtime.py`.
- [ ] **T002** — Unit test (RED): `agent.retrieval.retrieve(query,
  owner_tag, tenant_stores, cfg)` returns a list of `RetrievedHit`
  objects sorted by score descending; respects
  `agent.max_sources`. Place in
  `tests/unit/test_agent_retrieval.py`.
- [ ] **T003** — Unit test (RED): `agent.synthesis.synthesize(query,
  hits, history, cfg)` with a mocked LLM call returns
  `(answer_text, sources_used)`; the LLM prompt includes all hits
  and the last N history turns. Place in
  `tests/unit/test_agent_synthesis.py`.
- [ ] **T004** — Implement `digital_twins/agent/__init__.py`,
  `runtime.py`, `retrieval.py`, `synthesis.py`. GREEN on
  T001–T003.

## P1 — Research bridge

- [ ] **T005** — Unit test (RED): `agent.research_bridge.maybe_research(
  cfg, query, owner_tag, tenant_stores, local_hits)` returns
  `(None, None)` when `agent.auto_research=false`. Place in
  `tests/unit/test_agent_research_bridge.py`.
- [ ] **T006** — Unit test (RED): `maybe_research` returns
  `(None, None)` when `max_score >= agent.research_threshold`.
- [ ] **T007** — Unit test (RED): `maybe_research` calls
  `research.pipeline.run_research` when `auto_research=true` and
  `max_score < threshold`; returns `(answer, run_id)`.
- [ ] **T008** — Implement `digital_twins/agent/research_bridge.py`.
  GREEN on T005–T007.

## P1 — Conversation history (SQLite)

- [ ] **T009** — Unit test (RED): `agent.history.append(conn,
  owner_tag, role, content, sources_json)` inserts a row;
  `agent.history.load_recent(conn, owner_tag, n=5)` returns the
  last `n` messages in chronological order. Place in
  `tests/unit/test_agent_history.py`.
- [ ] **T010** — Unit test (RED): `state.db.create_chat_messages_table(
  conn)` creates the table with columns
  `(message_id TEXT PK, owner_tag TEXT NOT NULL, role TEXT NOT
  NULL, content TEXT NOT NULL, sources_json TEXT, created_at TEXT
  NOT NULL)` + index on `(owner_tag, created_at)`.
- [ ] **T011** — Implement `agent.history.py` + `chat_messages`
  table + migration in `state/db.py` + `migrations.py`. GREEN on
  T009/T010.

## P1 — Config knobs

- [ ] **T012** — Unit test (RED): `config/schema.py` accepts
  `agent.max_context_turns` (default 5),
  `agent.research_threshold` (default 0.3),
  `agent.auto_research` (default false), `agent.max_sources`
  (default 5). Place in `tests/unit/test_knob_docs.py`.
- [ ] **T013** — Implement `agent.*` knobs in
  `digital_twins/config/schema.py` + `knobs.py`. GREEN on T012.

## P1 — MCP tool `kb_chat` filled

- [ ] **T014** — Unit test (RED): `registry.py` `kb_chat`
  inputSchema includes optional `mode` field (enum: "auto",
  "local", "research").
- [ ] **T015** — Unit test (RED): `dispatch.py::_kb_chat_body`
  with `mode="local"` calls `AgentRuntime.run` with
  `mode="local"`; returns `{"ok": true, "answer": "...",
  "sources": [...]}`.
- [ ] **T016** — Unit test (RED): `_kb_chat_body` with
  `mode="research"` returns a response with `research_run_id`
  set (mocked research pipeline).
- [ ] **T017** — Unit test (RED): `_kb_chat_body` with empty query
  returns `bad_request` (same contract as the 501 stub).
- [ ] **T018** — Implement `kb_chat` in
  `digital_twins/mcp/registry.py` + `dispatch.py` (replace the
  501 stub). GREEN on T014–T017.

## P1 — Web surface filled

- [ ] **T019** — Unit test: `POST /api/kb/chat` with a valid query
  returns `200 {"answer": "...", "sources": [...]}` (not 501).
- [ ] **T020** — Implement the real `_handle_chat` in
  `digital_twins/web/app.py`. GREEN on T019.
- [ ] **T021** — Update `web/static/index.html` + `style.css` to
  render the chat panel (markdown answer + source-citation list).

## P2 — Integration test

- [ ] **T022** — Integration test: `tests/integration/test_kb_chat_e2e.py`
    — full path: ingest a document → `kb_chat(query=...)` →
    answer contains a citation to the ingested document.

## Standing guards

- [ ] **T023** — `pytest tests/unit/test_agent_runtime.py
  tests/unit/test_agent_retrieval.py
  tests/unit/test_agent_synthesis.py
  tests/unit/test_agent_research_bridge.py
  tests/unit/test_agent_history.py` all green.
- [ ] **T024** — `pytest tests/integration/test_portability.py
  tests/unit/test_knob_docs.py` green.
