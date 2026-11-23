# Change: 028 — Deep Research (web-search → synthesis → auto-ingest)

## Why
`digital-twins` has no way to pull *new* knowledge from the web. An
agent (or the scheduler) can only ingest content that already exists on
the host filesystem or arrives via mail/session. There is no
"research a topic and grow the KB" path — the single biggest strategic
gap vs. `llm_wiki`'s Deep Research. A KB that cannot grow itself from
the outside is a static archive.

## What changes
1. **New `digital_twins/research/` package**:
   - `providers.py` — pluggable web-search backends behind a common
     interface: `TavilyProvider`, `SerpApiProvider`, `SearxngProvider`
     (self-hosted, no API key), each `search(query) -> [WebResult]`.
     Selected by `research.web_provider` knob.
   - `pipeline.py` — orchestrates the research run:
     topic → LLM-optimized sub-queries → provider search → fetch +
     chunk → ingest via the existing `run_pipeline` (so NFR-1/14
     dedup is preserved) → LLM synthesis answer.
   - `state.py` — `research_runs` SQLite table (migration):
     `(run_id, topic, provider, status, created_at, finished_at,
      ingested_point_ids[], answer, error)`.
2. **New MCP tool `kb_deep_research`** (`registry.py` +
   `dispatch.py`): args `{topic: string, max_queries?: int,
   web_provider?: string, auto_ingest?: bool}` → returns the
   synthesized answer + the list of ingested source-item IDs.
3. **Auto-ingest**: when `auto_ingest: true` (default), fetched pages
   are ingested through the normal pipeline with `source_name="web"`
   and a `source_kind="web"` Qdrant payload tag, so they are
   searchable/retrievable like any other content and respect
   NFR-14 (same content = one point).
4. **Config knobs** (`config/schema.py`): `research.web_provider`
   (`tavily` | `serpapi` | `searxng` | `disabled`, default
   `disabled`), `research.max_queries` (default 3),
   `research.max_results` (default 5), `research.timeout_s`
   (default 30), `research.api_key_env` (which env var carries the
   provider key, e.g. `TAVILY_API_KEY`).
5. **Web surface** (P2): `GET /api/v1/research` (list runs) and
   `POST /api/v1/research` (start a run) — gated to operator role.

## Non-goals
- **No page-rendering / headless-browser scraping.** We fetch the
  provider's returned URLs via plain HTTP and text-extract; we do not
  execute JS. (Out of scope; a later change if needed.)
- **No video / audio / image ingestion from the web** — text pages
  only (reuses 017's text extraction).
- **No scheduled research** in this change — `kb_deep_research` is
  call-time (MCP/web). A scheduler preset wrapping it is a P2 follow-up.
- **No new vector or graph store** — ingested pages ride on the
  existing Qdrant + Neo4j stores (025/026 tenant boundaries apply).
- **No license/port concerns** — `llm_wiki`'s Deep Research is
  GPL-3.0; this is an *inspiration-level* design reference only
  (NFR-13 / constitution I). No code/prompts/fixtures ported.

## Capabilities
- **Added Capability**: `deep-research` — a research run fetches
  web results from a configured provider, ingests them through the
  standard pipeline, and returns an LLM-synthesized answer.

## Impact
- Affected code: new `digital_twins/research/`,
  `digital_twins/mcp/registry.py` + `dispatch.py` (one new tool),
  `digital_twins/state/db.py` + `migrations.py` (research_runs),
  `digital_twins/config/schema.py` + `knobs.py`, `digital_twins/web/`
  (P2 endpoints), tests.
- Unaffected: the ingest pipeline contract (we *call* it, don't
  change it), tenant isolation (025/026), auth tiers.
- Semver: **MINOR** (new MCP tool + new package; additive).

## Reconciliation note (post-implementation)

The as-built core shipped a *practical* variant of this proposal:
`run_research(cfg, db, topic, max_results=5, ingest=False)` (not
`run_research_pipeline`), six shipped knobs
(`web_provider`, `tavily_api_key`, `serpapi_key`, `searxng_url`,
`max_results`, `ingest`) rather than the design's `max_queries` /
`timeout_s` / `api_key_env`, and the `research_runs` table created via
`digital_twins/research/state.py::create_research_runs_table` (with
`apply_v7` in `state/models.py` wired through
`state/migrations.py`). The user-facing surfaces that did **not** ship
(MCP tool `kb_deep_research`, Web endpoints, Web UI) are now specified
in `specs/surfaces/spec.md`, which is authoritative on tool name,
`inputSchema`, endpoint paths (`/api/research` — **not**
`/api/v1/research`, per repo convention), response shapes, error codes,
and role gating. The endpoint path in item 5 above
(`/api/v1/research`) is superseded by `specs/surfaces/spec.md`
(`/api/research`). See `tasks.md` for the as-built check-off and the new
S-series surface tasks (S0 knob reconciliation precedes S1–S5).
