# EYWA-429 — Test cases (Phase B)

**Change:** `eywa-429-frontend-ui` · **Source:** approved SRS (`docs/sdlc/EYWA-429-srs.md`) + `design.md`.
**Gate:** every US and every acceptance scenario has ≥1 TC; every TC cites a US and an AC; tasks in `tasks.md` cite TC IDs. `Status` is set only from an actual run.

## US-1 — Navigate by task, primary job first

## TC-US1-01: Primary task first on desktop and mobile

**User story:** US-1

**Traces to:** FR-1 (US-1), AC-1.1, AC-1.2

**Type:** e2e

**Priority:** Must

**Preconditions:** A non-admin account and an admin account exist; test server running with the built UI.

**Steps (Given / When / Then):**

1. Given a signed-in non-admin user on a 390×844 viewport
2. When the signed-in view loads
3. Then Search is the first content presented; the navigation shows Search, Ingest & Runs, and Chat only, with no Admin entry and no admin/overview panel preceding Search

**Expected result:** Search first; exactly three tabs for a non-admin; Search, Ingest, and Audit are separate sections.

**Evidence:** `tests/e2e/test_tabs.py` — `non-admin sees search first at mobile viewport`; plus the admin variant `admin sees four tabs, search first`.

**Status:** Not run

## TC-US1-02: Admin-only surfaces hidden from non-admins

**User story:** US-1

**Traces to:** FR-2 (US-1), AC-2.1, AC-2.2

**Type:** integration

**Priority:** Must

**Preconditions:** Non-admin and admin accounts exist; migrated state DB.

**Steps (Given / When / Then):**

1. Given a signed-in non-admin user
2. When they look at the navigation and call an Admin operation (e.g. `GET /api/tenants`) directly
3. Then there is no Admin entry and no Admin panel is reachable; the operation returns 403, not data

**Expected result:** Admin entry absent and unreachable; server gate returns forbidden.

**Evidence:** `tests/unit/test_web_tenant.py` — `test_tenant_list_reader_gets_403` (existing); `tests/integration/test_web_tabs.py` — `non_admin_has_no_admin_tab`.

**Status:** Not run

## TC-US1-03: Switching tasks loads only that task's data

**User story:** US-1

**Traces to:** FR-3 (US-1), AC-3.1

**Type:** integration

**Priority:** Must

**Preconditions:** Admin signed in; request interception (Playwright route counting or handler fixtures) available.

**Steps (Given / When / Then):**

1. Given a signed-in admin on the Search task
2. When they open Admin for the first time
3. Then Admin data is loaded on demand (tenants/services/channels/accounts), and Search entry fetched no Admin-only endpoints

**Expected result:** Lazy load on first Admin entry; no Admin-only endpoint fetched from Search.

**Evidence:** `tests/e2e/test_tabs.py` — `admin entry loads admin data once, search entry loads none`.

**Status:** Not run

## TC-US1-04: No endpoint fetched twice per view entry

**User story:** US-1

**Traces to:** FR-3 (US-1), AC-3.2

**Type:** integration

**Priority:** Must

**Preconditions:** Admin signed in; request counting enabled.

**Steps (Given / When / Then):**

1. Given a signed-in admin entering Admin
2. When the view loads
3. Then each endpoint is fetched exactly once — in particular `/api/config/channels` once

**Expected result:** Zero duplicate endpoint fetches per view entry.

**Evidence:** `tests/e2e/test_tabs.py` — `no duplicate fetches per view entry`; `grep` guard: one `loadChannels()` call site in `index.html`.

**Status:** Not run

## US-2 — Admin manages tenants in the UI

## TC-US2-01: Tenant list shows current state

**User story:** US-2

**Traces to:** FR-4 (US-2), AC-4.1, AC-4.2

**Type:** integration

**Priority:** Must

**Preconditions:** Tenants exist in active, suspended, and deleted states (seeded via `tenant_service`).

**Steps (Given / When / Then):**

1. Given tenants with mixed active/suspended/deleted states
2. When an admin opens the Tenants surface
3. Then every tenant is listed with its state in text (suspended distinct from active, deleted shown as deleted); a non-admin does not see the Tenants surface

