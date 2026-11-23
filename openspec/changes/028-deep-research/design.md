# Design — 028 Deep Research

## Context
digital-twins is a *deterministic ingest + retrieval* service. Its
ingest pipeline (`digital_twins/ingest/pipeline.py::run_pipeline`)
already:
- takes `IngestItem`s (source_key, document_key, text, timestamp,
  source_name, owner),
- chunks + embeds them into the tenant's Qdrant collection
  (025/026 `tenant_stores`),
- MERGEs entity/REL rows into the tenant's Neo4j DB,
- writes an audit row,
- guarantees NFR-14 (content-hash dedup → one point).

Deep Research *composes* that pipeline rather than replacing it: the
research pipeline's job is **(a)** turn a topic into web results,
**(b)** feed those results into `run_pipeline` as a `source_name="web"`
source, **(c)** synthesize an answer from the ingested + retrieved
content. We do **not** invent a new store or a new ingest path.

## Decision: provider abstraction + standard-pipeline ingest

### Provider interface
```python
# digital_twins/research/providers.py
class WebSearchProvider(Protocol):
    name: str
    def search(self, query: str, max_results: int) -> list[WebResult]:
        ...

@dataclass
class WebResult:
    title: str
    url: str
    snippet: str
```

- `TavilyProvider` — POST to `https://api.tavily.com/search`,
  key from env var named by `research.api_key_env`.
- `SerpApiProvider` — GET `https://serpapi.com/search.json`.
- `SearxngProvider` — GET `<base>/search?q=...&format=json` (self-hosted,
  no key; `research.searxng_base_url` knob).
- Factory `get_provider(cfg) -> WebSearchProvider` honors
  `research.web_provider`; returns `DisabledProvider` (raises a
  stable `research_disabled` error) when `disabled`.

### Research run shape
```
topic
  → LLM step 1: decompose into <= max_queries sub-queries
  → for each sub-query: provider.search() → WebResult list
  → dedup URLs (seen set)
  → for each unique URL: fetch body (HTTP, respect robots via
    provider's already-sanitized result list) → text-extract
  → wrap as IngestItem(source_key=f"web/{run_id}",
                       document_key=url, text=extracted,
                       source_name="web", owner=caller)
  → run_pipeline(...)            # NFR-14 dedup applies
  → kb_search(query=topic, ...)  # retrieve ingested + existing
  → LLM step 2: synthesize answer grounded in retrieved hits
       (each citation tagged with source url + item_id)
```

### Why `source_kind="web"` payload tag
Downstream retrieval (`kb_search`) already returns a `source` field
on each hit. Tagging web-sourced points with `source_kind="web"` lets
UI / agents distinguish "came from the web via deep research" from
"came from a local fs source" without any new index.

### Synthesis grounding
The answer LLM call receives the top `max_results` retrieved hits
(title + snippet + url) and is instructed to cite each claim with the
source URL. The result is stored on the `research_runs.answer` field
and also returned to the caller.

## Test matrix

| Scenario | Provider | Expected |
|---|---|---|
| Disabled | `disabled` | `kb_deep_research` returns `{"ok": false, "error": "research_disabled"}`; no LLM call |
| Tavily happy path | `tavily` (mocked HTTP) | sub-queries → results → ingest → answer; `research_runs` row `done`; ingested point_ids non-empty |
| Auto-ingest off | any | `auto_ingest: false` → answer returned, **no** new Qdrant points |
| Dedup on re-run | any | same topic re-run with same results → **0 new points** (NFR-14) |
| Provider key missing | `tavily` | stable `provider_unconfigured` error; no crash |
| Web content dedup | any | a page already ingested via `fs` is not re-pointed |

## Files touched (expected)
- `digital_twins/research/__init__.py`, `providers.py`,
  `pipeline.py`, `state.py` (new package)
- `digital_twins/mcp/registry.py` + `dispatch.py` — `kb_deep_research`
  tool (new)
- `digital_twins/state/db.py` + `migrations.py` — `research_runs`
  table + `apply_v7` migration (user_version 6 → 7, additive-only)
- `digital_twins/config/schema.py` + `knobs.py` — `research.*` knobs
- `digital_twins/web/server.py` (P2) — `/api/v1/research` GET/POST
- `tests/unit/test_research_pipeline.py`,
  `tests/unit/test_research_providers.py`,
  `tests/integration/test_deep_research_dedup.py`

## Consistency Review
- **Qdrant**: Ingests web results into the tenant's Qdrant collection (`kb-<slug>`) and tags points with `source_kind="web"`, matching the payload schema.
- **Neo4j**: Writes entity/REL rows via the existing ingest pipeline, preserving the `SourceItem` shape required by Neo4j queries.
- **Deduplication**: Respects NFR‑14; no duplicate points are created.
