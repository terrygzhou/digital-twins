# Change: 029 — LLM-Authored Persistent Wiki (interlinked markdown pages)

## Why
`digital-twins` today stores knowledge as **vectors + graph
nodes/edges** — it answers "what is in my KB?" but it does not
*write* a durable, human-readable artifact. `llm_wiki`'s signature
capability is an LLM-authored, Obsidian-compatible wiki: a
self-maintaining set of interlinked markdown pages that grow as new
content is ingested. That is the single biggest *strategic* gap —
a KB that can *narrate itself*.

## What changes
1. **New `digital_twins/wiki/` package**:
   - `author.py` — the wiki-authoring LLM step. Two-step CoT:
     *Step 1* (extract): from a newly-ingested source item, extract
     candidate wiki-page topics + the relationships between them.
     *Step 2* (write): draft / update markdown pages, inserting
     `[[wikilink]]` cross-references and a `Sources:` block that
     cites the originating source-item IDs.
   - `vault.py` — manages the on-disk wiki vault:
     `wiki_root/<slug>/...` layout, one `.md` file per page,
     frontmatter `(title, slug, tags[], source_item_ids[])`,
     idempotent page-write (content-hash of page body → skip if
     unchanged).
   - `index.py` — maintains `wiki_pages` SQLite table (migration):
     `(page_id, slug, title, body_hash, source_item_ids[],
      created_at, updated_at)` so the web surface can list/search
     pages without scanning the filesystem.
   - `graph_bridge.py` — (optional) mirrors `[[wikilink]]` edges
     into Neo4j as `:WIKI_LINK` relationships between
     `:WikiPage` nodes, so the knowledge graph (021/031) can render
     wiki structure alongside entity/REL structure.
2. **Two-step CoT ingest hook** in `digital_twins/ingest/pipeline.py`:
   after the normal vector+graph ingest, if
   `wiki.enabled=true` and the source item is eligible
   (`source_kind != "web"` or explicitly opted-in), call
   `wiki.author.author_for_item(cfg, item)` which returns the
   pages touched. The hook is **additive-only** (NFR-15): it never
   modifies the existing ingest contract.
3. **Config knobs** (`config/schema.py`): `wiki.enabled`
   (default `false`), `wiki.vault_root` (default
   `~/.digital-twins/wiki` — host path is **resolved** at runtime
   per NFR-13, not hard-coded), `wiki.max_pages_per_ingest`
   (default 3), `wiki.auto_wikilink` (default `true`),
   `wiki.mirror_to_graph` (default `false`).
4. **MCP tool `kb_wiki_page`** (`registry.py` + `dispatch.py`):
   args `{action: "get"|"list"|"delete", slug?: string}` →
   returns page content / page list / deletion receipt. Gated to
   `user`+ role.
5. **Web surface**: `GET /api/v1/wiki` (list pages),
   `GET /api/v1/wiki/<slug>` (render page as markdown),
   `DELETE /api/v1/wiki/<slug>` (operator role). The web UI adds a
   "Wiki" tab showing the interlinked page graph (reuses 031's
   visualization layer).
6. **`digital-twins wiki rebuild`** CLI subcommand: re-author the
   wiki from existing source items (idempotent; NFR-14).

## Non-goals
- **No Obsidian app integration** — the vault is Obsidian-*compatible*
  (plain markdown + `[[wikilink]]`) but we do not ship an Obsidian
  plugin or sync protocol.
- **No real-time wiki updates while the UI is open** — the UI reads
  from the `wiki_pages` table + filesystem on request; no websocket
  push in this change.
- **No multi-tenant wiki isolation beyond the tenant vault dir** —
  the vault is per-tenant (`wiki_root/<slug>/`); there is no
  per-user wiki visibility inside a tenant.
- **No wiki versioning / undo** — page overwrites are in-place;
  `wiki rebuild` is the recovery path.
- **No GPL port** — `llm_wiki`'s wiki engine is GPL-3.0; this is an
  *inspiration-level* design reference only (constitution I).

## Capabilities
- **Added Capability**: `llm-authored-wiki` — ingesting a source item
  optionally produces (or updates) a set of interlinked markdown
  pages in a per-tenant vault, with source-item traceability in each
  page's `Sources:` block.

## Impact
- Affected code: new `digital_twins/wiki/`,
  `digital_twins/ingest/pipeline.py` (additive hook),
  `digital_twins/mcp/registry.py` + `dispatch.py` (one new tool),
  `digital_twins/state/db.py` + `migrations.py` (wiki_pages,
  user_version 7 → 8), `digital_twins/config/schema.py` + `knobs.py`,
  `digital_twins/cli.py` (wiki subcommand), `digital_twins/web/`
  (wiki endpoints), tests.
- Unaffected: the core ingest contract (we hook *after* it),
  tenant isolation (025/026), auth tiers.
- Semver: **MINOR** (new package + new MCP tool; additive).