**Expected result:** All tenants listed with textual state; non-admin has no Tenants surface.

**Evidence:** `tests/unit/test_web_tenant.py` — `test_tenant_list_admin_sees_all_tenants` (existing, extended for `deleted` rows); Playwright `tenants list shows states`.

**Status:** Not run

## TC-US2-02: Create then suspend then delete

**User story:** US-2

**Traces to:** FR-5 (US-2), FR-6 (US-2), AC-5.1, AC-5.2, AC-6.1

**Type:** e2e

**Priority:** Must

**Preconditions:** Admin signed in; a tenant with a user account exists for the suspend check.

**Steps (Given / When / Then):**

1. Given an admin on the Tenants surface
2. When they create a tenant, suspend it, then delete it (confirming the deletion)
3. Then each step is reflected in the list without a page reload, a rejected create shows the server error inline and adds nothing, and a suspended tenant's user is refused on next access

**Expected result:** Create/suspend/delete reflected without reload; inline error on bad create; suspended user refused.

**Evidence:** `tests/e2e/test_tenants.py` — `create suspend delete flow`; backend: `tests/unit/test_web_tenant.py` — `test_tenant_create_admin`, `test_tenant_suspend_admin`, `test_tenant_delete_admin` (existing).

**Status:** Not run

## TC-US2-03: Destructive actions are confirmed

**User story:** US-2

**Traces to:** FR-6 (US-2), AC-6.2

**Type:** e2e

**Priority:** Must

**Preconditions:** Admin signed in; at least one deletable (non-install) tenant exists.

**Steps (Given / When / Then):**

1. Given an admin about to delete a tenant
2. When they activate delete and dismiss the confirmation
3. Then nothing is deleted; confirming deletes the tenant (with soft-delete wording in the confirm)

**Expected result:** Dismiss = no change; confirm = tenant deleted and listed as `deleted`.

**Evidence:** `tests/e2e/test_tenants.py` — `delete confirmation dismiss and confirm`.

**Status:** Not run

## TC-US2-04: Delete confirm explains soft delete

**User story:** US-2

**Traces to:** FR-6 (US-2), AC-6.2

**Type:** inspection

**Priority:** Must

**Preconditions:** Tenants panel rendered.

**Steps (Given / When / Then):**

1. Given an admin opening the delete confirmation
2. When they read the confirm text
3. Then it says the record is kept for audit and the data store is dropped separately (not "data gone")

**Expected result:** Confirm wording matches the soft-delete behaviour (`status='deleted'`, store drop is separate).

**Evidence:** Inspection record in the verify comment; source: `index.html` delete-confirm text.

**Status:** Not run

## US-3 — User manages schedules in the UI

## TC-US3-01: Schedule list shows next run, owner-scoped

**User story:** US-3

**Traces to:** FR-7 (US-3), AC-7.1, AC-7.2

**Type:** integration

**Priority:** Must

**Preconditions:** Schedules seeded for two owners via `scheduler.schedules.create_schedule`; migrated DB.

**Steps (Given / When / Then):**

1. Given schedules exist for the caller and for another owner
2. When they open `GET /api/schedules` (and the Schedules surface)
3. Then each schedule shows owner scope, state (Enabled/Disabled text), and `next_fire_at`; a non-admin sees only their own, and the list matches `list_schedules` / the MCP schedule tools

**Expected result:** Owner-scoped list with state text and next-run time; matches the MCP view.

**Evidence:** `tests/unit/test_web_schedules.py` — `test_list_owner_scoped`, `test_list_admin_sees_all`, `test_list_matches_mcp_helpers`.

**Status:** Not run

## TC-US3-02: Create, run, update, delete a schedule

**User story:** US-3

**Traces to:** FR-8 (US-3), AC-8.1

**Type:** e2e

**Priority:** Must

**Preconditions:** Caller with schedule permission; an enabled source; pipeline stubbed as in MCP run tests.

**Steps (Given / When / Then):**

1. Given a caller on the Schedules surface
2. When they create a schedule, run it now, change its timing, and delete it
3. Then each change takes effect without a page reload and the run appears in Run history

**Expected result:** CRUD + run-now all without reload; run visible in `GET /api/audit/recent`.

