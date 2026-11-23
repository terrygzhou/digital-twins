## Purpose
Behavior contract for the Chat Agent Runtime: a stateful
conversation loop (DB-backed history) that answers questions
grounded in the tenant's KB (vector + graph retrieval), with
optional escalation to Deep Research (028) when local retrieval
is insufficient.

## ADDED Requirements

### Requirement: `kb_chat` returns a grounded answer
When `llm.endpoint` and `llm.model` are configured, `kb_chat`
SHALL call the LLM with a context window built from retrieved
sources + recent conversation history, and return
`{"ok": true, "answer": "<text>", "sources": [{title, url,
score}, ...]}`. Every factual claim in the answer SHALL be
citable to a source in the `sources` array.

#### Scenario: Answer with citations
- **WHEN** `kb_chat(query="what is the deployment policy?")` is
  called and the KB contains a document about deployment policy
- **THEN** the response `answer` contains at least one
  `[title](url)` citation matching a source in `sources`

### Requirement: `mode` parameter controls retrieval strategy
The `mode` field in `kb_chat`'s inputSchema (enum: `"auto"`,
`"local"`, `"research"`) SHALL control whether the agent
escalates to Deep Research:
- `"auto"` (default): local retrieval first; escalate to research
  only if `agent.auto_research=true` AND the max local hit score
  is below `agent.research_threshold`.
- `"local"`: never invoke research; return a local-only answer
  even if scores are low.
- `"research"`: always invoke research; the answer is the
  research synthesis.

#### Scenario: mode="local" never researches
- **WHEN** `kb_chat(query="...", mode="local")` is called with
  all local hits scoring below the threshold
- **THEN** the response has no `research_run_id` field

#### Scenario: mode="research" always researches
- **WHEN** `kb_chat(query="...", mode="research")` is called
- **THEN** the response has a `research_run_id` field set to a
  valid `research_runs.run_id`

### Requirement: Conversation history is per-owner and bounded
The agent SHALL persist each user message and assistant response
to the `chat_messages` table, scoped to `owner_tag`. The LLM
prompt SHALL include at most `agent.max_context_turns` prior
turns (default 5).

#### Scenario: History is loaded
- **WHEN** `kb_chat` is called for the second time with the same
  `owner_tag`
- **THEN** the LLM prompt includes the first call's user message
  and assistant response

#### Scenario: History is bounded
- **WHEN** `agent.max_context_turns=2` and 5 prior turns exist
- **THEN** only the last 2 turns are included in the LLM prompt

### Requirement: Research escalation is additive-only
The research bridge SHALL call `research.pipeline.run_research`
(feature 028) as a black box. It SHALL NOT modify the 028
pipeline's internal state, configuration, or return contract.

#### Scenario: Research pipeline is called with correct args
- **WHEN** the agent escalates to research
- **THEN** `run_research` is called with `topic=query` and
  `owner_tag=<caller's owner_tag>`

### Requirement: 501 contract is removed
The `kb_chat` 501-surface stub (feature 007) SHALL be replaced.
When `llm.endpoint` / `llm.model` are configured, `kb_chat` SHALL
return a 200-equivalent JSON response (MCP: `{"ok": true, ...}`;
web: HTTP 200). When `llm.endpoint` / `llm.model` are **not**
configured, `kb_chat` SHALL return the same `not_implemented`
error with the same remediation text as the 501 stub (this case
is unchanged).

#### Scenario: LLM configured → real answer
- **WHEN** `llm.endpoint` and `llm.model` are set and
  `kb_chat(query="...")` is called
- **THEN** the response is `{"ok": true, "answer": "...",
  "sources": [...]}` — NOT a 501

#### Scenario: LLM not configured → not_implemented
- **WHEN** `llm.endpoint` is unset and `kb_chat(query="...")` is
  called
- **THEN** the response is `{"ok": false, "error": {"code":
  "not_implemented", "remediation": "set llm.endpoint /
  llm.model to enable chat..."}}` — same contract as the 501 stub

## MODIFIED Requirements
(None — the agent composes existing capabilities; it does not
modify their contracts.)

## OUT OF SCOPE
- Streaming / SSE response (single JSON payload only).
- Multi-model routing.
- LLM function-calling / tool-use protocol.
- Persistent session / thread ID (history is per-owner_tag).
- Per-user wiki visibility (029's scope).
