# EYWA-429 — SRS: Frontend UI — Task-Based Navigation, Missing Surfaces, Form & Session Polish

**Phase:** A (Specify + Plan) · **Status:** Draft, awaiting Terry's approval
**Sources (read only):** issue EYWA-429 ("review the existing UI and find the gaps
or opportunities", Terry Zhou, 2026-12-30); the UI-review comment and screenshots
attached to it (Playwright, 1440×900 and 390×844); `docs/eywa-429-ui-review.md`
(commit `ee3af25`, the todo-step review — rendered, not just read); current
`digital_twins/web/static/index.html` (1,219 lines, vanilla JS, no build step),
`digital_twins/web/static/style.css`, `digital_twins/web/app.py` (REST surface),
`digital_twins/mcp/dispatch.py` (schedule tools), `digital_twins/scheduler/`
(schedule/queue status), `AGENTS.md` (025 multi-tenant shipped in 1.0.0;
NFR-13 no host paths; 027 a11y remediation baseline; 45 web UI/a11y/tenant
tests green). The `openspec` CLI was not available in this run, so the change
dir is hand-authored in the existing layout and checked by hand against the
425 precedent.
**Scope of this revision:** new SRS (Phase A first pass). No architecture
detail — no framework, transport, or layout implementation choices — is
specified here; those are Phase B.

## 1. Purpose, scope, stakeholders

**Purpose.** The web UI is a single scrolling stack of cards with no
navigation: Search shares one card with Ingest and Audit, the admin side
column is first in DOM order on mobile, and three backend capabilities
(Tenants, Schedules, full run history) have no UI at all. Everything is
shown at once at the same weight, so nothing reads as primary. This SRS
specifies a task-based UI — one primary job per view, reached by
navigation — that exposes the surfaces the backend already serves,
keeps every existing API and 027 accessibility fix, and makes forms and
sessions behave predictably. It is a rearrangement plus three new
surfaces, not a new framework and not new backend behaviour beyond what
§8 states at requirement level.

**Scope at a glance.** 8 user stories (7 Must, 1 Should), 22 functional
requirements (19 Must, 3 Should), 45 acceptance criteria (2 per FR,
plus AC-20.3).
Technology-agnostic: requirements name the existing web surface and its
API endpoints because the sources named them; implementation choices
(tab mechanics, whether schedule access goes over a new web route or the
existing schedule tools) are Phase B.

**Stakeholders.** Terry (owner, sole approval gate); KB readers
(non-admin users who search and chat); tenant administrators (manage
tenants, services, channels, schedules, accounts); the scheduler /
ingest operator (runs and watches ingest); MCP-capable agents calling
the same backend (unchanged by this SRS, but the UI's schedule surface
must agree with them on the same schedules).

## 2. User stories

### US-1: Navigate by task, primary job first

**Story:** As a KB user, I want the UI organised by task — Search,
Ingest & Runs, Chat, and (admins only) Admin — with my primary job
first on every viewport, so that I can reach what I came for without
scrolling past panels that are not mine.

**Priority:** Must

**Independent test:** Sign in as a non-admin and as an admin; each sees
only their own tabs, Search is the first signed-in view, and on a
390×844 viewport Search appears before any admin/overview content.

**Functional requirements:** FR-1 (US-1), FR-2 (US-1), FR-3 (US-1)

**Acceptance scenarios**

1. **Scenario:** Primary task first on desktop and mobile
   - Given a signed-in user on a 390×844 viewport
   - When the signed-in view loads
   - Then the primary task (Search) is the first content presented and
     no admin/overview panel precedes it

2. **Scenario:** Admin-only surfaces hidden from non-admins
   - Given a signed-in non-admin user
   - When they look at the navigation
   - Then there is no Admin entry and no admin panel is reachable

3. **Scenario:** Switching tasks does not refetch everything
   - Given a signed-in admin on the Search task
   - When they open Admin for the first time
   - Then Admin data is loaded on demand, and no endpoint is fetched
     twice for the same view entry

**Acceptance criteria:** AC-1.1, AC-1.2, AC-2.1, AC-2.2, AC-3.1, AC-3.2

**Out of scope:** Deep-linking / URL routing per tab (Phase B may add;
not required to meet this story).

---

### US-2: Admin manages tenants in the UI

**Story:** As an admin, I want to list, create, suspend, and delete
tenants from the web UI, so that the multi-tenant flagship (025) is
operable without reading the API, and a suspended tenant's users stop
getting in immediately.

**Priority:** Must

**Independent test:** As admin, create a tenant, see it listed, suspend
it, and sign in as one of its users — the sign-in is refused; delete it
and it no longer appears.

**Functional requirements:** FR-4 (US-2), FR-5 (US-2), FR-6 (US-2)

**Acceptance scenarios**

1. **Scenario:** Tenant list shows current state
   - Given tenants exist with mixed active/suspended states
   - When an admin opens the Tenants surface
   - Then every tenant is listed with its state, and suspended tenants
     are visually and textually distinct from active ones

2. **Scenario:** Create then suspend then delete
   - Given an admin on the Tenants surface
   - When they create a tenant, suspend it, then delete it (confirming
     the deletion)
   - Then each step is reflected in the list without a page reload, and
     a suspended tenant's users are refused on their next access

3. **Scenario:** Destructive actions are confirmed
   - Given an admin about to delete a tenant
   - When they activate delete and dismiss the confirmation
   - Then nothing is deleted

**Acceptance criteria:** AC-4.1, AC-4.2, AC-5.1, AC-5.2, AC-6.1, AC-6.2

**Out of scope:** Tenant provisioning beyond the existing create
operation (e.g. identity-provider realm creation — EYWA-425); editing
a tenant's display name after creation.

---

### US-3: User manages schedules in the UI

**Story:** As a scheduler user or admin, I want to list, create,
update, delete, and run schedules from the web UI — seeing the next
run time — so that I do not need the MCP surface to run the ingest
schedule, and I can tell when the next run will fire.

**Priority:** Must

**Independent test:** Create a schedule in the UI, see its next-run
time, run it, see the run in history, then delete it; the same
schedule is visible through the MCP schedule tools.

**Functional requirements:** FR-7 (US-3), FR-8 (US-3), FR-9 (US-3)

**Acceptance scenarios**

1. **Scenario:** Schedule list shows next run
   - Given schedules exist for the caller
   - When they open the Schedules surface
   - Then each schedule shows its owner scope, state, and next-run
     time, and non-admins see only their own

2. **Scenario:** Create, run, update, delete a schedule
   - Given a caller with schedule permission
   - When they create a schedule, run it now, change its timing, and
     delete it
   - Then each change takes effect without a page reload, the run
     appears in Run history (US-4), and invalid timing is reported
     inline before anything is saved

3. **Scenario:** Presets offered for common cadences
   - Given a caller creating a schedule
   - When they open the create form
   - Then common cadences are offered as presets alongside a free-form
     timing entry, and picking a preset fills a valid timing

**Acceptance criteria:** AC-7.1, AC-7.2, AC-8.1, AC-8.2, AC-9.1, AC-9.2

**Out of scope:** Editing a schedule's source set beyond what the
backend schedule operation accepts (Phase B, from the existing
schedule contract); schedule templates shared across tenants.

---

### US-4: See the full run history, not just the last run

**Story:** As an admin, I want to see the full run history — every
recent run with its status, per-source counts, and who triggered it —
so that I can tell whether ingest is healthy and which source is
failing, instead of guessing from one "last run" line.

**Priority:** Must

**Independent test:** After several runs with mixed outcomes, open
Run history and verify every run is listed newest-first with status
and per-source counts, and a tenant filter narrows it.

**Functional requirements:** FR-10 (US-4), FR-11 (US-4)

**Acceptance scenarios**

1. **Scenario:** History lists all runs, newest first
   - Given audit history contains more than one run
   - When an admin opens Run history
   - Then every run in the requested window is listed newest-first,
     including status, trigger, and time — not only the most recent

2. **Scenario:** Per-source counts and tenant filter
   - Given runs recorded per source and across tenants
   - When an admin filters history by tenant and inspects a run
   - Then only that tenant's runs show, and the run's per-source
     counts are visible

3. **Scenario:** Empty history says so and points somewhere useful
   - Given no runs have been recorded yet
   - When an admin opens Run history
   - Then an empty state explains there are no runs and offers a way
     to trigger ingest

**Acceptance criteria:** AC-10.1, AC-10.2, AC-11.1, AC-11.2

**Out of scope:** Run detail drill-down beyond per-source counts
(e.g. chunk-level errors); exporting history.

---

### US-5: Search with filters, counts, and linked sources

**Story:** As a KB reader, I want to filter search by source (and, as
an admin, by tenant), see how many results came back, open a result's
source, and know when a result came from graph expansion, so that I
can trust and act on what I find instead of wading through unlabelled
text.

**Priority:** Must

**Independent test:** Search with a source filter and verify only that
source's results return with a count; open a result's source link;
verify a graph-expanded result is marked as such.

**Functional requirements:** FR-12 (US-5), FR-13 (US-5), FR-14 (US-5)

**Acceptance scenarios**

1. **Scenario:** Source (and admin tenant) filter narrows results
   - Given indexed content from several sources
   - When a reader searches with a source filter (an admin adding a
     tenant filter)
   - Then only matching results return, and non-admins cannot widen
     their scope with a tenant filter

2. **Scenario:** Result count and result-set control are shown
   - Given a search returns results
   - When the results render
   - Then the count is shown and the caller can request more/fewer
     results without retyping the query

3. **Scenario:** Sources are links and expansion is flagged
   - Given results that include a source URL and graph-expanded items
   - When the results render
   - Then source URLs are clickable links (not plain text) and
     graph-expanded results are identified as such

**Acceptance criteria:** AC-12.1, AC-12.2, AC-13.1, AC-13.2, AC-14.1, AC-14.2

**Out of scope:** Saved searches; full-text highlighting inside
results; relevance tuning (backend ranking unchanged).

---

### US-6: Chat with citations and a visible conversation

**Story:** As a KB user, I want chat answers to show their sources and
my conversation to stay visible so I can ask follow-ups in context,
so that I can check where an answer came from instead of trusting a
bare paragraph.

**Priority:** Should

**Independent test:** Ask a question that has grounded sources, verify
citations render under the answer, ask a follow-up, and verify both
exchanges remain visible with the second answer grounded in context.

**Functional requirements:** FR-15 (US-6), FR-16 (US-6), FR-17 (US-6)

**Acceptance scenarios**

1. **Scenario:** Answer shows its sources
   - Given the backend returns an answer with sources
   - When the answer renders
   - Then the sources are displayed with the answer, each identifiable
     (source / link where available), not discarded

2. **Scenario:** Conversation persists within the session
   - Given a user has asked one or more questions in a session
   - When they ask a follow-up
   - Then prior questions and answers remain visible in order, and the
     follow-up is answered in that context

3. **Scenario:** Unconfigured chat explains itself once
   - Given chat generation is not configured
   - When the user asks a question
   - Then the backend's remediation guidance is shown, and no stale
     "not implemented" hint is shown when generation is configured

**Acceptance criteria:** AC-15.1, AC-15.2, AC-16.1, AC-16.2, AC-17.1, AC-17.2

**Out of scope:** Conversation history surviving sign-out (persistence
across sessions — open question, §11); streaming answers; multi-user
shared conversations.

---

### US-7: Forms and session that behave predictably

**Story:** As any user, I want every form field visibly labelled,
buttons to stop double-submits while a save is in flight, sign-up
kept separate from sign-in, and an expired session to return me to
sign-in instead of a generic error, so that I never blank a field I
didn't mean to touch or lose a session mid-ingest.

**Priority:** Must

**Independent test:** On a narrow viewport, every services/channels
input shows a visible label; double-activate Save and verify one
request; expire the token and act — land on sign-in; open the auth
view and verify sign-up is behind a toggle.

**Functional requirements:** FR-18 (US-7), FR-19 (US-7), FR-20 (US-7)

**Acceptance scenarios**

1. **Scenario:** Visible labels, conditional account fields
   - Given an admin edits a service or channel
   - When the form renders on a narrow viewport
   - Then every field has a visible label, and account fields (email /
     imap host) appear only for sources that use them

2. **Scenario:** In-flight actions cannot be doubled
   - Given a save or ingest is in flight
   - When the user activates the same action again
   - Then exactly one request goes out and the action shows its busy
     state until it settles

3. **Scenario:** Auth is a flow, not two side-by-side cards
   - Given a first-time visitor
   - When they open the auth view
   - Then sign-in is primary and sign-up is reached by an explicit
     toggle, with a password-length hint and inline validation before
     submit; an expired session returns to sign-in on the next action

**Acceptance criteria:** AC-18.1, AC-18.2, AC-19.1, AC-19.2, AC-20.1, AC-20.2, AC-20.3

**Out of scope:** Password-reset / email verification flows (no
backend change specified); Keycloak sign-in UI (EYWA-425 owns it).

---

### US-8: Keyboard, screen-reader, and mobile parity

**Story:** As a keyboard or screen-reader user on desktop or mobile,
I want a skip link that lands on real content, a visible focus ring
on every interactive element, status that does not depend on colour
alone, and the primary task first on a phone, so that the UI is as
usable without a mouse as with one.

**Priority:** Must

**Independent test:** Tab through the signed-in UI at 390×844 and
1440×900: skip link lands on main content, every button/link shows a
focus ring, and a failed service reads as failed in text, not just
red.

**Functional requirements:** FR-21 (US-8), FR-22 (US-8)

**Acceptance scenarios**

1. **Scenario:** Skip link and focus ring reach everything
   - Given a keyboard user on the signed-in view
   - When they press Tab from the top
   - Then the skip link lands on the main landmark (never a hidden
     view), and every button and link shows a visible focus ring

2. **Scenario:** Status is readable without colour
   - Given a service probe fails or a schedule is suspended
   - When the status renders
   - Then the state is conveyed in text (and icon where used) in
     addition to colour

3. **Scenario:** Mobile shows the primary task first, forms one
   field per line
   - Given a 390×844 viewport
   - When a signed-in user opens the UI
   - Then the primary task is first and forms stack one field per
     line instead of wrapping multi-column grids unpredictably

**Acceptance criteria:** AC-21.1, AC-21.2, AC-22.1, AC-22.2

**Out of scope:** Full WCAG conformance certification (Phase B
targets the 027 remediation baseline plus the gaps above); touch
targets beyond the existing layout discipline.

---

### Traceability (US → FR → AC)

| US | Story | FRs | ACs |
|---|---|---|---|
| US-1 | Navigate by task, primary job first | FR-1, FR-2, FR-3 | AC-1.1, AC-1.2, AC-2.1, AC-2.2, AC-3.1, AC-3.2 |
| US-2 | Admin manages tenants in the UI | FR-4, FR-5, FR-6 | AC-4.1, AC-4.2, AC-5.1, AC-5.2, AC-6.1, AC-6.2 |
| US-3 | User manages schedules in the UI | FR-7, FR-8, FR-9 | AC-7.1, AC-7.2, AC-8.1, AC-8.2, AC-9.1, AC-9.2 |
| US-4 | See the full run history, not just the last run | FR-10, FR-11 | AC-10.1, AC-10.2, AC-11.1, AC-11.2 |
| US-5 | Search with filters, counts, and linked sources | FR-12, FR-13, FR-14 | AC-12.1, AC-12.2, AC-13.1, AC-13.2, AC-14.1, AC-14.2 |
| US-6 | Chat with citations and a visible conversation | FR-15, FR-16, FR-17 | AC-15.1, AC-15.2, AC-16.1, AC-16.2, AC-17.1, AC-17.2 |
| US-7 | Forms and session that behave predictably | FR-18, FR-19, FR-20 | AC-18.1, AC-18.2, AC-19.1, AC-19.2, AC-20.1, AC-20.2, AC-20.3 |
| US-8 | Keyboard, screen-reader, and mobile parity | FR-21, FR-22 | AC-21.1, AC-21.2, AC-22.1, AC-22.2 |

Every FR appears under exactly one US above (written `FR-x (US-x)` in
§3); every US has ≥1 FR; every AC verifies exactly one FR.

## 3. Functional requirements

MoSCoW: **Must** — required for Phase B to be called done; **Should** —
wanted, deferrable only by Terry's decision. All requirements are
technology-agnostic: they name surfaces and existing API operations,
not implementation.

**US-1 — Navigation by task**

- **FR-1 (US-1) — Task-based navigation, primary first [Must].** The
  signed-in UI SHALL present Search, Ingest & Runs, Chat, and (admin
  only) Admin as distinct top-level tasks, with Search the first
  presented task for every signed-in user, on desktop and on a
  390×844 viewport. Search, Ingest, and Audit SHALL no longer share
  one card.
- **FR-2 (US-1) — Role-scoped visibility [Must].** Non-admins SHALL
  see only Search, Ingest & Runs, and Chat; Admin and its panels
  SHALL not be reachable by a non-admin. Admin gating SHALL remain
  enforced by the existing role check on every Admin operation.
- **FR-3 (US-1) — Load on demand, never twice [Must].** Entering a
  task SHALL load only that task's data; Admin data SHALL load lazily
  on first Admin entry, and no endpoint SHALL be fetched twice for
  one entry into a view (the current duplicate `/api/config/channels`
  fetch is removed).

**US-2 — Tenants**

- **FR-4 (US-2) — Tenant list with state [Must].** The UI SHALL list
  tenants (using the existing `GET /api/tenants`) with each tenant's
  state (active / suspended), using text as well as styling to
  distinguish states.
- **FR-5 (US-2) — Create a tenant [Must].** An admin SHALL create a
  tenant from the UI (existing `POST /api/tenants`); the new tenant
  appears in the list without a page reload, and a server error is
  shown inline.
- **FR-6 (US-2) — Suspend and delete a tenant [Must].** An admin
  SHALL suspend and delete a tenant from the UI (existing
  `POST /api/tenants/suspend` / `POST /api/tenants/delete`); delete
  SHALL require an explicit confirmation; a suspended tenant's users
  SHALL be refused on their next access (existing server behaviour,
  surfaced through the session handling of FR-20).

**US-3 — Schedules**

- **FR-7 (US-3) — Schedule list with next run, owner-scoped [Must].**
  The UI SHALL list schedules with owner scope, state, and next-run
  time; non-admins SHALL see only their own schedules. The list SHALL
  agree with the existing MCP schedule tools (same underlying
  schedules).
- **FR-8 (US-3) — Create, update, delete, run now [Must].** A caller
  with schedule permission SHALL create, update, delete, and run a
  schedule from the UI; each change SHALL take effect without a page
  reload, a run SHALL appear in Run history (FR-10), and invalid
  timing SHALL be reported inline before saving.
- **FR-9 (US-3) — Cadence presets [Should].** Schedule creation SHALL
  offer common cadences as presets alongside free-form timing entry;
  selecting a preset SHALL fill a valid timing value.

**US-4 — Run history**

- **FR-10 (US-4) — Full history, newest first [Must].** The UI SHALL
  render the run history returned by `GET /api/audit/recent` — every
  run in the requested window, newest first, with status, trigger,
  and time — not only the first row. The window size SHALL be
  controllable (request more/fewer runs) without re-entering the view.
- **FR-11 (US-4) — Per-source counts and tenant filter [Must].**
  History SHALL show each run's per-source counts; an admin SHALL be
  able to filter history by tenant (existing `?tenant=` behaviour).
  An empty history SHALL show an empty state that offers a way to
  trigger ingest.

**US-5 — Search depth**

- **FR-12 (US-5) — Source filter; admin tenant filter [Must].** Search
  SHALL accept a source filter; admins SHALL additionally be able to
  filter by tenant. Non-admins SHALL NOT widen their scope with a
  tenant filter (server scoping unchanged).
- **FR-13 (US-5) — Result count and result-set control [Must].** Search
  results SHALL show a result count, and the caller SHALL be able to
  request more or fewer results without retyping the query.
- **FR-14 (US-5) — Linked sources, expansion flagged [Must].** Result
  source URLs SHALL be clickable links; results that came from graph
  expansion SHALL be identified as graph-expanded, distinct from
  direct vector results.

**US-6 — Chat depth**

- **FR-15 (US-6) — Citations shown [Should].** Chat answers SHALL
  display the sources returned with the answer (the backend already
  returns them), each identifiable by source and link where available.
- **FR-16 (US-6) — Visible conversation within the session [Should].**
  Within a signed-in session the UI SHALL keep prior questions and
  answers visible in order, and follow-up questions SHALL be answered
  in that conversation's context.
- **FR-17 (US-6) — Honest unconfigured state [Must].** When chat
  generation is unconfigured, the UI SHALL show the backend's
  remediation guidance; when generation is configured, no stale
  "not implemented" hint SHALL appear.

**US-7 — Forms & session**

- **FR-18 (US-7) — Visible labels, conditional fields [Must].** Every
  services/channels form field SHALL have a visible label (not only
  `aria-label` / placeholder). Account fields (email, imap host)
  SHALL render only for sources that use them.
- **FR-19 (US-7) — Busy / single-submit discipline [Must].** While a
  save, probe, ingest, or search is in flight, its action SHALL show
  a busy state and SHALL not fire a second request on repeat
  activation; the action SHALL re-enable when it settles (success or
  error).
- **FR-20 (US-7) — Auth flow and 401 handling [Must].** Sign-in SHALL
  be the primary auth view; sign-up SHALL be reached by an explicit
  toggle (not shown side by side). Sign-up SHALL show a
  password-length hint and validate inline before submit, with a
  show/hide password control. Any 401 from any API action SHALL
  return the user to sign-in (centralised, not per-panel), and the
  session's user/role indicator SHALL remain visible while signed in.

**US-8 — Accessibility & mobile**

- **FR-21 (US-8) — Skip link and focus ring everywhere [Must].** The
  skip link SHALL land on a stable main landmark that exists in both
  the auth and signed-in views. `:focus-visible` SHALL show a visible
  focus ring on buttons and links as well as inputs/selects.
- **FR-22 (US-8) — Colour-independent status; mobile stacking [Must].**
  Status (probe pills, dashboard rows, schedule/tenant state) SHALL
  be conveyed in text (and icon where used) in addition to colour.
  On a 390×844 viewport the primary task SHALL be first and forms
  SHALL stack one field per line; multi-column grids SHALL not wrap
  unpredictably.

## 4. Acceptance criteria

Each AC is testable; verification method is **test** (automated),
**demo** (walked through live) or **inspection** (read / config
review). AC-x.y verifies FR-x.

**FR-1**
- **AC-1.1** — Signed in as a non-admin, the four tasks are Search,
  Ingest & Runs, and Chat only, with Search first; Search, Ingest,
  and Audit are separate sections. *(demo)*
- **AC-1.2** — At 390×844 the primary task (Search) is the first
  content after sign-in; no admin/overview panel precedes it.
  *(demo)*

**FR-2**
- **AC-2.1** — A non-admin sees no Admin entry and cannot reach an
  Admin panel; an admin sees Admin. *(test)*
- **AC-2.2** — The gate is server-side too: an Admin operation
  called by a non-admin returns forbidden, not data. *(test)*

**FR-3**
- **AC-3.1** — Opening Admin for the first time loads Admin data;
  Search entry does not fetch Admin-only endpoints. *(test)*
- **AC-3.2** — Entering any view fetches each of its endpoints once
  (the duplicate `/api/config/channels` request is gone). *(test)*

**FR-4**
- **AC-4.1** — The Tenants surface lists every tenant with its state;
  suspended tenants are distinct from active ones in text, not only
  colour. *(test)*
- **AC-4.2** — A non-admin does not see the Tenants surface. *(test)*

**FR-5**
- **AC-5.1** — Creating a tenant from the UI adds it to the list
  without a page reload. *(test)*
- **AC-5.2** — A rejected create shows the server error inline and
  adds nothing. *(test)*

**FR-6**
- **AC-6.1** — Suspend and delete take effect in the list without a
  page reload; a suspended tenant's user is refused on next access.
  *(test)*
- **AC-6.2** — Dismissing the delete confirmation deletes nothing;
  confirming deletes the tenant. *(test)*

**FR-7**
- **AC-7.1** — The schedule list shows owner scope, state, and
  next-run time for each schedule. *(test)*
- **AC-7.2** — A non-admin sees only their own schedules; the list
  matches what the MCP schedule tools report. *(test)*

**FR-8**
- **AC-8.1** — Create, update, delete, and run-now each take effect
  without a page reload; a run appears in Run history. *(test)*
- **AC-8.2** — Invalid timing is reported inline before saving and
  no schedule is created/changed. *(test)*

**FR-9**
- **AC-9.1** — Common cadences are offered as presets in the create
  form. *(inspection)*
- **AC-9.2** — Selecting a preset fills a valid timing value that
  passes validation. *(test)*

**FR-10**
- **AC-10.1** — With more than one run recorded, Run history lists
  every run in the window, newest first, with status, trigger, and
  time — not only the most recent. *(test)*
- **AC-10.2** — The caller can request more/fewer runs without
  leaving the view. *(test)*

**FR-11**
- **AC-11.1** — Each run shows its per-source counts. *(test)*
- **AC-11.2** — An admin filtering by tenant sees only that tenant's
  runs; an empty history offers a way to trigger ingest. *(demo)*

**FR-12**
- **AC-12.1** — Searching with a source filter returns only that
  source's results. *(test)*
- **AC-12.2** — An admin's tenant filter narrows results; a
  non-admin's tenant filter cannot widen their scope. *(test)*

**FR-13**
- **AC-13.1** — Search results show a result count. *(test)*
- **AC-13.2** — Requesting more/fewer results does not require
  retyping the query. *(test)*

**FR-14**
- **AC-14.1** — Result source URLs are clickable links. *(test)*
- **AC-14.2** — Graph-expanded results are identified as such,
  distinct from direct results. *(test)*

**FR-15**
- **AC-15.1** — An answer returned with sources displays those
  sources with the answer. *(test)*
- **AC-15.2** — A source with no link still identifies itself (source
  name / chunk) rather than vanishing. *(inspection)*

**FR-16**
- **AC-16.1** — Prior questions and answers remain visible in order
  after a follow-up is asked. *(test)*
- **AC-16.2** — A follow-up is answered in the conversation's
  context (not as an isolated first question). *(demo)*

**FR-17**
- **AC-17.1** — With generation unconfigured, the backend's
  remediation guidance is shown. *(test)*
- **AC-17.2** — With generation configured, no "not implemented" hint
  appears. *(test)*

**FR-18**
- **AC-18.1** — Every services/channels field shows a visible label
  at 390×844 and 1440×900. *(demo)*
- **AC-18.2** — Account fields (email / imap host) appear only for
  sources that use them. *(test)*

**FR-19**
- **AC-19.1** — Activating Save twice in flight sends exactly one
  request; the action shows a busy state until it settles. *(test)*
- **AC-19.2** — Search, probe, and ingest actions disable/busy while
  in flight and re-enable on success and on error. *(test)*

**FR-20**
- **AC-20.1** — Sign-up is behind an explicit toggle; sign-in is the
  primary view. Sign-up shows a password-length hint, validates
  inline before submit, and offers show/hide password. *(demo)*
- **AC-20.2** — A 401 from any action returns to sign-in (not a
  generic per-panel error). *(test)*
- **AC-20.3** — The signed-in indicator still shows email and role
  while signed in. *(test)*

**FR-21**
- **AC-21.1** — The skip link lands on a main landmark present in
  both auth and signed-in views. *(test)*
- **AC-21.2** — Buttons and links show a visible focus ring under
  keyboard navigation. *(demo)*

**FR-22**
- **AC-22.1** — Probe, dashboard, schedule, and tenant states are
  readable in text without colour. *(inspection)*
- **AC-22.2** — At 390×844 forms stack one field per line and the
  primary task is first. *(demo)*

## 5. Non-functional requirements

- **Performance.** Entering a task loads only that task's data
  (FR-3); no view entry may issue more than one request per endpoint.
  Search, ingest, and chat remain asynchronous with the existing
  error handling — no action blocks on a backend timeout without a
  visible state. (Verification: request counting in tests, FR-3 ACs.)
- **Security / privacy.** Credentials stay write-only as today:
  masked `*_set` flags only, never values, in any new surface.
  Tenant and schedule scoping is enforced server-side exactly as the
  MCP tools enforce it; the UI never assumes a filter the server did
  not apply. No host path, username, or install location appears in
  shipped code, config defaults, or docs (NFR-13).
- **Accessibility.** The 027 remediation baseline is preserved
  (skip-link, visually-hidden heading, `role="status"`/`role="alert"`
  slots, dedicated error slots) and extended by FR-21/FR-22. Status
  is never colour-only (WCAG 1.4.1). Targets: the gaps listed in
  §2 US-8, verified at 1440×900 and 390×844.
- **Reliability.** Every fetch keeps a catch path; error slots keep
  reserved height; an unreachable server and an empty result are
  distinguishable states. Destructive actions confirm first (FR-6);
  in-flight actions cannot double-fire (FR-19).
- **Compliance.** No new data leaves the environment; no new external
  dependency is introduced by the UI itself. Legal/brand decisions
  stay in the gate channel — none are implied by this SRS.
- **Usability.** Progressive disclosure: one primary job per view.
  Empty states always say what happened and offer a next action
  (FR-11). Mobile is a first-class viewport, not a squeezed desktop
  (FR-22).

## 6. Success criteria

- All 45 ACs pass; the existing web UI/a11y/tenant test baseline
  (45 tests) stays green, plus `tests/integration/test_portability.py`
  (standing guard).
- Playwright evidence at 1440×900 **and** 390×844 for: admin and
  reader, Search first, Tenants, Schedules, Run history, Chat with
  citations.
- Zero duplicate endpoint fetches per view entry; `grep` shows no
  `rows[0]`-only audit rendering and no tenants/schedules gap in the
  UI.
- No regression to the 027 a11y fixes; no new external dependency;
  no host path in shipped code.

## 7. Data / entities (conceptual only — no schema)

- **Tenant** — a named, suspendable unit of tenancy; has a state
  (active / suspended) and is the scope for users, data, and history
  filtering. Managed via the existing tenant operations (FR-4–FR-6).
- **Schedule** — a recurring ingest instruction owned by a user (or
  visible to an admin); has a timing/cadence, a state, and a next-run
  time. The same schedules are seen through the MCP tools (FR-7).
- **Run** — one recorded ingest execution; has a time, a status, a
  trigger, who scheduled it, and per-source counts (FR-10/FR-11).
- **Search result** — a hit with a score, source, source URL, and
  chunk identity; may be direct or graph-expanded (FR-12–FR-14).
- **Chat exchange** — a question and its answer, with the sources
  the answer drew on; exchanges form a conversation within a session
  (FR-15/FR-16).
- **Account / session** — an authenticated user with a role
  (admin / non-admin) and a current tenant scope; a 401 ends the
  session's view (FR-20).

No schema, column, or migration is specified here — those are Phase B
only if the backend needs them.

## 8. Interfaces (requirement level only)

- **Tenant operations** (existing): list, create, suspend, delete —
  admin only; the UI consumes them as the server returns them.
- **Schedule operations** (existing, MCP today): list, create,
  update, delete, run; next-run time is part of the list. The UI
  must reach the same schedules; whether Phase B exposes them over a
  web route or reuses the schedule tools is a Phase B decision.
- **Run history** (existing): `GET /api/audit/recent` — runs with
  per-source counts, admin-gated, optional tenant filter, window
  control. The UI renders all returned runs.
- **Search** (existing): query, limit, admin tenant scoping; this SRS
  adds a source filter at requirement level — Phase B decides
  whether it rides the existing call or a new parameter.
- **Chat** (existing): question in; answer plus sources out. The UI
  renders both.
- **Config surfaces** (existing): services and channels, write-only
  credentials; only their labelling/conditional rendering changes
  (FR-18).
- **Session** (existing): sign-in / sign-up / sign-out; a 401 from
  any call returns to sign-in.

## 9. Scope: in / explicitly out

**In:** task-based navigation and role visibility (FR-1–FR-3);
Tenants, Schedules, and full Run history surfaces (FR-4–FR-11);
search filters, counts, linked sources (FR-12–FR-14); chat
citations and in-session conversation (FR-15–FR-17); form labelling,
busy discipline, auth flow, 401 handling (FR-18–FR-20); skip link,
focus rings, colour-independent status, mobile stacking (FR-21–FR-22).

**Explicitly out:** new framework or build step; new backend storage
or schema unless Phase B proves one is needed; Keycloak UI (EYWA-425);
schedule templates across tenants; conversation persistence across
sign-out; password reset / email verification; search ranking or
highlighting changes; ingest queue/cancel controls beyond the
in-flight feedback of FR-19 (flagged as an open question, §11);
page titles / favicon polish (P2 in the review — Phase B may take
them, they carry no FR here).

## 10. Constraints and assumptions

**Constraints (fixed by the sources, not choices):**

- Single-file, dependency-free UI served by `digital_twins/web/app.py`;
  no framework, no build step, no external dependencies.
- Existing APIs and contracts are preserved; backend behaviour
  (tenant scoping, audit shape, chat answer+sources, schedule tools)
  is unchanged by this SRS.
- The 027 a11y remediation (skip-link, hidden heading, status/alert
  slots, dedicated error slots) must not regress.
- 025 multi-tenant is shipped in 1.0.0 (DB `user_version=6`); tenant
  operations already exist server-side.
- No host path, username, or install location in shipped code,
  config defaults, or docs (NFR-13 / BR-11).

**Assumptions (Phase B verifies; flagged if wrong):**

- The schedule tools' contract carries enough (timing, state,
  next-run) for FR-7–FR-9 without a backend change.