**Evidence:** `tests/e2e/test_schedules.py` — `create run update delete flow`; backend: `tests/unit/test_web_schedules.py` — `test_create_run_update_delete`.

**Status:** Not run

## TC-US3-03: Invalid timing reported inline before saving

**User story:** US-3

**Traces to:** FR-8 (US-3), AC-8.2

**Type:** integration

**Priority:** Must

**Preconditions:** Schedules surface open.

**Steps (Given / When / Then):**

1. Given a caller creating a schedule
2. When they enter invalid timing (e.g. `every-N-hours` with param 0, or fire_time `25:00`)
3. Then an inline error appears before anything is saved and no schedule is created/changed

**Expected result:** Inline validation error; schedule list unchanged.

**Evidence:** `tests/e2e/test_schedules.py` — `invalid timing inline`; backend: `tests/unit/test_web_schedules.py` — `test_create_invalid_param`, `test_create_invalid_fire_time`.

**Status:** Not run

## TC-US3-04: Presets offered and fill a valid timing

**User story:** US-3

**Traces to:** FR-9 (US-3), AC-9.1, AC-9.2

**Type:** integration

**Priority:** Should

**Preconditions:** `GET /api/schedules/presets` available.

**Steps (Given / When / Then):**

1. Given a caller opening the create form
2. When they open the preset select and pick a preset (e.g. `daily`, then `every-N-hours`)
3. Then the five canonical presets are offered, and selecting one fills a valid timing value (default `03:00` for time-anchored presets; `param` field focused for `every-N-hours`) that passes validation

**Expected result:** Preset list = `preset_values()` order; filled values validate.

**Evidence:** `tests/unit/test_web_schedules.py` — `test_presets_endpoint`; `tests/e2e/test_schedules.py` — `preset fills valid timing`.

**Status:** Not run

## US-4 — See the full run history, not just the last run

## TC-US4-01: History lists all runs, newest first

**User story:** US-4

**Traces to:** FR-10 (US-4), AC-10.1

**Type:** integration

**Priority:** Must

**Preconditions:** More than one `audit_runs` row seeded (mixed statuses, newest-first ordering).

**Steps (Given / When / Then):**

1. Given audit history contains more than one run
2. When an admin opens Run history
3. Then every run in the requested window is listed newest-first with status, trigger, and time — not only the most recent

**Expected result:** Full window rendered, newest first (no `rows[0]`-only rendering).

**Evidence:** `tests/unit/test_web_app_audit.py` — `test_audit_recent_admin_sees_all` (existing); `tests/integration/test_web_audit_ui.py` — `renders all runs newest first`.

**Status:** Not run

## TC-US4-02: Per-source counts and tenant filter

**User story:** US-4

**Traces to:** FR-11 (US-4), AC-11.1, AC-11.2

**Type:** integration

**Priority:** Must

**Preconditions:** Runs recorded per source across two tenants.

**Steps (Given / When / Then):**

1. Given runs recorded per source and across tenants
2. When an admin filters history by tenant and inspects a run
3. Then only that tenant's runs show, and each run's per-source counts are visible

**Expected result:** Tenant filter narrows; per-source counts shown per run.

**Evidence:** `tests/unit/test_web_tenant.py` — `test_audit_recent_tenant_scoped` (existing); `tests/integration/test_web_audit_ui.py` — `tenant filter and per-source counts`.

**Status:** Not run

## TC-US4-03: Empty history says so and points somewhere useful

**User story:** US-4

**Traces to:** FR-11 (US-4), AC-11.2

**Type:** e2e

**Priority:** Must

**Preconditions:** No `audit_runs` rows.

**Steps (Given / When / Then):**

1. Given no runs have been recorded yet
2. When an admin opens Run history
3. Then an empty state explains there are no runs and offers a way to trigger ingest

**Expected result:** Empty state with a working Trigger ingest action.

**Evidence:** `tests/e2e/test_run_history.py` — `empty history offers trigger ingest`.

**Status:** Not run

## TC-US4-04: Limit control without leaving the view

**User story:** US-4

**Traces to:** FR-10 (US-4), AC-10.2

**Type:** integration

**Priority:** Must

**Preconditions:** More than 10 `audit_runs` rows seeded.

