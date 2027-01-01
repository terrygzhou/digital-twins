# Capability: frontend-ui

Behavior contract for the EYWA-429 frontend rework. Mirrors
`docs/sdlc/EYWA-429-srs.md` with identical US/FR/AC IDs. The UI is
the single-file, dependency-free surface served by
`digital_twins/web/app.py`; requirements name existing API operations
only — transport and layout mechanics are Phase B.

## ADDED Requirements

### Requirement: Task-based navigation, primary first (FR-1)
The signed-in UI SHALL present Search, Ingest & Runs, Chat, and
(admin only) Admin as distinct top-level tasks, with Search the first
presented task on desktop and on a 390×844 viewport. Search, Ingest,
and Audit SHALL no longer share one card. (US-1)

#### Scenario: Primary task first (AC-1.1, AC-1.2)
- **WHEN** a non-admin signs in at 390×844
- **THEN** Search is the first content presented, Admin is absent,
  and Search / Ingest / Audit are separate sections

### Requirement: Role-scoped visibility (FR-2)
Non-admins SHALL see only Search, Ingest & Runs, and Chat; Admin and
its panels SHALL not be reachable by a non-admin. (US-1)

#### Scenario: Non-admin has no Admin entry (AC-2.1)
- **WHEN** a non-admin looks at the navigation
- **THEN** there is no Admin entry and no Admin panel is reachable

#### Scenario: Gate is server-side too (AC-2.2)
- **WHEN** a non-admin calls an Admin operation directly
- **THEN** it returns forbidden, not data

### Requirement: Load on demand, never twice (FR-3)
Entering a task SHALL load only that task's data; Admin data SHALL
load lazily on first Admin entry, and no endpoint SHALL be fetched
twice for one view entry. (US-1)

#### Scenario: Lazy, deduplicated loading (AC-3.1, AC-3.2)
- **WHEN** an admin opens Admin for the first time after Search
- **THEN** Admin data loads on demand and no endpoint is fetched
  twice (the duplicate `/api/config/channels` fetch is gone)

### Requirement: Tenant list with state (FR-4)
The UI SHALL list tenants from the existing `GET /api/tenants` with
each tenant's state (active / suspended), distinguished in text as
well as styling. (US-2)

#### Scenario: List shows state (AC-4.1)
- **WHEN** an admin opens the Tenants surface
- **THEN** every tenant is listed with its state, suspended tenants
  distinct from active ones in text

#### Scenario: Tenants are admin-only (AC-4.2)
- **WHEN** a non-admin signs in
- **THEN** the Tenants surface is not present

### Requirement: Create a tenant (FR-5)
An admin SHALL create a tenant from the UI (existing
`POST /api/tenants`); the new tenant appears without a page reload
and a server error shows inline. (US-2)

#### Scenario: Create appears without reload (AC-5.1, AC-5.2)
- **WHEN** an admin creates a tenant, then submits a rejected one
- **THEN** the new tenant appears in the list and the rejected one
  shows the server error inline

### Requirement: Suspend and delete a tenant (FR-6)
An admin SHALL suspend and delete a tenant from the UI (existing
`POST /api/tenants/suspend` / `POST /api/tenants/delete`); delete
SHALL require an explicit confirmation. (US-2)

#### Scenario: Suspend and confirmed delete (AC-6.1, AC-6.2)
- **WHEN** an admin suspends a tenant, dismisses the delete
  confirmation, then confirms it
- **THEN** the list updates without a reload, the suspended tenant's
  users are refused on next access, and only the confirmed delete
  removes the tenant

### Requirement: Schedule list with next run (FR-7)
The UI SHALL list schedules with owner scope, state, and next-run
time, agreeing with the existing MCP schedule tools; non-admins see
only their own. (US-3)

#### Scenario: List shows next run, owner-scoped (AC-7.1, AC-7.2)
- **WHEN** a caller opens the Schedules surface
- **THEN** each schedule shows owner scope, state, and next-run
  time, and a non-admin sees only their own

### Requirement: Create, update, delete, run now (FR-8)
A caller with schedule permission SHALL create, update, delete, and
run a schedule from the UI; each change takes effect without a page
reload, a run appears in Run history, and invalid timing is reported
inline before saving. (US-3)

#### Scenario: Full schedule lifecycle (AC-8.1, AC-8.2)
- **WHEN** a caller creates a schedule, runs it, changes its timing,
  and deletes it
- **THEN** each change takes effect without a reload, the run appears
  in Run history, and invalid timing is reported inline

### Requirement: Cadence presets (FR-9)
Schedule creation SHALL offer common cadences as presets alongside
free-form timing entry; selecting a preset SHALL fill a valid timing
value. (US-3, Should)

#### Scenario: Preset fills valid timing (AC-9.1, AC-9.2)
- **WHEN** a caller picks a cadence preset in the create form
- **THEN** a valid timing value is filled and passes validation

### Requirement: Full run history, newest first (FR-10)
The UI SHALL render every run in the window returned by
`GET /api/audit/recent`, newest first, with status, trigger, and
time — not only the first row. The window size SHALL be controllable
without re-entering the view. (US-4)

#### Scenario: History lists all runs (AC-10.1, AC-10.2)
- **WHEN** audit history contains more than one run
- **THEN** every run in the requested window is listed newest-first
  with status, trigger, and time, and the window size can change
  without leaving the view

