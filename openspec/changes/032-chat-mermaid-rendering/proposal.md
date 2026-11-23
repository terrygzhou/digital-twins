# Change: 032 — Chat Mermaid Rendering

## Why
The chat panel (feature 030) renders LLM answers as markdown, but
LLMs frequently emit Mermaid diagram blocks
(```mermaid\nflowchart TD ...\n```) as part of their responses.
Without a Mermaid renderer, those blocks appear as raw text — the
user sees the diagram's source code, not the diagram. 032 adds
client-side Mermaid rendering to the chat panel so
```` ```mermaid ```` blocks are rendered as SVG diagrams inline.

## What changes
1. **Client-side Mermaid renderer**:
   - Load the `mermaid` JS library (v10+) from a CDN in
     `web/static/index.html` (or bundle a local copy under
     `web/static/vendor/mermaid.min.js` to avoid an external
     dependency — decided by the implementer; the local copy is
     preferred per NFR-13 spirit: no external CDN in shipped code).
   - After each chat response is rendered, scan the markdown
     output for ` ```mermaid ` fenced code blocks, extract the
     diagram source, and call `mermaid.render()` to produce an
     `<svg>` element.
   - Replace the `<pre><code>` block with the rendered SVG.
   - If `mermaid.render()` fails (invalid diagram syntax), leave
     the raw text as-is and log a `console.warn`.
2. **No new server-side code** — the server already returns
   markdown in `answer`; the Mermaid block is part of that
   markdown. The rendering is purely client-side.
3. **No new MCP tool** — this is a web-UI-only change.

## Non-goals
- **No Mermaid editing** — the rendered SVG is static; the user
  cannot edit the diagram in-place.
- **No Mermaid export** (PNG/SVG download) — P2 follow-up.
- **No server-side Mermaid validation** — the server does not
  parse or validate Mermaid blocks; it passes them through as
  markdown.

## Capabilities
- **Added Capability**: `chat-mermaid-rendering` — client-side
  Mermaid diagram rendering in the chat panel.

## Impact
- Affected code: `web/static/index.html` (script tag + render
  function), `web/static/style.css` (diagram styling), optionally
  `web/static/vendor/mermaid.min.js` (local copy).
- Unaffected: server-side code, MCP tools, auth, ingest.
- Semver: **PATCH** (web-UI-only change; no API or data contract
  changes).
