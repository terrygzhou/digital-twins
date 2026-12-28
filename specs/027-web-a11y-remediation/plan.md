# 027 — Web UI Accessibility Remediation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Remediate all eleven findings (2 moderate, 6 minor, 3 informational) from `docs/finding-web-a11y-audit.md` in the shipped web UI (`index.html` + `style.css`), so a screen-reader user hears a correctly-labelled page with reliable async announcements, a keyboard user sees a clean focus ring, and low-vision / dark-mode users get a legible palette.

**Architecture:** UI-only delta in `digital_twins/web/static/index.html` (markup + inline JS) and `digital_twins/web/static/style.css`. No REST contract changes (`web/app.py` untouched). Band A (defect-grade): move the Refresh button out of `<h2>`, remove the double `aria-label`, give `refreshPoints()` its own error slot, and add `role="status"` to the three async success slots. Band B (nice-to-have): `clearError()` helper, `:focus-visible`, secondary-text minimum 0.85rem, dark-mode media query, button-in-`<p>` restructure, skip-link, visually-hidden `<h1>`.

**Tech Stack:** Plain HTML + vanilla JS (inline `<script>`, `"use strict"`, `var`-style, no framework) in `index.html`; plain CSS in `style.css` (no preprocessor). pytest + `http.client` for served-page assertions. Node.js available for any JS-level extraction if needed (unlikely — all Band A fixes are markup/attribute-level).

**Spec:** `specs/027-web-a11y-remediation/spec.md` (authority).

## Global Constraints

(verbatim requirements from the 027 spec — every task implicitly includes these)

- **FR-001 (M1)**: The Refresh button MUST be moved out of the `<h2>` into a sibling element. The channels heading contains no interactive descendant after the fix.
- **FR-002 (M2)**: `aria-label="Source to ingest"` MUST be removed from `<select id="ingest-source">`. The visible `<label>` wrapping it is the sole accessible-name source.
- **FR-003 (m1)**: `refreshPoints()` MUST route point-count failures to a dedicated slot (`#points-error`) or a prefixed message — NOT the `search-error` slot.
- **FR-004 (m2/m7)**: `role="status"` MUST be added to `#ingest-result`, `#chat-answer`, and `#search-results`.
- **FR-005 (i3)**: `clearError(slot)` helper; misleading `showError(slot, null)` "clear-before-async" call sites replaced. The silent-failure guard on real network failures is preserved.
- **FR-006 (m4)**: `:focus-visible` as primary focus rule; keyboard focus MUST remain visible (WCAG 2.4.7).
- **FR-007 (m5)**: Secondary text minimum font-size 0.85rem (`.badge`, `.status-pill`, `.dash-row .badge`, `.channel-row .channel-badges .badge`, `.env-override`, `.service-remediation`, `.audit-row`).
- **FR-008 (m6)**: `@media (prefers-color-scheme: dark)` block with AA-compliant dark palette.
- **FR-009 (m3)**: "Load credentials" button not mixed inline into the sign-in hint sentence.
- **FR-010 (i1)**: Skip-link `<a class="skip-link" href="#main-content">Skip to content</a>` as first focusable element in `<body>`.
- **FR-011 (i2)**: Visually-hidden `<h1>` naming the application.
- **SC-001..SC-007**: All success criteria from the spec.
- **NFR-13**: No host path, username, or install location in shipped code.
- Standing guards must stay green: `tests/integration/test_portability.py` (T006), `tests/unit/test_knob_docs.py` (T027 — vacuous: no new knobs).
- Test-first (constitution III): Task 1 lands the failing tests BEFORE any `index.html` / `style.css` change.

---

## Context (zero-knowledge engineer's orientation)