### Requirement: Per-source counts and tenant filter (FR-11)
History SHALL show each run's per-source counts; an admin SHALL be
able to filter history by tenant. An empty history SHALL offer a way
to trigger ingest. (US-4)

#### Scenario: Counts and tenant filter (AC-11.1, AC-11.2)
- **WHEN** an admin filters history by tenant and inspects a run
- **THEN** only that tenant's runs show and per-source counts are
  visible; with no runs, the empty state offers triggering ingest

### Requirement: Source filter; admin tenant filter (FR-12)
Search SHALL accept a source filter; admins SHALL additionally be
able to filter by tenant. Non-admins SHALL NOT widen their scope with
a tenant filter. (US-5)

#### Scenario: Filters narrow results (AC-12.1, AC-12.2)
- **WHEN** a reader searches with a source filter and an admin adds
  a tenant filter
- **THEN** only matching results return, and a non-admin's tenant
  filter cannot widen their scope

### Requirement: Result count and result-set control (FR-13)
Search results SHALL show a result count, and the caller SHALL be
able to request more or fewer results without retyping the query.
(US-5)

#### Scenario: Count and size control (AC-13.1, AC-13.2)
- **WHEN** a search returns results
- **THEN** the count is shown and more/fewer results can be
  requested without retyping the query

### Requirement: Linked sources, expansion flagged (FR-14)
Result source URLs SHALL be clickable links; results that came from
graph expansion SHALL be identified as graph-expanded. (US-5)

#### Scenario: Links and expansion flag (AC-14.1, AC-14.2)
- **WHEN** results include a source URL and graph-expanded items
- **THEN** source URLs are clickable links and graph-expanded
  results are identified as such

### Requirement: Citations shown (FR-15)
Chat answers SHALL display the sources returned with the answer,
each identifiable by source and link where available. (US-6, Should)

#### Scenario: Answer displays its sources (AC-15.1, AC-15.2)
- **WHEN** the backend returns an answer with sources
- **THEN** the sources are displayed with the answer, each
  identifiable even without a link

### Requirement: Visible conversation within the session (FR-16)
Within a signed-in session the UI SHALL keep prior questions and
answers visible in order, and follow-up questions SHALL be answered
in that conversation's context. (US-6, Should)

#### Scenario: Conversation persists in session (AC-16.1, AC-16.2)
- **WHEN** a user asks a follow-up after one or more questions
- **THEN** prior exchanges remain visible in order and the follow-up
  is answered in context

### Requirement: Honest unconfigured state (FR-17)
When chat generation is unconfigured, the UI SHALL show the
backend's remediation guidance; when configured, no stale "not
implemented" hint SHALL appear. (US-6)

#### Scenario: Unconfigured vs configured (AC-17.1, AC-17.2)
- **WHEN** the user asks a question with generation unconfigured,
  then configured
- **THEN** the remediation guidance shows first, and no stale
  "not implemented" hint appears second

### Requirement: Visible labels, conditional fields (FR-18)
Every services/channels form field SHALL have a visible label (not
only `aria-label` / placeholder). Account fields (email, imap host)
SHALL render only for sources that use them. (US-7)

#### Scenario: Labels and conditional fields (AC-18.1, AC-18.2)
- **WHEN** an admin edits a service or channel at 390×844
- **THEN** every field shows a visible label and account fields
  appear only for sources that use them

### Requirement: Busy / single-submit discipline (FR-19)
While a save, probe, ingest, or search is in flight, its action SHALL
show a busy state and SHALL not fire a second request on repeat
activation; the action SHALL re-enable when it settles. (US-7)

#### Scenario: No double submits (AC-19.1, AC-19.2)
- **WHEN** Save is activated twice in flight
- **THEN** exactly one request goes out and the action shows busy
  until it settles; search, probe, and ingest behave the same

### Requirement: Auth flow and 401 handling (FR-20)
Sign-in SHALL be the primary auth view; sign-up SHALL be reached by
an explicit toggle. Sign-up SHALL show a password-length hint,
validate inline before submit, and offer show/hide password. Any 401
from any API action SHALL return the user to sign-in. (US-7)

#### Scenario: Auth flow and 401 (AC-20.1, AC-20.2, AC-20.3)
- **WHEN** a first-time visitor opens the auth view, then a signed-in
  user's token expires and they act
- **THEN** sign-up is behind a toggle with hint, inline validation,
  and show/hide password, and the 401 returns them to sign-in with
  the email/role indicator intact while signed in

### Requirement: Skip link and focus ring everywhere (FR-21)
The skip link SHALL land on a stable main landmark present in both
auth and signed-in views. `:focus-visible` SHALL show a visible focus
ring on buttons and links as well as inputs/selects. (US-8)

#### Scenario: Keyboard reach (AC-21.1, AC-21.2)
- **WHEN** a keyboard user tabs from the top of the signed-in view
- **THEN** the skip link lands on the main landmark and every button
  and link shows a visible focus ring

### Requirement: Colour-independent status; mobile stacking (FR-22)
Status SHALL be conveyed in text (and icon where used) in addition
to colour. On a 390×844 viewport the primary task SHALL be first and
forms SHALL stack one field per line. (US-8)

#### Scenario: Text status and mobile stacking (AC-22.1, AC-22.2)
- **WHEN** a probe fails at 390×844
- **THEN** the state reads in text without colour and forms stack
  one field per line, primary task first
