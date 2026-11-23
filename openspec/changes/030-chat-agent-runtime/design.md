# Design — 030 Chat Agent Runtime

## Context
`kb_chat` (MCP) and `POST /api/kb/chat` (web) are both 501-surface
stubs from feature 007. Feature 028 provides the Deep Research
pipeline but has no conversational entry point. This design fills
the 501 with a real agent runtime and wires it to 028.

## Decision: stateless-per-call runtime with DB-backed history

### AgentRuntime (runtime.py)
```python
class AgentRuntime:
    def run(self, query: str, owner_tag: str,
            tenant_stores, cfg) -> AgentResponse:
        # 1. Load recent history (last N turns from chat_messages)
        # 2. Retrieve context (kb_search on query, scoped to owner)
        # 3. Decide: local answer vs research escalation
        # 4. Synthesize (LLM call with context + history)
        # 5. Persist the user message + assistant response
        # 6. Return AgentResponse(answer, sources, research_run_id?)
```

The runtime is **stateless per call** — it does not hold in-memory
conversation state. All history is read from / written to the
`chat_messages` table. This makes the runtime trivially
testable (inject a DB connection) and avoids cross-request state
leaks in the web server.

### Retrieval (retrieval.py)
Wraps `kb_search` (the existing Qdrant vector search, scoped to
`owner_tag`). Returns a list of `RetrievedHit(title, snippet,
source_ref, score)`. The `source_ref` is either:
- `"web:<url>"` — if the hit's payload has `source_kind="web"`
  (feature 028),
- `"fs:<source_name>/<document_key>"` — for fs-sourced hits,
- `"item:<item_id>"` — for other sources.

### Synthesis (synthesis.py)
Builds the LLM prompt:
```
System: You are a knowledge-base assistant. Answer the user's
question using ONLY the provided sources. Cite each factual
claim with [title](url). If the sources are insufficient to
answer, say so clearly and suggest the user run a Deep Research
query.

Context:
[source 1: title, snippet, source_ref]
[source 2: ...]
...

History (last N turns):
user: ...
assistant: ...
user: ...

Question: <query>
```
Calls `llm.endpoint` / `llm.model` (the existing config knobs).
Returns `(answer_text, sources_used)`.

### Research bridge (research_bridge.py)
```python
def maybe_research(cfg, query, owner_tag, tenant_stores,
                   local_hits: list[RetrievedHit])
                   -> tuple[str | None, str | None]:
    """Return (research_answer, research_run_id) or (None, None)."""
    if not cfg.agent.auto_research:
        return None, None
    max_score = max((h.score for h in local_hits), default=0.0)
    if max_score >= cfg.agent.research_threshold:
        return None, None
    # Invoke 028 pipeline
    result = research.pipeline.run_research(
        cfg, topic=query, owner_tag=owner_tag,
        tenant_stores=tenant_stores)
    return result.answer, result.run_id
```
The bridge is **additive-only** on 028 — it calls the public
`run_research` entry point and never modifies the 028 pipeline.

### History (history.py)
`chat_messages` table (SQLite migration):
```sql
CREATE TABLE IF NOT EXISTS chat_messages (
    message_id   TEXT PRIMARY KEY,   -- f"chat-{owner_tag}-{seq}"
    owner_tag    TEXT NOT NULL,
    role         TEXT NOT NULL,      -- "user" | "assistant"
    content      TEXT NOT NULL,
    sources_json TEXT,               -- JSON array of source refs
    created_at   TEXT NOT NULL
);
CREATE INDEX idx_chat_messages_owner
    ON chat_messages(owner_tag, created_at);
```
`history.load_recent(conn, owner_tag, n=5) -> list[dict]` reads
the last `n` messages ordered by `created_at ASC` (oldest first,
so the LLM prompt is in chronological order).
`history.append(conn, owner_tag, role, content, sources_json)`
inserts a new row with a monotonically-increasing `message_id`.

## Test matrix

| Scenario | Expected |
|---|---|
| `kb_chat(query="...", mode="auto")` with local hits scoring ≥ threshold | Returns answer grounded in local sources; no `research_run_id` |
| `kb_chat(query="...", mode="auto")` with all local hits below threshold + `auto_research=true` | Returns answer with `research_run_id` set; sources include web-sourced hits |
| `kb_chat(query="...", mode="local")` | Never invokes research; returns local-only answer (even if scores are low) |
| `kb_chat(query="...", mode="research")` | Always invokes research; returns research answer |
| `kb_chat(query="")` | Returns `bad_request` (query must be non-empty string) — same contract as the 501 stub |
| `llm.endpoint` unset | Returns `not_implemented` with remediation naming `llm.endpoint` / `llm.model` — same contract as the 501 stub |
| Second call in same owner_tag | History includes the first call's user + assistant messages |
| `agent.max_context_turns=0` | No history in the LLM prompt |

## Files touched (expected)
- `digital_twins/agent/__init__.py`, `runtime.py`, `retrieval.py`,
  `synthesis.py`, `research_bridge.py`, `history.py` (new package)
- `digital_twins/mcp/registry.py` — `kb_chat` inputSchema gains
  `mode` field
- `digital_twins/mcp/dispatch.py` — `_kb_chat_body` replaced (501
  stub → real handler)
- `digital_twins/web/app.py` — `_handle_chat` filled (501 → real
  response)
- `digital_twins/web/static/index.html` + `style.css` — chat panel
- `digital_twins/state/db.py` + `migrations.py` — `chat_messages`
  + migration
- `digital_twins/config/schema.py` + `knobs.py` — `agent.*` knobs
- `tests/unit/test_agent_runtime.py`,
  `tests/unit/test_agent_retrieval.py`,
  `tests/unit/test_agent_synthesis.py`,
  `tests/unit/test_agent_research_bridge.py`,
  `tests/unit/test_agent_history.py`,
  `tests/integration/test_kb_chat_e2e.py`

## Consistency Review
- **Qdrant**: Retrieval via `kb_search` uses the per‑tenant collection and respects the optional `owner_tag` filter, matching the design in feature 027.
- **Neo4j**: No direct writes; the runtime may invoke the research bridge (feature 028) which writes via the standard ingest pipeline, preserving the existing `SourceItem` shape.
- **Research Bridge**: Calls `run_research` which creates points in the tenant’s Qdrant collection and Neo4j rows, adhering to NFR‑14 deduplication.
