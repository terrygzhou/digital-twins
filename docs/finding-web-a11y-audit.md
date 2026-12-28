# Accessibility audit — digital-twins web UI

**Date:** 2026-11-24
**Scope:** `digital_twins/web/static/index.html` (1,175 lines) + `digital_twins/web/static/style.css` (458 lines) — the single-page KB UI served by `digital-twins web`.
**Method:** Manual/static audit against the HTML, CSS, and embedded JS. No automated a11y tool was available in the audit environment (`squirrel` CLI not installed); findings below are from a line-by-line read of the markup, the stylesheet, and the generated-DOM code paths (services / channels / dashboard panels, probe wiring, credential inputs).

Spec cross-checked: `specs/011-config-credentials/plan.md` (lines 282–283, 418, 453 — credential inputs must carry an `aria-label`).

**Result:** No blocking (WCAG AA hard-fail) issues. All text colour contrast passes AA. Eleven findings: 2 moderate, 6 minor, 3 informational.

---

## What's good

- **All 13 error slots are `role="alert"`** (`index.html` lines 31, 33, 48, 60, 65, 70, 75, 91, 104, 110, 122, 143, 155). Async failures are announced to assistive tech immediately without a focus trap — correct WCAG 3.3.1 / 4.1.3 behaviour for the error paths.
- **`showError()` (line 172–186) has a silent-failure guard**: a `null`/`undefined` response renders an explicit "Could not reach the server — is digital-twins web running?" message, so the UI never looks dead on a network failure.
- **Credential inputs have `aria-label`s** (spec `011-config-credentials` lines 282–283/418/453 satisfied):
  - Services: `renderCredInputs()` line 533–535 sets `aria-label` to `service.knob — placeholder-text`; the URL input gets `service + " endpoint"` (line 601).
  - Channels: every generated input (`enabled`, `max_items`, `timeout_s`, `email`, `imap_host`) gets an `aria-label` (lines 849, 859, 867, 880, 889).
- **`<html lang="en">`** (line 2), viewport meta present (line 5).
- **Form inputs have `required` + `autocomplete`** attributes (`username` / `current-password` / `new-password`) — good for AT and password managers.
- **Focus styles exist** (`style.css`: `input:focus, select:focus { outline:2px solid var(--accent) }`) — keyboard focus is visible.
- **No animation/transition** in the stylesheet, so `prefers-reduced-motion` is not a concern.
- **No host paths or usernames in the UI** (BR-11.2 / NFR-13 respected in the shipped HTML).
- **`doChat` error handling is correct** (line 465–467): the merged remediation/message/error string is wrapped in `{ error: msg }` before calling `showError`, so the actual chat error text is rendered — not the generic "Could not reach the server" fallback.

---

## Findings

### Moderate

**M1 — Invalid HTML nesting: button inside `<h2>`** (`index.html` line 147–149)
```html
<h2>Ingestion channels (admin only)
  <button id="channels-refresh-btn" class="btn ghost small">Refresh</button>
</h2>
```
A `<button>` is phrasing content; `<h2>` accepts only phrasing + `<br>`. Nesting an interactive control inside a heading is invalid HTML5 (the browser parses it fine, but validators and some AT treat it as a parse error). It also muddies the heading's accessible name ("Ingestion channels (admin only)Refresh") for screen readers.

**Fix:** move the button out of the `<h2>` into a sibling `<div class="row">` directly below the heading (the pattern already used by the services panel, line 140–142).

---

**M2 — `aria-label` overrides a visible `<label>` (double-label conflict)** (`index.html` line 97–101)
```html
<label class="inline">Source
  <select id="ingest-source" aria-label="Source to ingest">
```
The `<select>` is wrapped in a visible `<label>` ("Source") **and** carries `aria-label="Source to ingest"`. Per the ARIA spec, `aria-label` takes precedence over a programmatic `for`-associated label, so assistive tech announces "Source to ingest" and the visible "Source" text is effectively dead. The two texts also differ, which is confusing.

**Fix:** remove the `aria-label` and let the visible `<label>` association do the work (the `<select>` is already a child of the `<label>`, so the association is implicit and correct).

---

### Minor

**m1 — Point-count failures routed into the search error live region** (`index.html` `refreshPoints()`, line ~256–268)
When `GET /api/kb/points` fails, `refreshPoints()` calls `showError("search-error", …)`. The point count and the search are unrelated operations; a count-fetch failure is announced by the screen reader as a *search* error. This is a mislabelled live region.

**Fix:** give the point-count its own error slot (e.g. `<p id="points-error" class="error" role="alert">`) or, at minimum, prefix the message so the user knows it's a count error ("Point count unavailable: …").

**m2 — `#ingest-result` has no live-region semantics** (`index.html` line 105)
`<p id="ingest-result" class="hint"></p>` is updated on successful ingest via plain `textContent`. Unlike the error slots (all `role="alert"`), a successful async result is **not** announced to AT. The same applies to `#chat-answer` (line 123) — chat responses set via `textContent` on a non-alert element.

**Fix:** add `role="status"` (polite live region) to `#ingest-result` and `#chat-answer` so successful async output is announced without stealing focus.

**m3 — Inline button inside `<p>` on the sign-in form** (`index.html` line 28–30)
```html
<p class="hint">Forgot the password? <button type="button"
    class="btn ghost" id="load-credentials-btn">Load credentials</button></p>
```
Technically valid (`<button>` is phrasing content, allowed in `<p>`), but mixing an interactive control into a hint sentence is a minor semantic smell. The button's accessible name is fine; this is a styling/structure note only.

**m4 — `:focus` instead of `:focus-visible`** (`style.css`)
`input:focus, select:focus { outline:2px solid var(--accent) }` shows a focus ring on **mouse click** too. `:focus-visible` (supported in all modern browsers) shows the ring only for keyboard navigation, reducing visual noise. With zero `:focus-visible` rules in the sheet, the browser default ring is also present in some engines, so the ring can double up.

