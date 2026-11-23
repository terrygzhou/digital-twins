# Design — 032 Chat Mermaid Rendering

## Context
Feature 030 renders chat answers as markdown. LLMs frequently
emit Mermaid diagram blocks (```` ```mermaid ````) as part of
their responses. Without a renderer, those blocks appear as raw
text. 032 adds client-side rendering.

## Decision: local Mermaid.js bundle, render-after-inject

### Library bundling
- Download `mermaid.min.js` (v10.x, ~1.2 MB minified) into
  `web/static/vendor/mermaid.min.js`.
- Add `<script src="/static/vendor/mermaid.min.js">` to
  `web/static/index.html`.
- No CDN dependency (NFR-13 spirit: no external network calls
  from the web UI).

### Render function (vanilla JS, in `index.html`)
```javascript
function renderMermaidBlocks(container) {
  const blocks = container.querySelectorAll(
    'pre code.language-mermaid, pre.mermaid'
  );
  blocks.forEach((block, i) => {
    const source = block.textContent;
    const id = `mermaid-${Date.now()}-${i}`;
    mermaid.render(id, source)
      .then(({svg}) => {
        const wrapper = document.createElement('div');
        wrapper.className = 'mermaid-diagram';
        wrapper.innerHTML = svg;
        block.closest('pre').replaceWith(wrapper);
      })
      .catch((err) => {
        console.warn('Mermaid render failed:', err.message);
        // Leave the raw text as-is.
      });
  });
}
```

Call `renderMermaidBlocks(answerElement)` after each chat
response is injected into the DOM.

### Markdown parser interaction
The existing markdown renderer (whatever 030 ships) must emit
`<pre><code class="language-mermaid">...</code></pre>` for
` ```mermaid ` fenced blocks. If the current renderer does not
add a `language-mermaid` class, 032 adds a post-processing step
that detects ` ```mermaid ` blocks in the raw markdown before
passing it to the renderer.

## Non-goals
- No Mermaid editing (static SVG only).
- No PNG/SVG export (P2).
- No server-side Mermaid validation.

## Test matrix

| Scenario | Expected |
|---|---|
| Chat answer contains a valid Mermaid block | The block is rendered as an SVG element |
| Chat answer contains an invalid Mermaid block | The raw text remains visible; `console.warn` is logged |
| Chat answer contains no Mermaid blocks | No change in rendering behavior |
| `mermaid.min.js` fails to load | The raw text remains visible (graceful degradation) |

## Files touched (expected)
- `web/static/index.html` — script tag + render function
- `web/static/style.css` — `.mermaid-diagram` styling
- `web/static/vendor/mermaid.min.js` — local library copy

## Consistency Review
- **Qdrant**: No direct interaction; this feature only adds client‑side Mermaid rendering, leaving the Qdrant design untouched.
- **Neo4j**: No changes to the graph schema or queries; compatibility is maintained.
- **Overall**: The feature is UI‑only and therefore fully consistent with the existing Qdrant and Neo4j specifications.
