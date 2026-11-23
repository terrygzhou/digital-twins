# Design — 029 LLM-Authored Persistent Wiki

## Context
digital-twins already ingests content into Qdrant (vectors) + Neo4j
(entities/REL). The missing artifact is a *durable, human-readable,
interlinked* representation of that knowledge. The design goal:
after ingesting a source item, the KB can answer "what does my
knowledge base say about topic X?" in the form of a browsable
markdown page — not just a list of vector hits.

## Decision: two-step CoT + Obsidian-compatible vault

### Two-step CoT (author.py)
**Step 1 — Extract candidates.**
Given a newly-ingested source item (its text + the item's
source-item ID), the LLM is prompted to:
- list up to `wiki.max_pages_per_ingest` candidate wiki-page topics
  (each a short slug + one-line description),
- for each topic, list which *other* wiki pages (by slug) it relates
  to (these become `[[wikilink]]` targets).

**Step 2 — Write / update pages.**
For each candidate topic:
- if a page with that slug already exists in the vault, **merge**:
  the LLM is given the existing page body + the new source item's
  relevant excerpt and asked to produce an updated body that
  incorporates the new information (idempotent — same input → same
  output).
- if the page does not exist, **create** a new page with:
  - frontmatter: `title`, `slug`, `tags[]`, `source_item_ids[]`
  - body: the LLM's prose
  - `Sources:` block at the bottom: a list of
    `[item_id](source://<source_name>/<document_key>)` links.
- `[[wikilink]]` cross-references are inserted inline in the body.

### Vault layout (vault.py)
```
<wault_root>/<tenant_slug>/
  _index.md                 # auto-generated TOC
  <slug-1>.md
  <slug-2>.md
  ...
```
- Page file name = `<slug>.md`.
- `vault_root` resolves at runtime (NFR-13): the config layer
  expands `~` / `$HOME`; the shipped code never hard-codes a path.
- `vault.py::write_page(page_id, slug, body, source_item_ids)` is
  idempotent: it computes `sha256(body)` and skips the write if the
  existing file's body hash matches (NFR-1).

### Index table (index.py)
`wiki_pages` (SQLite, user_version 8 migration):
```sql
CREATE TABLE IF NOT EXISTS wiki_pages (
    page_id           TEXT PRIMARY KEY,   -- f"wiki-{slug}"
    slug              TEXT UNIQUE NOT NULL,
    title             TEXT NOT NULL,
    body_hash         TEXT NOT NULL,
    source_item_ids   TEXT NOT NULL,     -- JSON array
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);
```
This table is the source of truth for the web surface's page list —
the filesystem is the content source.

### Graph bridge (graph_bridge.py, optional)
When `wiki.mirror_to_graph=true`, each `[[wikilink]]` from page A to
page B is MERGEed into Neo4j as:
```
(:WikiPage {slug: A}) -[:WIKI_LINK {since: <ts>}]→ (:WikiPage {slug: B})
```
This lets the 021/031 graph-insights layer render wiki structure
alongside entity/REL structure without any extra data path.

### Ingest hook (pipeline.py, additive-only)
After the existing vector + graph ingest completes:
```python
if cfg.wiki.enabled and _is_wiki_elible(item, cfg):
    touched = wiki.author.author_for_item(cfg, item, tenant_stores)
    for page in touched:
        wiki.vault.write_page(...)
        wiki.index.upsert_page(...)
    if cfg.wiki.mirror_to_graph:
        wiki.graph_bridge.mirror_links(touched, driver)
```
The hook is wrapped in a `try/except` that logs and **never** fails
the ingest — a wiki-authoring error is non-fatal (the source item
is already ingested into vectors + graph).

## Test matrix

| Scenario | Expected |
|---|---|
| `wiki.enabled=false` (default) | No wiki pages created; ingest unchanged |
| First ingest with wiki enabled | 1–3 pages created; `_index.md` written; `wiki_pages` rows exist |
| Second ingest, same topic | Page body updated (merge); `updated_at` bumped; body_hash changed |
| Third ingest, identical content | 0 new pages; existing page body_hash unchanged (idempotent) |
| `wiki.mirror_to_graph=true` | Neo4j has `(:WikiPage)-[:WIKI_LINK]→(:WikiPage)` edges |
| `kb_wiki_page(action="list")` | Returns all pages from `wiki_pages` table |
| `kb_wiki_page(action="get", slug="x")` | Returns page body from filesystem |
| Wiki-authoring LLM error | Ingest succeeds; wiki pages NOT created; error logged (non-fatal) |

## Files touched (expected)
- `digital_twins/wiki/__init__.py`, `author.py`, `vault.py`,
  `index.py`, `graph_bridge.py` (new package)
- `digital_twins/ingest/pipeline.py` — additive hook (NFR-15)
- `digital_twins/mcp/registry.py` + `dispatch.py` — `kb_wiki_page`
- `digital_twins/state/db.py` + `migrations.py` — `wiki_pages`
  + `apply_v8`
- `digital_twins/config/schema.py` + `knobs.py` — `wiki.*` knobs
- `digital_twins/cli.py` — `wiki` subcommand (`rebuild`)
- `digital_twins/web/server.py` — `/api/v1/wiki` GET/DELETE
- `tests/unit/test_wiki_author.py`, `tests/unit/test_wiki_vault.py`,
  `tests/integration/test_wiki_ingest_hook.py`

## Consistency Review
- **Qdrant**: No changes; continues to ingest content as before, fully compatible.
- **Neo4j**: Adds `(:WikiPage)` nodes and `[:WIKI_LINK]` relationships. This extends the graph without affecting existing `SourceItem` nodes or queries, preserving compatibility.