**Fix:** change `:focus` to `:focus-visible` (or keep both with `:focus-visible` as the primary rule).

**m5 — Small-text density at 0.7–0.85rem** (`style.css`)
- `.badge` / `.env-override` ~0.7rem (~10.5px)
- `.status-pill` 0.75rem
- `.dash-row` 0.8rem
- `.audit-row` 0.85rem
- `.service-remediation` 0.8rem

These are readable on a desktop at 100% zoom but are small for low-vision users. WCAG 1.4.4 (Resize Text) requires text to be readable at 200% zoom — at 200% these become ~21–24px, which is acceptable, but the base size is on the small side. No hard fail, but worth considering a minimum of 0.85rem (≈13.75px) for secondary text.

**m6 — No dark-mode / `prefers-color-scheme` support** (`style.css`)
The sheet has a fixed light palette (`--bg:#f7f8fa`, `--card:#fff`) with no `@media (prefers-color-scheme: dark)`. Users who have set their OS to dark mode get a bright white UI. Not a WCAG fail (light mode is valid), but a common a11y expectation.

**m7 — `#chat-answer` and `#search-results` are plain `<div>`s** (`index.html` lines 92, 123)
These containers receive multi-paragraph result text. They are not `role="region"` or `aria-live` — so the *content* of search results / chat answers is not reliably announced on update (only the error slots are). The result text itself is readable when focused/scrubbed, but AT users may miss the update.

**Fix:** add `role="status"` (or `aria-live="polite"`) to `#search-results` and `#chat-answer`.

---

### Informational

**i1 — No skip-navigation link**
The single-page UI has no `<a class="skip-link">` to skip past the topbar. With only one `header` landmark and a short page, the impact is low, but it's a best practice for keyboard users on longer pages.

**i2 — Heading structure is flat (no `<h1>`)**
The page uses `<h2>` cards + one `<h3>` "Last run (audit)" at line 109. The `brand` span in the topbar (line 11) is not a heading. The document has no top-level `<h1>`. Screen-reader users navigating by heading get a flat list of `<h2>` cards, which is acceptable but could benefit from a visually-hidden `<h1>` naming the app ("digital-twins personal KB") for document outline.

**i3 — `showError(slot, null)` "clear before async" pattern is misleading at call sites**
Several call sites (`doSignin` line 302, `doSignup` line 333, `doSearch` line 376, `doIngest` line 424, `doChat` line 453, `saveService` line 662, `saveChannel` line 921, `doLoadCredentials` line 949) call `showError(slot, null)` to clear a stale error before an async request. But `showError` (line 172–186) treats a `null`/`undefined` `res` as "the request never returned JSON" and renders the **"Could not reach the server"** fallback message — so the "clear" call actually **sets** the message to the network-failure text for a moment before the real response arrives.

This works (the message gets overwritten by the real response on success, or stays as the network-failure text on a true network error), but the naming is misleading: `showError(slot, null)` reads as "clear the error" but behaves as "show a generic network-error message." It also means the user briefly sees "Could not reach the server" on every action, even when the server is healthy — which is noisy and confusing.

**Fix (optional):** introduce an explicit `clearError(slot)` helper (just `el(slot).textContent = ""`) and use it for the "reset before async" calls; reserve `showError(slot, null)` for the genuine "fetch failed" catch paths. Alternatively, change `showError` to treat `null` as "clear" and add a separate `showNetworkError(slot)` for the catch paths.

---

## Contrast verification (WCAG 1.4.3 AA — normal text 4.5:1, large text 3:1)

All text pairs **pass** AA. No colour-contrast fixes required.

| Pair | Ratio | Verdict |
|---|---|---|
| `--ink #1f2328` on `--bg #f7f8fa` (body text) | 14.87:1 | ✅ Pass |
| `--muted #6a737d` on white (hints) | 4.82:1 | ✅ Pass (barely) |
| `--muted #6a737d` on `--bg #f7f8fa` | 4.53:1 | ✅ Pass (borderline) |
| `--error #b3261e` on white | 6.54:1 | ✅ Pass |
| `--accent #0b5cad` on white (links / ghost btn) | 6.67:1 | ✅ Pass |
| white on `--accent #0b5cad` (primary btn) | 6.67:1 | ✅ Pass |
| `#8a5b00` on `#fdf3dc` (`.env-override`) | 5.32:1 | ✅ Pass |
| `.status-pill.ok #1a7f37` on white | 5.08:1 | ✅ Pass |
| `.status-pill.unreachable #b42318` on white | 6.57:1 | ✅ Pass |
| `--line #d8dde3` on white (borders) | 1.37:1 | n/a (non-text, decorative border) |

The only near-miss is `--muted` on `--bg` at **4.53:1** — just above the 4.5:1 threshold. If `--bg` or `--muted` is ever adjusted, re-check this pair.

---

## Suggested priority

1. **M1** (button-in-`<h2>`) — fix first; invalid HTML and affects AT heading announcement.
2. **M2** (double-label on `#ingest-source`) — fix first; cheap one-attribute removal.
3. **m2 / m7** (add `role="status"` to async success slots) — makes success announcements reliable for AT users.
4. **m1** (point-count error routing) — clarify the live-region mapping.
5. **i3** (`showError(slot, null)` naming) — cosmetic refactor; the behaviour is correct but the API is misleading.
6. **m4** (`:focus-visible`) — cheap CSS swap.
7. **m3 / m5 / m6 / i1 / i2** — nice-to-haves, no urgency.

All fixes are small, localised to `index.html` / `style.css` / the `showError` helper, and do not touch the REST contract.
