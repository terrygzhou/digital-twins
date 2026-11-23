# Tasks — 032 Chat Mermaid Rendering

## P1 — Library bundling

- [ ] **T001** — Download `mermaid.min.js` (v10.x) into
  `web/static/vendor/mermaid.min.js`. Verify the file loads
  (checksum or manual check in browser).

## P1 — Render function

- [ ] **T002** — Unit test (manual / browser-based): after a chat
  response containing a valid Mermaid block is rendered, the DOM
  contains a `<div class="mermaid-diagram">` with an SVG child.
- [ ] **T003** — Unit test (manual / browser-based): after a chat
  response containing an invalid Mermaid block is rendered, the
  raw text remains visible.
- [ ] **T004** — Implement `renderMermaidBlocks(container)` in
  `web/static/index.html`. GREEN on T002/T003.

## P1 — Integration with chat panel

- [ ] **T005** — Call `renderMermaidBlocks(answerElement)` after
  each chat response is injected into the DOM (integrate with the
  030 chat handler).
- [ ] **T006** — Verify that ` ```mermaid ` fenced blocks in the
  markdown renderer output carry the `language-mermaid` class (or
  add a post-processing step if they do not).

## P2 — Styling

- [ ] **T007** — Add `.mermaid-diagram` CSS to
  `web/static/style.css` (max-width, centered, scrollable on
  small screens).

## Standing guards

- [ ] **T008** — `pytest tests/integration/test_portability.py`
  green (no new Python code; this feature is web-UI-only).
