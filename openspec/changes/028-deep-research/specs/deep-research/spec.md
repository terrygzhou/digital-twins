## Purpose
Behavior contract for Deep Research: a topic-driven web-research run
that fetches results from a configured provider, ingests them through
the standard pipeline (so NFR-1/14 dedup applies), and returns an
LLM-synthesized, source-grounded answer.

## ADDED Requirements

### Requirement: A disabled provider yields a stable error, no LLM call
When `research.web_provider="disabled"`, invoking
`kb_deep_research` SHALL return
`{"ok": false, "error": "research_disabled"}` and SHALL NOT invoke
the LLM or any provider network call.

#### Scenario: Disabled provider returns stable error
- **WHEN** `research.web_provider="disabled"` and a caller invokes
  `kb_deep_research(topic="quantum computing")`
- **THEN** the tool returns `{"ok": false, "error": "research_disabled"}`
  and no `research_runs` row is created with status `done`

### Requirement: A research run ingests web results through the standard pipeline
When `auto_ingest=true` (default), each unique URL returned by the
provider SHALL be ingested via `run_pipeline` with
`source_name="web"` and a Qdrant payload tag
`source_kind="web"`, so NFR-14 dedup (content-hash → one point)
applies identically to any other source.

#### Scenario: Web results are searchable after ingest
- **WHEN** a research run ingests 3 unique pages and completes
- **THEN** `kb_search(query=<topic>)` returns hits whose payload
  carries `source_kind="web"` and whose `source` field is `"web"`

#### Scenario: Re-running the same topic produces no new points
- **WHEN** a second research run on the same topic fetches the same
  3 pages (identical content hashes)
- **THEN** 0 new Qdrant points are created (NFR-14), and the run's
  `ingested_point_ids` list is empty or refers to pre-existing IDs

### Requirement: Auto-ingest can be disabled
When `auto_ingest=false`, the research run SHALL fetch results and
synthesize an answer but SHALL NOT write any Qdrant points or Neo4j
rows.

#### Scenario: Auto-ingest off writes nothing
- **WHEN** `kb_deep_research(topic="...", auto_ingest=false)` completes
- **THEN** no new Qdrant points and no new Neo4j entity/REL rows
  exist for the fetched URLs, and the answer is still returned

### Requirement: The synthesized answer cites sources
The LLM synthesis step SHALL receive the top retrieved hits
(title + snippet + url) and SHALL cite each factual claim with its
source URL. The answer is stored on `research_runs.answer` and
returned to the caller.

#### Scenario: Answer contains citations
- **WHEN** a research run completes successfully
- **THEN** the returned `answer` field contains at least one
  markdown citation of the form `[title](url)` for each source
  used

### Requirement: Missing provider key yields a stable error
When the selected provider requires an API key and the env var named
by `research.api_key_env` is unset or empty, invoking
`kb_deep_research` SHALL return
`{"ok": false, "error": "provider_unconfigured"}`.

#### Scenario: Tavily key missing
- **WHEN** `research.web_provider="tavily"` and `TAVILY_API_KEY`
  is unset
- **THEN** the tool returns `{"ok": false, "error": "provider_unconfigured"}`
  with HTTP 200 (not a 500)

## MODIFIED Requirements
(None — the ingest pipeline contract is unchanged; Deep Research
*composes* it.)

## OUT OF SCOPE
- Page rendering / headless-browser scraping (plain HTTP fetch only).
- Scheduled research (P2 follow-up).
- Video/audio/image ingestion from the web (text pages only).
- Any new vector or graph store (rides on 025/026 tenant boundaries).