- `digital_twins/web/static/index.html` (1175 lines) is the entire web UI: one inline `<script>` (vanilla JS, `"use strict"`, `var`-style, no ES modules). The `showError(id, res)` helper at line ~172 renders `res.error` / `res.message` / or the "Could not reach the server" fallback when `res` is null/undefined. There is no `clearError` helper.
- **M1 location** (lines 147–149): `<h2>Ingestion channels (admin only)<button id="channels-refresh-btn" class="btn ghost small">Refresh</button></h2>`. The services panel above (lines ~140–142) already uses the correct pattern: `<h2>Services</h2>` followed by `<div class="row"><button …>Test all</button></div>`.
- **M2 location** (lines 97–101): `<label class="inline">Source <select id="ingest-source" aria-label="Source to ingest">…</select></label>`. The `aria-label` is redundant and overrides the visible label.
- **m1 location** (`refreshPoints()`, lines ~254–269): on JSON error or network catch, calls `showError("search-error", …)`. The `#search-error` slot (line 91) is also used by `doSearch`.
- **m2/m7 location**: `#ingest-result` (line 105, `<p class="hint">`), `#chat-answer` (line 123, `<div class="results">`), `#search-results` (line 92, `<div class="results">`) — none carry `role="status"` or `aria-live`.
- **i3 call sites** (the misleading `showError(slot, null)` "clear-before-async" pattern): `doSignin` (~line 302), `doSignup` (~line 333), `doSearch` (~line 376), `doIngest` (~line 424), `doChat` (~line 453), `saveService` (~line 662), `saveChannel` (~line 921), `doLoadCredentials` (~line 949). Note: `doSignin` and `doSignup` actually use `el("…-error").textContent = ""` directly (not `showError(slot, null)`) — verify against shipped code.
- **m4 location** (`style.css` lines 156–160): `input:focus, select:focus { outline:2px solid var(--accent); … }`. Zero `:focus-visible` rules in the sheet.
- **m5 selectors** (`style.css`): `.service-badges .badge` (0.7rem, line 296), `.env-override` (0.7rem, line 305), `.status-pill` (0.75rem, line 315), `.service-remediation` (0.8rem, line 332), `.channel-row .channel-badges .badge` (0.7rem, line 371), `.channel-row .status-pill` (0.75rem, line 380), `.dash-row` (0.8rem, line 413), `.dash-row small.dash-endpoint` (0.75rem, line 425), `.dash-row .badge` (0.7rem, line 430), `.audit-row` (0.85rem, line 239 — already at minimum).
- **m6**: `:root` CSS custom properties (lines 3–11) define the light palette. No `@media (prefers-color-scheme: dark)` block exists.
- **m3 location** (lines 28–30): `<p class="hint">Forgot the password? <button type="button" class="btn ghost" id="load-credentials-btn">Load credentials</button></p>`.
- **i1/i2**: `<body>` opens directly with `<header class="topbar">` (line 9). No skip-link. No `<h1>` anywhere.
- **All 13 error slots** carry `role="alert"`: lines 31, 33, 48, 60, 65, 70, 75, 91, 104, 110, 122, 143, 155. These are unchanged by this spec.
- Existing 009/011 static-contract tests live in `tests/integration/test_web_config_probe.py` and `tests/integration/test_web_config_credentials_ui.py` (`_get_index_html` helper + marker assertions on served HTML). The `web_config_app` fixture from `test_web_config_api.py` yields `(app, db, host, port, admin_token, reader_token, config_dir)`.
- Tests run from repo root: `.venv/bin/python -m pytest`. HTTP/socket tests must run escalated (sandbox blocks sockets).

---

## Task List

Test-first: Task 1 lands the failing tests before any implementation.

### Phase 1 — Setup

- [ ] **T001**: Read `spec.md`. Confirm the shipped `index.html` and `style.css` line numbers referenced in the audit still match (the 1.0.0 code is the reference; verify against the working tree). Record any drift in the SDD ledger.

- [ ] **T002**: Confirm standing guards green before starting: `pytest tests/integration/test_portability.py` and `pytest tests/unit/test_knob_docs.py`. Record baseline.