**Steps (Given / When / Then):**

1. Given an admin on Run history
2. When they change the limit control (10 → 25, then → 1)
3. Then the list re-fetches with the new `limit` without leaving the view

**Expected result:** Window size controllable in-view.

**Evidence:** `tests/integration/test_web_audit_ui.py` — `limit control refetches`; `tests/e2e/test_run_history.py` — `test_limit_control_refetches_in_view`.

**Status:** Not run

## US-5 — Search with filters, counts, and linked sources

## TC-US5-01: Source (and admin tenant) filter narrows results

**User story:** US-5

**Traces to:** FR-12 (US-5), AC-12.1, AC-12.2

**Type:** integration

**Priority:** Must

**Preconditions:** Indexed content from several sources; Qdrant client stubbed, capturing `query_points` filter.

**Steps (Given / When / Then):**

1. Given indexed content from several sources
2. When a reader searches with a `source` filter (an admin adding a tenant filter)
3. Then only matching results return (filter applied server-side, before `limit`); a non-admin's tenant filter cannot widen their scope

**Expected result:** Only the source's results; captured filter contains `source` + `meta.owner_tag` conditions.

**Evidence:** `tests/unit/test_web_app_kb.py` — `test_search_source_filter`, `test_search_source_filter_before_limit`.

**Status:** Not run

## TC-US5-02: Result count and result-set control are shown

**User story:** US-5

**Traces to:** FR-13 (US-5), AC-13.1, AC-13.2

**Type:** e2e

**Priority:** Must

**Preconditions:** Search returns results.

**Steps (Given / When / Then):**

1. Given a search returns results
2. When the results render and the caller requests more/fewer results
3. Then the count is shown and the request re-runs without retyping the query

**Expected result:** Count displayed; limit change preserves query + filters.

**Evidence:** `tests/e2e/test_search.py` — `count and limit control preserve query`.

**Status:** Not run

## TC-US5-03: Sources are links and expansion is flagged

**User story:** US-5

**Traces to:** FR-14 (US-5), AC-14.1, AC-14.2

**Type:** integration

**Priority:** Must

**Preconditions:** Results include a `source_url` and a row with `related` siblings (`{item_id, content_hash}`).

**Steps (Given / When / Then):**

1. Given results with a source URL and graph-expanded items
2. When the results render
3. Then source URLs are clickable links, and graph-expanded entries are identified with a "Graph-expanded" label, distinct from direct results

**Expected result:** Links clickable; `related` entries flagged `data-expanded="true"` with the label.

**Evidence:** `tests/integration/test_web_search_ui.py` — `links and graph-expanded flags`; Playwright `search results flag expansion`.

**Status:** Not run

## TC-US5-04: Source filter works for all readers, not just admins

**User story:** US-5

**Traces to:** FR-12 (US-5), AC-12.1

**Type:** e2e

**Priority:** Must

**Preconditions:** Non-admin reader signed in.

**Steps (Given / When / Then):**

1. Given a signed-in non-admin reader
2. When they search with a source filter
3. Then only that source's results return, with no tenant filter offered

**Expected result:** Source filter available to all readers; tenant filter admin-only.

**Evidence:** `tests/e2e/test_search.py` — `reader source filter, no tenant filter`.

**Status:** Not run

## US-6 — Chat with citations and a visible conversation

## TC-US6-01: Answer shows its sources

**User story:** US-6

**Traces to:** FR-15 (US-6), AC-15.1, AC-15.2

**Type:** integration

**Priority:** Should

**Preconditions:** LLM stub returns an answer with `sources` (one with `source_url`, one without).

**Steps (Given / When / Then):**

1. Given the backend returns an answer with sources
2. When the answer renders
3. Then the sources are displayed with the answer, each identifiable (source / link where available); a source with no link still identifies itself rather than vanishing

**Expected result:** Citations rendered under the answer; no-link source still named.

**Evidence:** `tests/unit/test_web_app_chat.py` — `test_chat_returns_sources` (existing); `tests/integration/test_web_chat_ui.py` — `citations render, no-link source named`.

**Status:** Not run

## TC-US6-02: Conversation persists within the session

**User story:** US-6

**Traces to:** FR-16 (US-6), AC-16.1, AC-16.2