- Search results carry source, source URL, and a graph-expanded
  signal sufficient for FR-12–FR-14 (the current handler returns
  score/source_url/source/chunk_index; the expansion signal is the
  one Phase B must confirm).
- Chat sources carry enough identity (source, link where available)
  for FR-15.
- Ingest runs report enough state (running / done / failed, plus
  per-source outcome when available) for FR-19's busy discipline; if
  ingest is purely synchronous, Phase B keeps the busy state and
  drops the queued state rather than inventing a queue.

## 11. Diagrams (WHAT level only)

### Diagram 1 — Actor / task map: who sees which task

```mermaid title="EYWA-429 actor and task map (FR-1, FR-2)"
flowchart LR
    Reader["KB reader (non-admin)"] --> Search["Search"]
    Reader --> Ingest["Ingest and Runs"]
    Reader --> Chat["Chat"]
    Admin["Admin"] --> Search
    Admin --> Ingest
    Admin --> Chat
    Admin --> AdminTab["Admin: Tenants, Schedules, Services, Channels, Accounts"]
    AdminTab -->|"existing APIs"| Backend["Web API + schedule tools"]
    Search -->|"filter, count, links"| Backend
    Ingest -->|"runs, history"| Backend
    Chat -->|"answer + sources"| Backend
```

