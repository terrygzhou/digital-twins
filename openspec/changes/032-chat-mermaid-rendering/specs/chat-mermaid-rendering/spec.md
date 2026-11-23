## Purpose
Behavior contract for client-side Mermaid diagram rendering in
the chat panel: ` ```mermaid ` fenced code blocks in LLM
answers are rendered as inline SVG diagrams.

## ADDED Requirements

### Requirement: Mermaid blocks are rendered as SVG
When a chat response contains a ` ```mermaid ` fenced code
block, the chat panel SHALL render the block's content as an
SVG diagram (via the Mermaid.js library) instead of displaying
the raw source text.

#### Scenario: Valid diagram
- **WHEN** the chat response contains
  ` ```mermaid\nflowchart TD; A-->B;\n``` `
- **THEN** the DOM contains a `<div class="mermaid-diagram">`
  with an SVG child element, and the raw `<pre>` block is
  replaced

#### Scenario: Invalid diagram syntax
- **WHEN** the chat response contains a Mermaid block with
  syntax that Mermaid.js cannot parse
- **THEN** the raw text remains visible (the `<pre>` block is
  not replaced) and a `console.warn` is logged

### Requirement: No Mermaid blocks → no change
When a chat response contains no ` ```mermaid ` blocks, the
rendering behavior SHALL be identical to the pre-032 behavior
(no Mermaid.js code path is executed).

#### Scenario: Plain markdown answer
- **WHEN** the chat response contains only standard markdown
  (no Mermaid blocks)
- **THEN** the rendering is unchanged from 030

### Requirement: Graceful degradation
If `mermaid.min.js` fails to load (404, network error, or
parse error), the chat panel SHALL still render all other
content correctly. Mermaid blocks SHALL display as raw text
(fallback to the `<pre>` block).

#### Scenario: Library fails to load
- **WHEN** `web/static/vendor/mermaid.min.js` returns a 404
  or throws a parse error
- **THEN** Mermaid blocks display as raw text; the rest of the
  chat panel renders normally

### Requirement: Local library copy
The Mermaid.js library SHALL be bundled locally under
`web/static/vendor/mermaid.min.js`. The web UI SHALL NOT load
the library from an external CDN.

#### Scenario: No external dependency
- **WHEN** the web UI is loaded in a network-isolated
  environment
- **THEN** Mermaid rendering works (the library is served from
  the local `web/static/vendor/` path)

## MODIFIED Requirements
(None.)

## OUT OF SCOPE
- Mermaid diagram editing (static SVG only).
- PNG/SVG export of rendered diagrams (P2).
- Server-side Mermaid validation (the server passes Mermaid
  blocks through as markdown without parsing).
- Rendering Mermaid blocks in non-chat surfaces (MCP tool
  responses, wiki pages, etc. — P2).