### Phase 2 — Band A (defect-grade, MUST ship)

- [ ] **T003 (test-first)**: Write `tests/integration/test_web_a11y_remediation.py` — RED tests asserting the Band A fixes:
  - (a) The channels `<h2>` does NOT contain a `<button` (M1 / FR-001). The `channels-refresh-btn` id exists outside the heading.
  - (b) The `#ingest-source` `<select>` has NO `aria-label` attribute (M2 / FR-002).
  - (c) `#points-error` element exists with `role="alert"` (m1 / FR-003). The `refreshPoints` JS code does NOT reference `"search-error"` (grep the served HTML for the `refreshPoints` function body).
  - (d) `#ingest-result`, `#chat-answer`, and `#search-results` each carry `role="status"` (m2/m7 / FR-004).
  - (e) SC-007 regression: all 13 `role="alert"` error slots are present and unchanged.
  
  RED: the current shipped HTML fails all five assertions (button in `<h2>`, `aria-label` present, no `#points-error`, no `role="status"`, and the `refreshPoints`→`search-error` coupling exists).

- [ ] **T004**: Implement Band A fixes in `digital_twins/web/static/index.html`:
  - **M1 (FR-001)**: Move `<button id="channels-refresh-btn" …>Refresh</button>` out of the `<h2>` into a `<div class="row">` sibling directly below the heading (mirroring the services panel pattern at lines ~140–142).
  - **M2 (FR-002)**: Remove `aria-label="Source to ingest"` from `<select id="ingest-source">`.
  - **m1 (FR-003)**: Add `<p id="points-error" class="error" role="alert"></p>` under the point-count line (after the `<span id="point-count">` line in the dashboard area, or directly under the point-count display). In `refreshPoints()`, replace both `showError("search-error", …)` calls with `showError("points-error", …)`.
  - **m2/m7 (FR-004)**: Add `role="status"` to `<p id="ingest-result" class="hint">`, `<div id="chat-answer" class="results">`, and `<div id="search-results" class="results">`.

- [ ] **T005**: Run the T003 tests; confirm GREEN (all 5 assertions pass). Run 009/011 regressions (`test_web_config_probe.py`, `test_web_config_credentials_ui.py`) — must stay green.

### Phase 3 — Band B (nice-to-have, SHOULD/MAY)

