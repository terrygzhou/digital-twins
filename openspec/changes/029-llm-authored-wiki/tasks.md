# Tasks — 029 LLM-Authored Persistent Wiki

## P1 — Vault + index (no LLM yet)

- [ ] **T001** — Unit test (RED): `wiki.vault.write_page(cfg, tenant_slug,
  slug, body, source_item_ids)` creates `<vault_root>/<tenant_slug>/<slug>.md`
  with correct frontmatter; a second write with identical body is a
  no-op (file mtime unchanged). Place in
  `tests/unit/test_wiki_vault.py`.
- [ ] **T002** — Unit test (RED): `wiki.index.upsert_page(conn, page_id,
  slug, title, body_hash, source_item_ids)` inserts or updates the
  `wiki_pages` row; `wiki.index.list_pages(conn)` returns all rows
  ordered by `updated_at DESC`.
- [ ] **T003** — Implement `digital_twins/wiki/vault.py` and
  `digital_twins/wiki/index.py`. GREEN on T001/T002.

## P1 — SQLite migration (wiki_pages)

- [ ] **T004** — Unit test (RED): `state.db.create_wiki_pages_table(conn)`
  creates the table with columns `(page_id TEXT PK, slug TEXT UNIQUE
  NOT NULL, title TEXT NOT NULL, body_hash TEXT NOT NULL,
  source_item_ids TEXT NOT NULL, created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL)`.
- [ ] **T005** — Implement `wiki_pages` table + `apply_v8` migration in
  `digital_twins/state/db.py` + `migrations.py` (user_version 7 → 8,
  additive-only). GREEN on T004.

## P1 — Config knobs

- [ ] **T006** — Unit test (RED): `config/schema.py` accepts
  `wiki.enabled`, `wiki.vault_root`, `wiki.max_pages_per_ingest`,
  `wiki.auto_wikilink`, `wiki.mirror_to_graph`. Defaults:
  `false`, `~/.digital-twins/wiki`, 3, `true`, `false`. Place in
  `tests/unit/test_knob_docs.py`.
- [ ] **T007** — Implement `wiki.*` knobs in
  `digital_twins/config/schema.py` + `knobs.py`. GREEN on T006.

## P1 — LLM authoring (two-step CoT)

- [ ] **T008** — Unit test (RED): `wiki.author.author_for_item(cfg, item,
  tenant_stores)` with a mocked LLM call returns a list of
  `WikiPageTouched(slug, title, body, source_item_ids, links[])`.
  The LLM is called exactly twice (extract + write). Place in
  `tests/unit/test_wiki_author.py`.
- [ ] **T009** — Unit test (RED): `author_for_item` with an existing
  page (same slug already in `wiki_pages`) calls the LLM in
  *merge* mode (prompt includes existing body) and produces an
  updated body.
- [ ] **T010** — Implement `digital_twins/wiki/author.py`:
  `author_for_item(cfg, item, tenant_stores) -> list[WikiPageTouched]`.
  GREEN on T008/T009.

## P1 — Ingest hook (additive-only)

- [ ] **T011** — Unit test (RED): `ingest/pipeline.py` with
  `wiki.enabled=true` calls `wiki.author.author_for_item` after the
  vector + graph ingest; with `wiki.enabled=false` it does **not**.
- [ ] **T012** — Unit test (RED): a wiki-authoring exception (LLM
  timeout) does **not** fail the ingest — the pipeline returns
  normally and logs the error.
- [ ] **T013** — Implement the wiki hook in
  `digital_twins/ingest/pipeline.py` (additive-only, NFR-15).
  GREEN on T011/T012.

## P1 — MCP tool `kb_wiki_page`

- [ ] **T014** — Unit test (RED): `registry.py` exposes
  `kb_wiki_page` with inputSchema
  `{action: "get"|"list"|"delete" (required), slug?: string}`.
- [ ] **T015** — Unit test (RED): `dispatch.py::_kb_wiki_page_body`
  with `action="list"` returns `{"ok": true, "pages": [...]}` from
  the `wiki_pages` table. With `action="get", slug="x"` it returns
  the page body from the vault filesystem.
- [ ] **T016** — Implement `kb_wiki_page` in
  `digital_twins/mcp/registry.py` + `dispatch.py`. GREEN on
  T014/T015.

## P1 — Graph bridge (optional)

- [ ] **T017** — Unit test (RED): `wiki.graph_bridge.mirror_links(
  pages, driver)` with `wiki.mirror_to_graph=true` MERGEs
  `(:WikiPage {slug})-[:WIKI_LINK]→(:WikiPage {slug})` edges into
  Neo4j.
- [ ] **T018** — Implement `digital_twins/wiki/graph_bridge.py`.
  GREEN on T017.

## P2 — Web endpoints

- [ ] **T019** — Unit test: `GET /api/v1/wiki` returns a list of
  pages from `wiki_pages` (user role).
- [ ] **T020** — Implement `GET /api/v1/wiki` in
  `digital_twins/web/server.py`.
- [ ] **T021** — Unit test: `GET /api/v1/wiki/<slug>` returns the
  page body as markdown.
- [ ] **T022** — Implement `GET /api/v1/wiki/<slug>` in
  `digital_twins/web/server.py`.
- [ ] **T023** — Unit test: `DELETE /api/v1/wiki/<slug>` removes the
  page from vault + `wiki_pages` (operator role required).
- [ ] **T024** — Implement `DELETE /api/v1/wiki/<slug>` in
  `digital_twins/web/server.py`.

## P2 — CLI `wiki rebuild`

- [ ] **T025** — Unit test: `digital-twins wiki rebuild` re-authors
  all pages from existing source items (idempotent; NFR-14).
- [ ] **T026** — Implement `wiki` subcommand in
  `digital_twins/cli.py`.

## Standing guards

- [ ] **T027** — `pytest tests/unit/test_wiki_author.py
  tests/unit/test_wiki_vault.py
  tests/integration/test_wiki_ingest_hook.py` all green.
- [ ] **T028** — `pytest tests/integration/test_portability.py
  tests/unit/test_knob_docs.py` green.