Covers FR-1, FR-2; AC-1.1, AC-1.2, AC-2.1.

### Diagram 2 — Signed-in lifecycle: sign-in, task entry, 401

```mermaid title="EYWA-429 session lifecycle (FR-20, FR-3)"
stateDiagram-v2
    [*] --> SignIn: auth view, sign-in primary
    SignIn --> SignedIn: sign-in or sign-up (toggle)
    SignedIn --> TaskView: enter task (load only that task's data)
    TaskView --> TaskView: switch task (lazy, no duplicate fetches)
    TaskView --> SignIn: 401 from any action
    SignedIn --> [*]: sign out
```

Covers FR-3, FR-20; AC-3.1, AC-3.2, AC-20.1, AC-20.2.

### Diagram 3 — Search result lifecycle (WHAT)

```mermaid title="EYWA-429 search result states (FR-12, FR-13, FR-14)"
flowchart LR
    Query["Query + source filter (admin: + tenant)"] --> Search["Search"]
    Search --> Counted["Results with count + size control"]
    Counted --> Direct["Direct result: linked source URL"]
    Counted --> Expanded["Graph-expanded result: flagged"]
    Search --> Empty["Empty state: no results, next action"]
    Search --> Error["Error state: server unreachable"]
```

Covers FR-12, FR-13, FR-14; AC-12.1, AC-13.1, AC-14.1, AC-14.2.

## Open questions for Terry (only these — everything else is specified)

1. **Schedule presets (FR-9, Should):** approve the preset list in
   Phase B, or is free-form timing only acceptable? (Does not block
   Phase B — presets are Should.)
2. **Chat history across sign-out (US-6):** in-session only for now
   (recommended — no new storage), or persist conversations? If
   persist, that becomes a new data decision for Phase B.
3. **Ingest queue state:** does the UI need a queued/running queue
   view, or is busy-while-running (FR-19) enough? The scheduler loop
   tracks queue depth internally; the ingest run itself is
   synchronous today.
4. **Search source filter scope:** source filter for all readers, or
   admins only? (SRS specifies all readers; flag if that overreaches
   the intended audience.)