- [ ] **T006**: Implement Band B fixes in `index.html` + `style.css`:
  - **i3 (FR-005)**: Add `function clearError(id) { var node = el(id); if (node) node.textContent = ""; }` next to `showError`. Replace the "clear-before-async" `showError(slot, null)` call sites with `clearError(slot)`. Verify each call site: `doSearch` (~line 376 `showError("search-error", null)`), `doIngest` (~line 424), `doChat` (~line 453), `saveService` (~line 662), `saveChannel` (~line 921 — already uses `prevError.textContent = ""` directly), `doLoadCredentials` (~line 949). The `.catch()` paths that genuinely mean "the request never returned JSON" keep `showError(slot, null)` (or switch to a `{error: "network error"}` object for clarity).
  - **m4 (FR-006)**: In `style.css`, change `input:focus, select:focus` to `input:focus-visible, select:focus-visible`. Add a fallback `input:focus, select:focus` rule (same outline) for engines without `:focus-visible` support, placed after the `:focus-visible` rule so the latter wins where supported.
  - **m5 (FR-007)**: Bump secondary-text font-sizes to 0.85rem minimum: `.service-badges .badge` 0.7→0.85, `.env-override` 0.7→0.85, `.status-pill` 0.75→0.85, `.service-remediation` 0.8→0.85, `.channel-row .channel-badges .badge` 0.7→0.85, `.channel-row .status-pill` 0.75→0.85, `.dash-row` 0.8→0.85, `.dash-row small.dash-endpoint` 0.75→0.85, `.dash-row .badge` 0.7→0.85. `.audit-row` is already 0.85rem — unchanged.
  - **m6 (FR-008)**: Add an `@media (prefers-color-scheme: dark)` block at the end of `style.css` redefining the `:root` custom properties: `--bg:#1a1a2e`, `--card:#16213e`, `--ink:#e4e6eb`, `--muted:#9ca3af`, `--line:#2d3748`, `--accent:#4d94ff`, `--accent-ink:#ffffff`, `--error:#ff6b6b`. Also override the hardcoded status-pill colours (`.status-pill.ok` → `#34d399`, `.status-pill.unreachable` / `.status-pill.auth-failed` → `#ff6b6b`) and `.env-override` (text `#fbbf24`, bg `#78350f`, border `#92400e`). Verify AA contrast for at least `--ink` on `--bg` and `--muted` on `--card`.
  - **m3 (FR-009)**: Move the "Load credentials" button out of the `<p class="hint">` into its own `<div class="row">` below the hint paragraph (or a standalone line). Keep the hint text "Forgot the password?" in the `<p>`.
  - **i1 (FR-010)**: Add `<a class="skip-link" href="#main-content">Skip to content</a>` as the first child of `<body>`. Add `id="main-content"` to the existing `<main>` element. Add CSS: `.skip-link { position: absolute; top: -40px; left: 0; padding: 8px; background: var(--accent); color: var(--accent-ink); z-index: 100; } .skip-link:focus { top: 0; }`.
  - **i2 (FR-011)**: Add `<h1 class="visually-hidden">digital-twins personal KB</h1>` immediately after the skip-link (or at the top of `<main>`). Add CSS: `.visually-hidden { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip: rect(0,0,0,0); white-space: nowrap; border: 0; }`.

- [ ] **T007**: Add Band B assertions to `tests/integration/test_web_a11y_remediation.py`:
  - `clearError` function exists in the served HTML.
  - `:focus-visible` appears in the served `style.css`.
  - No `font-size: 0.7rem` or `font-size: 0.75rem` or `font-size: 0.8rem` on secondary-text selectors in `style.css` (verify by reading the file and checking the specific selectors).
  - `@media (prefers-color-scheme: dark)` block exists in `style.css`.
  - `class="skip-link"` exists in `index.html`.
  - `<h1` exists in `index.html`.
  - The "Load credentials" button is NOT inside a `<p` element (check the surrounding markup structure).
  
  Run all tests; confirm GREEN.

### Phase 4 — Verify

- [ ] **T008**: Standing guards green: `pytest tests/integration/test_portability.py` and `pytest tests/unit/test_knob_docs.py`. The portability test (T006) checks for host paths in shipped files — the new skip-link, `<h1>`, and palette tokens are all generic, so this should pass.

- [ ] **T009**: Full suite: `.venv/bin/python -m pytest -q`. All tests green (the 027 tests are additive; no existing test should break).

- [ ] **T010**: Live redeploy for owner testing (if a local server is running):
  ```bash
  pkill -f "dtkb-pypi/bin/digital-twins w[e]b" || true
  sleep 1
  cd /home/terry/projects/digital-twins && /tmp/dtkb-pypi/bin/pip install . --no-deps -q
  KB_CONFIG_DIR=/tmp/dtkb-deploy/config KB_STATE_DIR=/tmp/dtkb-deploy/state \
    KB_WEB__BIND=0.0.0.0 setsid nohup /tmp/dtkb-pypi/bin/digital-twins web \
    >> /tmp/dtkb-deploy/server.log 2>&1 </dev/null &
  sleep 2
  curl -s http://127.0.0.1:8767/ | grep -c 'role="status"'
  # Expect 3 (ingest-result, chat-answer, search-results)
  curl -s http://127.0.0.1:8767/static/style.css | grep -c "focus-visible"
  # Expect ≥ 1
  ```
  NEVER kill the process holding the ~30GB GPU (the embedding model) — only the `digital-twins web` process.

