## Purpose
Behavior contract for the LLM-Authored Persistent Wiki: ingesting a
source item optionally produces (or updates) a set of interlinked
markdown pages in a per-tenant vault, with source-item
traceability in each page's `Sources:` block. The wiki is
Obsidian-compatible (plain markdown + `[[wikilink]]`) but is not an
Obsidian integration.

## ADDED Requirements

### Requirement: Wiki authoring is opt-in and non-fatal
When `wiki.enabled=false` (default), the ingest pipeline SHALL NOT
invoke any wiki-authoring LLM call. When `wiki.enabled=true`, a
wiki-authoring failure (LLM timeout, provider error) SHALL NOT fail
the ingest — the source item is still ingested into vectors and
graph; the wiki pages are simply not created and the error is
logged.

#### Scenario: Wiki disabled (default)
- **WHEN** a source item is ingested with `wiki.enabled=false`
- **THEN** no `wiki_pages` row is created, no `.md` file is written,
  and the ingest succeeds normally

#### Scenario: Wiki authoring LLM timeout is non-fatal
- **WHEN** a source item is ingested with `wiki.enabled=true` and
  the authoring LLM call times out
- **THEN** the ingest returns success (vectors + graph updated),
  no wiki pages are created, and a warning is logged

### Requirement: Page content is idempotent per source item
When the same source item (same content hash) is ingested a second
time with `wiki.enabled=true`, the wiki authoring step SHALL produce
the same page bodies (same `body_hash`) and SHALL NOT rewrite
existing `.md` files whose body is unchanged.

#### Scenario: Re-ingest same content produces no new pages
- **WHEN** a source item with content-hash H is ingested twice with
  `wiki.enabled=true`
- **THEN** after the second ingest, the `wiki_pages` rows for that
  item have the same `body_hash` as after the first ingest, and the
  `.md` files on disk are unchanged (mtime not bumped)

### Requirement: Each page carries a Sources block
Every wiki page created by the authoring step SHALL include a
`Sources:` block at the bottom listing the source-item IDs that
contributed to the page, in the form
`[item_id](source://<source_name>/<document_key>)`.

#### Scenario: Page has Sources block
- **WHEN** a wiki page is created from source item `item-abc123`
  (source_name=`fs`, document_key=`notes/idea.md`)
- **THEN** the page body ends with a `Sources:` section containing
  `[item-abc123](source://fs/notes/idea.md)`

### Requirement: `[[wikilink]]` cross-references are valid
When `wiki.auto_wikilink=true` (default), the LLM authoring step
SHALL insert `[[wikilink]]` references only to slugs that either
already exist in the `wiki_pages` table or are being created in the
same authoring run. A link to a non-existent slug that is not being
created is a validation error and SHALL be stripped from the page
body before write.

#### Scenario: Link to existing page is preserved
- **WHEN** page `A.md` contains `[[B]]` and `B.md` already exists
- **THEN** the link is preserved in the written file

#### Scenario: Link to non-existent page is stripped
- **WHEN** page `A.md` contains `[[C]]` and `C.md` does not exist
  and is not being created in this run
- **THEN** `[[C]]` is replaced with plain text `C` before the file
  is written

### Requirement: `kb_wiki_page` returns page content or list
The MCP tool `kb_wiki_page` SHALL support three actions:
- `action="list"` → returns all pages from `wiki_pages`
  (id, slug, title, updated_at).
- `action="get", slug=<slug>` → returns the page body (markdown)
  from the vault filesystem.
- `action="delete", slug=<slug>` → removes the page from the vault
  and `wiki_pages` (operator role required).

#### Scenario: List pages
- **WHEN** `kb_wiki_page(action="list")` is called and 3 pages exist
- **THEN** the response is `{"ok": true, "pages": [{page_id, slug, title, updated_at}, ...]}`

#### Scenario: Get page by slug
- **WHEN** `kb_wiki_page(action="get", slug="quantum-computing")` is
  called and the page exists
- **THEN** the response is `{"ok": true, "body": "<markdown>"}`

#### Scenario: Get non-existent page
- **WHEN** `kb_wiki_page(action="get", slug="does-not-exist")` is
  called
- **THEN** the response is `{"ok": false, "error": "page_not_found"}`

### Requirement: Graph bridge mirrors wikilinks as WIKI_LINK edges
When `wiki.mirror_to_graph=true`, each `[[wikilink]]` from page A to
page B SHALL be MERGEed into Neo4j as
`(:WikiPage {slug: A}) -[:WIKI_LINK {since: <iso8601>}]→
(:WikiPage {slug: B})`. The MERGE is idempotent (NFR-1): re-running
does not create duplicate edges.

#### Scenario: Mirror is idempotent
- **WHEN** page A links to B and `mirror_to_graph=true` is applied
  twice
- **THEN** exactly one `WIKI_LINK` edge from A to B exists in Neo4j

## MODIFIED Requirements
(None — the ingest pipeline contract is unchanged; the wiki hook is
additive-only, NFR-15.)

## OUT OF SCOPE
- Obsidian app integration / plugin / sync protocol.
- Real-time wiki updates via websocket (UI reads on request).
- Multi-tenant per-user wiki visibility (vault is per-tenant only).
- Wiki versioning / undo / history.
- Any GPL-3.0 port from `llm_wiki` (inspiration-level reference only).