**Type:** e2e

**Priority:** Should

**Preconditions:** LLM stub captures the prompt; a grounded fixture answers the first question.

**Steps (Given / When / Then):**

1. Given a user has asked one question in a session
2. When they ask a follow-up
3. Then prior questions and answers remain visible in order, and the follow-up prompt sent to the LLM contains the prior exchange (answered in context)

**Expected result:** Transcript visible in order; captured prompt includes "Prior conversation:" block.

**Evidence:** `tests/unit/test_web_app_chat.py` — `test_chat_history_in_prompt`; `tests/e2e/test_chat.py` — `test_chat_followup_keeps_transcript_and_context`.

**Status:** Not run

## TC-US6-03: Unconfigured chat explains itself once

**User story:** US-6

**Traces to:** FR-17 (US-6), AC-17.1, AC-17.2

**Type:** integration

**Priority:** Must

**Preconditions:** `llm.endpoint` / `llm.model` unset (501 path), then set (configured path).

**Steps (Given / When / Then):**

1. Given chat generation is not configured
2. When the user asks a question
3. Then the backend's remediation guidance is shown; with generation configured, no stale "not implemented" hint appears

**Expected result:** Remediation shown when unconfigured; no stale hint when configured.

**Evidence:** `tests/unit/test_web_app_chat.py` — `test_chat_not_implemented` (existing); `tests/integration/test_web_chat_ui.py` — `remediation and no stale hint`.

**Status:** Not run

## TC-US6-04: History is in-session only

**User story:** US-6

**Traces to:** FR-16 (US-6), AC-16.1

**Type:** integration

**Priority:** Should

**Preconditions:** A conversation exists in the current session.

**Steps (Given / When / Then):**

1. Given a user with prior exchanges in a session
2. When they sign out and sign back in
3. Then the transcript is empty — no conversation history persisted across sign-out

**Expected result:** Transcript cleared on sign-out; no storage.

**Evidence:** `tests/e2e/test_chat.py` — `transcript cleared on sign out`.

**Status:** Not run

## US-7 — Forms and session that behave predictably

## TC-US7-01: Visible labels, conditional account fields

**User story:** US-7

**Traces to:** FR-18 (US-7), AC-18.1, AC-18.2

**Type:** e2e

**Priority:** Must

**Preconditions:** Admin editing services/channels at 390×844 and 1440×900.

**Steps (Given / When / Then):**

1. Given an admin edits a service or channel
2. When the form renders on a narrow viewport
3. Then every field has a visible label, and account fields (email / imap host) appear only for sources that use them

**Expected result:** Visible labels everywhere; account fields conditional on source type.

**Evidence:** `tests/e2e/test_forms.py` — `visible labels at mobile and desktop`; `tests/integration/test_web_a11y_remediation.py` — label assertions (existing pattern).

**Status:** Not run

## TC-US7-02: In-flight actions cannot be doubled

**User story:** US-7

**Traces to:** FR-19 (US-7), AC-19.1, AC-19.2

**Type:** integration

**Priority:** Must

**Preconditions:** A save/probe/ingest/search action with a delayed response.

**Steps (Given / When / Then):**

1. Given a save is in flight
2. When the user activates the same action again
3. Then exactly one request goes out and the action shows a busy state until it settles; search, probe, and ingest behave the same and re-enable on success and on error

**Expected result:** One request; busy state until settle; re-enabled on success and error.

**Evidence:** `tests/e2e/test_forms.py` — `double activate sends one request`; `tests/integration/test_web_tabs.py` — `busy guard disables action`.

**Status:** Not run

## TC-US7-03: Auth is a flow, not two side-by-side cards

**User story:** US-7

**Traces to:** FR-20 (US-7), AC-20.1, AC-20.2, AC-20.3

**Type:** e2e

**Priority:** Must

**Preconditions:** First-time visitor; an expiring session token.

**Steps (Given / When / Then):**

1. Given a first-time visitor opening the auth view
2. When they use the sign-up toggle and submit a short password, then sign in and let the token expire, then act
3. Then sign-in is primary, sign-up is behind the toggle with a password-length hint, inline validation, and show/hide; the short password does not submit; the expired session returns to sign-in (not a generic error); the signed-in indicator shows email and role while signed in

