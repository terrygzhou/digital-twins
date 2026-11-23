# Change: 030 — Chat Agent Runtime (source-item chat + deep research)

## Why
`kb_chat` today is a **501-surface stub** (feature 007): it validates
the query, reads `llm.endpoint` / `llm.model`, and returns
`{"ok": false, "error": {"code": "not_implemented", ...}}` in **both**
branches. The web surface (`POST /api/kb/chat`) ships the same 501.
Nothing in `digital-twins` can actually *answer* a user question.
Feature 028 provides the Deep Research pipeline (web fetch → ingest →
retrieve → synthesize), but it has no conversational entry point.
030 wires the two together: a stateful agent runtime that (a) answers
questions grounded in the tenant's KB, and (b) escalates to Deep
Research when local retrieval is insufficient — with a stable,
streamed response contract that both the MCP tool and the web UI
can consume.

## What changes
1. **New `digital_twins/agent/` package**:
   - `runtime.py` — `AgentRuntime`: owns the conversation state
     (recent `n` turns, retrieved context, tool-call history) and
     exposes a single entry point:
     `run(query, owner_tag, tenant_stores, cfg) -> AgentResponse`.
   - `retrieval.py` — wraps `kb_search` (Qdrant vector + optional
     Neo4j graph-augmented) to produce a ranked context list
     `(title, snippet, url/source_ref, score)` for the LLM prompt.
   - `synthesis.py` — the LLM synthesis step: builds the system
     prompt ("You are a knowledge-base assistant. Ground every
     claim in the provided sources. Cite sources as
     `[title](url)`. If the sources are insufficient, say so and
     suggest a Deep Research run."), calls the LLM, and returns
     the synthesized text + the source list it used.
   - `research_bridge.py` — when local retrieval scores are below
     a threshold (`agent.research_threshold`, default 0.3) **and**
     `agent.auto_research=true`, the runtime invokes
     `research.pipeline.run_research(cfg, topic, tenant_stores)`
     (feature 028) and merges the research answer into the final
     response. The bridge is additive: it never modifies the
     028 pipeline contract.
   - `history.py` — per-`owner_tag` conversation history stored in
     the `chat_messages` SQLite table (migration, user_version
     8 → 9 or 9 → 10 depending on what 029 lands first).
2. **MCP tool `kb_chat` filled** (`registry.py` + `dispatch.py`):
   the 501-surface stub is **replaced** with a real handler that
   calls `AgentRuntime.run(...)`. The tool's inputSchema gains an
   optional `mode` field: `"auto"` (default; local → research
   escalation), `"local"` (local retrieval only), `"research"`
   (force Deep Research). The response shape becomes:
   ```json
   {
     "ok": true,
     "answer": "...",
     "sources": [{"title": "...", "url": "...", "score": 0.87}],
     "research_run_id": "run-abc123"   // present only if research was invoked
   }
   ```
   The 501 contract is **removed** (semver BREAKING for the stub,
   but the stub was explicitly a "surface only" placeholder — the
   remediation text says "follow-up slice fills generation", and
   this is that slice).
3. **Web surface filled** (`web/app.py::_handle_chat`):
   `POST /api/kb/chat` now returns a real JSON answer (same shape
   as the MCP tool) instead of the 501. The web UI (single-page,
   `web/static/index.html`) gains a chat panel that renders
   markdown answers + a source-citation list.
4. **Config knobs** (`config/schema.py`):
   - `agent.max_context_turns` (default 5) — how many prior turns
     to include in the LLM prompt.
   - `agent.research_threshold` (default 0.3) — min retrieval score
     below which Deep Research is considered.
   - `agent.auto_research` (default `false`) — whether the runtime
     may escalate to research without an explicit `mode="research"`.
   - `agent.max_sources` (default 5) — max sources in the context
     window.
5. **SQLite migration** — `chat_messages` table:
   `(message_id TEXT PK, owner_tag TEXT, role TEXT, content TEXT,
    sources_json TEXT, created_at TEXT)`.

## Non-goals
- **No streaming / SSE** in this change — the response is a single
  JSON payload. Streaming is a P2 follow-up (the web UI can poll
  `research_runs.status` for long-running research runs).
- **No multi-model routing** — one `llm.endpoint` / `llm.model`
  config; the runtime does not pick between models.
- **No tool-calling / function-calling protocol** — the agent
  "calls" tools (research, search) via internal Python calls, not
  via the LLM's `tool_use` API. This keeps the LLM prompt simple
  and avoids version-coupling to a specific provider's
  function-calling schema.
- **No persistent session / thread ID** — conversation history is
  per-`owner_tag`, not per-session. A "reset" is achieved by
  deleting the owner's `chat_messages` rows.
- **No per-user wiki visibility** (029's scope) — the agent
  retrieves from vectors + graph only.

## Capabilities
- **Added Capability**: `chat-agent-runtime` — a stateful
  conversation loop that answers questions grounded in the tenant
  KB, with optional escalation to Deep Research (028) when local
  retrieval is insufficient.
- **Modified Capability**: `kb_chat` MCP tool — the 501 surface
  is replaced with a real generation path. The tool's inputSchema
  gains `mode`; the response shape changes (additive fields, no
  removal of `ok` / `answer`).

## Impact
- Affected code: new `digital_twins/agent/`,
  `digital_twins/mcp/registry.py` + `dispatch.py` (kb_chat body
  replaced), `digital_twins/web/app.py` (chat handler filled),
  `digital_twins/web/static/index.html` + `style.css` (chat panel),
  `digital_twins/state/db.py` + `migrations.py` (chat_messages,
  user_version bump), `digital_twins/config/schema.py` + `knobs.py`,
  tests.
- Unaffected: 028 Deep Research pipeline (composed, not modified),
  025/026 tenant isolation, auth tiers, ingest pipeline.
- Semver: **MINOR** (new package + filled tool; the 501 stub is a
  documented surface, not a stable contract).
