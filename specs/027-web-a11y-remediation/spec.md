# Feature Specification: Web UI Accessibility Remediation (a11y audit findings)

**Feature Branch**: `027-web-a11y-remediation`

**Created**: 2026-11-24

**Status**: Draft (spec-only; authored from `docs/finding-web-a11y-audit.md`, 2026-11-24)

**Input**: Owner directive (EYW-906): "create openspecs to address the issues of
`/home/terry/projects/digital-twins/docs/finding-web-a11y-audit.md`. output the
openspecs artefacts." The audit found **no WCAG AA hard-fail** issues (all colour
contrast passes AA) but **eleven findings**: 2 moderate (M1, M2), 6 minor
(m1–m6 — wait, see re-map below), 3 informational (i1–i3).

> **Finding→FR mapping note (author's reading).** The audit's own "Suggested
> priority" section (the source of truth for ordering) lists: M1, M2, *m2/m7*,
> m1, i3, m4, then "m3 / m5 / m6 / i1 / i2". The audit body defines m1–m6 in the
> "Minor" section and **m7** is referenced in "Suggested priority" but only
> appears in the body as the `#chat-answer`/`#search-results` plain-`<div>`
> finding that the audit labels **"m7"** in the minor list header region. To keep
> the spec internally consistent, this document re-numbers the minor findings
> into a stable set **m1–m7** (m7 = async success slots get `role="status"`,
> which the audit lists *both* under "m2 — `#ingest-result`" *and* "m7 —
> `#chat-answer` and `#search-results`"). The FRs below cite the audit's original
> identifiers so an implementer can cross-check against the audit doc line by line.

## Verified starting state (from shipped code, 1.0.0)

- **All 13 error slots are `role="alert"`** — `index.html` lines 31, 33, 48, 60,
  65, 70, 75, 91, 104, 110, 122, 143, 155. Async *failures* are already announced
  to assistive tech (correct WCAG 3.3.1 / 4.1.3 behaviour).
- **No `role="status"` / `aria-live` / `role="region"` anywhere in the UI** —
  confirmed by grep (zero matches). This is the root cause of the "success slots
  not announced" findings (m2 / m7).
- **`showError(slot, res)`** (line 172–186): a `null`/`undefined` `res` renders the
  **"Could not reach the server"** fallback (silent-failure guard). Call sites that
  pass `null` to *clear* a stale error before an async request therefore briefly
  display that fallback (i3). There is **no `clearError` helper**.
- **M1**: `<button id="channels-refresh-btn">` is nested *inside* the
  `<h2>Ingestion channels (admin only) …</h2>` (lines 147–149) — invalid HTML5
  (interactive control inside a heading) and muddies the accessible name.
- **M2**: `<select id="ingest-source" aria-label="Source to ingest">` (line 97–98)
  is wrapped in a visible `<label>` **and** carries `aria-label` — double-label
  conflict; `aria-label` wins so the visible "Source" is dead text.
- **m1**: `refreshPoints()` (lines 254–269) routes a
  `GET /api/kb/points` failure into the **search** error slot
  (`showError("search-error", …)` at lines 262, 267) — a mislabelled live region.
- **m4**: `input:focus, select:focus { outline:2px solid … }` (style.css lines
  156–160) — `:focus` (shows on mouse click too); zero `:focus-visible` rules in
  the sheet.
- **m5**: small-text density at 0.7–0.85rem (`.badge` 0.7rem ×3, `.status-pill`
  0.75rem, `.dash-row .badge` 0.7rem, `.channel-row .channel-badges .badge`
  0.7rem, `.env-override` 0.75rem, `.service-remediation` 0.8rem, `.audit-row`
  0.85rem) — secondary text is small for low-vision users.
- **m6**: fixed light palette (`--bg:#f7f8fa`, `--card:#fff`, style.css lines
  4–7); no `@media (prefers-color-scheme: dark)` block.
- **i1/i2**: no `<a class="skip-link">`; no `<h1>` (the topbar `brand` span at
  line 11 is not a heading; page opens directly at `<h2>` cards + one `<h3>`).
- **Colour contrast**: all text pairs pass WCAG 1.4.3 AA (audit's table). The only
  near-miss is `--muted #6a737d` on `--bg #f7f8fa` at **4.53:1** (just above the
  4.5:1 threshold) — *no change required*, but a re-check is required if either
  token is ever adjusted.
- **`<html lang="en">`** (line 2) and viewport meta (line 5) present.
- **No host paths / usernames in the shipped HTML** (BR-11.2 / NFR-13 respected).

## Scope decision: what this spec covers

The task ("address the issues of the audit") is interpreted as **all eleven
findings**, triaged into two work bands:

- **Band A (defect-grade, MUST ship)** — invalid HTML, mislabelled/dead labels,
  and missing live-region semantics that affect assistive-tech users: **M1, M2,
  m1, m2/m7 (async success slots)**. These are the audit's own #1–#4 priority
  items and are the ones that actually change what a screen-reader user hears.
- **Band B (nice-to-have, SHOULD where cheap / MAY)** — visual polish and
  best-practice structure with no AT hard impact: **i3 (clearError API), m4
  (:focus-visible), m5 (secondary-text minimum), m6 (dark mode), m3 (button-in-`<p>`),
  i1 (skip-link), i2 (visually-hidden `<h1>`)**.

A feature spec that only captured Band A would leave the audit's remaining
findings unaddressed; the task asks to address *the issues*, so both bands are
scoped here, with Band B items individually tagged so a reviewer can reject any
specific one without rejecting the whole slice.

## User Scenarios & Testing

### User Story 1 — Screen-reader user hears a complete, correctly-labelled page (Priority: P1)

A screen-reader user navigates the KB UI and (a) never hears a mislabelled
heading ("Ingestion channels (admin only)Refresh"), (b) hears the ingest-source
select announced once as "Source" (the visible label), and (c) hears *successful*
async results (ingest ran, a chat answer arrived, search results appeared)
announced without focus being stolen.

**Why this priority**: the audit's #1/#2/#3/#4 priority items (M1, M2, m2/m7) are
exactly the defects that make the page mis-announce to AT. Fixing them is the
definition of "addressed" for an a11y audit.

**Independent Test**: load the page, tab to the channels heading (AT reads
"Ingestion channels (admin only)" with *no* "Refresh" suffix), tab to the source
select (AT reads "Source"), trigger an ingest with a live backend and confirm the
success message in `#ingest-result` is announced (it now carries
`role="status"`).

**Acceptance Scenarios**:

1. **Given** the channels card renders, **when** a screen reader reads the
   heading, **then** it announces **"Ingestion channels (admin only)"** and the
   Refresh button is a *sibling* control, not part of the heading.
2. **Given** the ingest-source `<select>` renders, **when** focus is placed on it
   by AT, **then** it is announced as **"Source"** (the visible label) — there is
   no `aria-label` override.
3. **Given** an async operation succeeds (ingest / search / chat), **when** its
   result slot updates, **then** the update is announced via a polite
   (`role="status"`) live region without moving focus.
4. **Given** `GET /api/kb/points` fails, **when** the point count fetch errors,
   **then** the failure is announced in a **point-count-specific** error slot
   (or a message clearly prefixed "Point count unavailable: …"), **not** in the
   search error slot.

### User Story 2 — Keyboard + low-vision + OS-dark-mode users get a less noisy, legible UI (Priority: P2)

A keyboard user sees a focus ring *only* for keyboard navigation; a low-vision
user's secondary text is ≥ 0.85rem; an OS-dark-mode user gets a dark palette
instead of a bright-white screen.

**Independent Test**: tab through the form with the keyboard — the focus ring
appears for keyboard focus; inspect computed `font-size` of `.badge` /
`.status-pill` / `.dash-row .badge` / `.service-remediation` — all ≥ 0.85rem;
set the OS to dark mode and reload — the page uses a dark palette.

## Functional Requirements

### Band A — defect-grade (MUST ship)

- **FR-001 (M1)**: The Refresh button MUST be moved **out** of the
  `<h2>` and rendered as a sibling (e.g. inside a `<div class="row">` directly
  below the heading, the pattern already used by the services panel). After the
  fix, the channels heading contains **no** interactive element; the button keeps
  its `id="channels-refresh-btn"` and click behaviour (`loadChannels`).

- **FR-002 (M2)**: The `aria-label="Source to ingest"` MUST be **removed** from
  `<select id="ingest-source">`. The visible `<label>` wrapping the select (its
  implicit association) is the single source of the accessible name. No other
  label/aria change on this control.

- **FR-003 (m1)**: `refreshPoints()` MUST route point-count failures to a
  **dedicated** slot, not `search-error`. Preferred: a new
  `<p id="points-error" class="error" role="alert">` placed under the point-count
  line; `showError("points-error", …)` for the JSON-error and network-error paths.
  Acceptable alternative (if the new slot is not added): keep the search slot but
  prefix the message "Point count unavailable: …" so the AT announcement is not
  misread as a search failure. The search error slot MUST be free for genuine
  search failures only.

- **FR-004 (m2 / m7)**: The async **success** output slots MUST carry polite
  live-region semantics so successful output is announced without stealing focus:
  add `role="status"` to `<p id="ingest-result">`, `<div id="chat-answer">`, and
  `<div id="search-results">`. (These are the three non-`role="alert"` slots the
  audit names.) The 13 existing `role="alert"` error slots are **unchanged**.

### Band B — nice-to-have (SHOULD/MAY; individually rejectable)

- **FR-005 (i3)**: Introduce an explicit `clearError(slot)` helper (just
  `el(slot).textContent = ""`) and replace the misleading
  `showError(slot, null)` "clear-before-async" call sites (audit lists line ~302,
  ~333, ~376, ~424, ~453, ~662, ~921, ~949 — verify against shipped code; the
  shipped line numbers in 1.0.0 differ slightly) with `clearError(slot)`.
  `showError(slot, null)` is **reserved** for genuine "the request never returned
  JSON" catch paths (which already exist as
  `showError(slot, {error:"network error"})` at lines 267/294/etc., and the
  literal `null` catch paths). Net effect: a healthy server no longer flashes
  "Could not reach the server" on every action. **Non-negotiable constraint**:
  the silent-failure guard behaviour on a *real* network failure is preserved —
  this is a naming/API cleanup, not a behaviour change to the catch paths.

- **FR-006 (m4)**: The focus rule MUST use `:focus-visible` as the primary rule
  so the ring shows for keyboard navigation and not on mouse click. Keep a
  fallback `:focus` rule (or accept the browser default) so engines without
  `:focus-visible` still show a ring. **Non-negotiable constraint**: keyboard
  focus MUST remain visible (WCAG 2.4.7).

- **FR-007 (m5)**: Secondary text (`.badge`, `.status-pill`, `.dash-row .badge`,
  `.channel-row .channel-badges .badge`, `.env-override`,
  `.service-remediation`, `.audit-row`) MUST use a minimum font-size of
  **0.85rem** (≈13.75px). Bump the 0.7rem / 0.75rem / 0.8rem secondary rules to
  0.85rem. Body text (15px base) and primary UI text are unchanged.
  **Non-negotiable constraint**: WCAG 1.4.4 (Resize Text) is already satisfied
  at 200% zoom; this raises the *base* legibility floor, not a contrast change.

- **FR-008 (m6)**: Add an `@media (prefers-color-scheme: dark)` block that
  redefines the palette CSS custom properties (`--bg`, `--card`, `--ink`,
  `--muted`, `--line`, `--accent`, `--error`, and the status-pill ok/unreachable
  colours) so an OS-dark-mode user gets a dark UI. **Non-negotiable constraint**:
  every dark-mode text/background pair MUST meet the same AA contrast ratios as
  the light palette (the audit's contrast table is the acceptance reference).
  This is the one Band B item with a measurable acceptance bar.

- **FR-009 (m3)**: The "Load credentials" button MUST NOT be mixed inline into
  the sign-in hint sentence. Move it to its own line / row below the hint (or
  accept the current structure and document the decision — it is *technically
  valid* HTML). This is a low-priority semantic-smell cleanup; the button's
  accessible name and behaviour are unchanged.

- **FR-010 (i1)**: Add a visually-hidden (or visible-on-focus) skip link
  `<a class="skip-link" href="#main-content">Skip to content</a>` as the first
  focusable element in `<body>`, targeting the existing `<main>` landmark.
  `#main-content` (or an equivalent id) MUST exist as a target.

- **FR-011 (i2)**: Add a visually-hidden `<h1>` naming the application
  (e.g. "digital-twins personal KB") immediately inside the top of the content
  region so the document outline has a top-level heading. The topbar `brand`
  span remains a span (no visual change). The existing `<h2>` cards and the
  `<h3>` "Last run (audit)" are unchanged.

## Success Criteria

- **SC-001**: A validator (or a hand-check of the DOM) confirms the channels
  `<h2>` contains no interactive descendant, and the `#ingest-source` select has
  exactly one effective accessible name ("Source").
- **SC-002**: With AT (or a DOM inspection asserting the attributes),
  `#ingest-result`, `#chat-answer`, and `#search-results` each carry
  `role="status"`, and a point-count failure does **not** write to
  `#search-error` (it writes to `#points-error` or a prefixed message).
- **SC-003**: Keyboard tabbing shows a focus ring on keyboard focus; a mouse
  click on an input does **not** leave a persistent outline (verifiable by
  inspecting the `:focus-visible` rule in the served `style.css`).
- **SC-004**: Computed font-size of every secondary-text selector in FR-007 is
  ≥ 0.85rem in the served `style.css`.
- **SC-005**: Serving the page under a `prefers-color-scheme: dark` media query
  produces a dark palette whose text/background pairs meet AA (spot-check at
  least `--ink` on `--bg` and `--muted` on `--card`).
- **SC-006**: The shipped `index.html` and `style.css` still contain **no** host
  path, username, or install location (NFR-13) — the new skip-link / `<h1>` /
  palette tokens are generic.
- **SC-007**: All **13** existing `role="alert"` error slots are present and
  unchanged in count/ids after the change (no regression to the failure
  announcement paths).

## Out of scope

- Any change to the **REST contract** (`web/app.py`) — the audit explicitly notes
  all fixes are local to `index.html` / `style.css` / the `showError` helper.
  (FR-005 touches only the inline JS helper, not the API.)
- Automated a11y tooling / CI gate (the audit was manual/static because no
  automated tool was available in that environment). Adding a
  `squirrel`/axe/Pa11y CI job is a *separate* follow-up and out of scope here.
- Any colour-contrast change to the *existing* light palette (all pairs already
  pass AA; the near-miss `--muted` on `--bg` at 4.53:1 is left as-is per the
  audit, with a re-check mandated in FR-008 only if a token is adjusted).
- Redesign of the visual layout / design tokens (that is the UI Designer's
  remit; this slice is a11y remediation only, to the shipped design).