**Expected result:** Toggle flow, hint, inline validation, show/hide, central 401 → sign-in, indicator visible.

**Evidence:** `tests/e2e/test_auth.py` — `signup toggle, validation, 401 returns to sign in`; `tests/unit/test_web_app_auth.py` (existing).

**Status:** Not run

## TC-US7-04: Credential values stay write-only

**User story:** US-7

**Traces to:** FR-18 (US-7), AC-18.1

**Type:** integration

**Priority:** Must

**Preconditions:** Admin opens services/channels after setting credential values.

**Steps (Given / When / Then):**

1. Given credential values are set on services/channels
2. When the panels render
3. Then only `*_set` flags appear — no credential value reaches any surface

**Expected result:** Masked flags only; no values in DOM or responses.

**Evidence:** `tests/integration/test_web_config_credentials_ui.py` (existing pattern); `tests/unit/test_web_app.py` — `test_config_services_get_masks_credentials` (existing).

**Status:** Not run

## US-8 — Keyboard, screen-reader, and mobile parity

## TC-US8-01: Skip link and focus ring reach everything

**User story:** US-8

**Traces to:** FR-21 (US-8), AC-21.1, AC-21.2

**Type:** e2e

**Priority:** Must

**Preconditions:** Keyboard user on the signed-in view and on the auth view.

**Steps (Given / When / Then):**

1. Given a keyboard user pressing Tab from the top
2. When the skip link is activated and Tab continues through the view
3. Then the skip link lands on the `#main` landmark in both views, and every button and link shows a visible focus ring
4. When Arrow/Home/End keys are used on the tablist
5. Then arrows move and activate tabs, Home/End jump to first/last tab, roving `tabindex` keeps only the selected tab in Tab order, and each panel is labelled by its tab (`role="tabpanel"`, `aria-labelledby`)
6. When axe-core runs at 1440×900 and 390×844
7. Then text contrast is ≥ 4.5:1, non-text/focus-indicator contrast ≥ 3:1, and interactive targets are ≥ 24×24 px (≥ 44×44 px for tabs, show/hide-password, and row actions)

**Expected result:** Skip link lands on `#main` in auth and signed-in views; `:focus-visible` ring on buttons/links; APG tablist keyboard pattern; WCAG 2.2 AA contrast and target sizes.

**Evidence:** `tests/e2e/test_a11y.py` — `skip link and focus ring`, `test_tablist_arrow_keys_home_end_roving_tabindex`, `test_contrast_and_touch_targets`; `tests/integration/test_web_a11y_remediation.py` — `test_fr006_focus_visible_primary` (existing, extended to buttons/links).

**Status:** Not run

## TC-US8-02: Status is readable without colour

**User story:** US-8

**Traces to:** FR-22 (US-8), AC-22.1

**Type:** e2e

**Priority:** Must

**Preconditions:** A failed service probe, a suspended tenant, a disabled schedule rendered at 1440×900 and 390×844.

**Steps (Given / When / Then):**

1. Given a service probe fails or a schedule is suspended
2. When the status renders
3. Then the state is conveyed in text (and icon where used) in addition to colour

**Expected result:** Probe, dashboard, schedule, and tenant states all readable in text.

**Evidence:** `tests/e2e/test_a11y.py` — `test_status_text_not_colour_at_desktop_and_mobile` (1440×900 and 390×844); inspection record in the verify comment; source assertions in `tests/integration/test_web_a11y_remediation.py`.

**Status:** Not run

## TC-US8-03: Mobile shows the primary task first, forms one field per line

**User story:** US-8

**Traces to:** FR-22 (US-8), AC-22.2

**Type:** e2e

**Priority:** Must

**Preconditions:** Signed-in user on a 390×844 viewport.

**Steps (Given / When / Then):**

1. Given a signed-in user on a 390×844 viewport
2. When they open the UI and a form
3. Then the primary task is first and forms stack one field per line instead of wrapping multi-column grids unpredictably

**Expected result:** Search first; single-column stacked forms at 390px.

**Evidence:** `tests/e2e/test_a11y.py` — `mobile primary first, forms stack`.

**Status:** Not run
