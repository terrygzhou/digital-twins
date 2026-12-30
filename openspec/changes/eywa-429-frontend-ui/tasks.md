# EYWA-429 — Task plan (tasks.md)

**Phase:** B · **Change:** `eywa-429-frontend-ui` · **Source:** `design.md` (HLD/LLD) + approved SRS (`docs/sdlc/EYWA-429-srs.md`).
**Owner:** Chief Engineer (BUILD). Each task is one build/test cycle, independently verifiable, TDD-ready (test expectation + TC IDs). IDs, FR/AC, and TC IDs are identical to the SRS / `test-cases.md`. No task re-derives a requirement.

## T1 — Backend: schedule routes + presets

- **Title:** Add `GET /api/schedules/presets`, `GET/POST /api/schedules`, `POST /api/schedules/update|delete|run` to `digital_twins/web/app.py::_dispatch_rest`, reusing `scheduler.schedules` helpers, `can_access_schedule`, and `_kb_schedule_run_body` via `MCPContext`.
- **Done when:** non-admin lists only own schedules; admin lists all; create/update/delete return dispatch error codes (`invalid_preset`/`invalid_param`/`schedule_not_found`); run-now writes one pipeline audit row visible via `GET /api/audit/recent`.
- **Depends on:** none. **Test expectation:** new `tests/unit/test_web_schedules.py` (migrated DB + `build_web_app` harness) covering scope, error codes, run-now audit row. **TCs:** TC-US3-01, TC-US3-02, TC-US3-04.

## T2 — Backend: search `source` filter + chat `history`

- **Title:** `POST /api/kb/search` honours body `source` (Qdrant `must` on payload `source`, before `limit`, always `expand: true` from the client); `POST /api/kb/chat` accepts sanitised `history` (≤10, `user`/`assistant`, ≤4000 chars) prepended to the prompt.
- **Done when:** source filter narrows at the API (not client-side); a follow-up prompt captured by the LLM stub contains the prior exchange; malformed `history` entries are ignored, never an error; response shapes unchanged.
- **Depends on:** none. **Test expectation:** extend `tests/unit/test_web_app_kb.py` / `test_web_app_chat.py` (captured `query_points` filter; captured prompt). **TCs:** TC-US5-01, TC-US5-04, TC-US6-02, TC-US6-04.

## T3 — Frontend shell: tabs, lazy loaders, central `api()`

- **Title:** Restructure `index.html` to a single `<main id="main">` with hash-routed tabs (Search default; Admin rendered only for admins), per-entry lazy loaders with a loaded-set (one fetch per endpoint per entry), central `api()` wrapper (401 / `403 tenant_suspended` → sign-in) and `withBusy()` guard.
- **Done when:** non-admin sees Search/Ingest & Runs/Chat only, Search first at 1440×900 and 390×844; first Admin entry loads Admin data once; entering any view fetches each endpoint once (no duplicate `/api/config/channels`).
- **Depends on:** T1, T2 (routes exist for loaders). **Test expectation:** `tests/integration/test_web_tabs.py` (shell structure + loader calls) plus Playwright smoke in T10. **TCs:** TC-US1-01, TC-US1-02, TC-US1-03, TC-US1-04, TC-US7-02, TC-US7-03, TC-US8-01.

## T4 — Admin: Tenants UI

- **Title:** Tenants panel in the Admin tab over the existing routes: list with text states (active/suspended/deleted), create with inline server errors, suspend, delete behind a confirm with soft-delete wording; re-list once after each mutation.
- **Done when:** create/suspend/delete take effect without a page reload; dismissed delete deletes nothing; deleted tenants show as `deleted`; non-admins have no Tenants surface.
- **Depends on:** T3. **Test expectation:** Playwright + `tests/integration/` panel checks. **TCs:** TC-US2-01, TC-US2-02, TC-US2-03, TC-US2-04.

## T5 — Ingest & Runs: Schedules UI

- **Title:** Schedule list (owner, state text, next-run time), create/edit form with preset select from `GET /api/schedules/presets` filling preset/param/fire-time defaults plus free-form entry, inline validation before submit, run-now with busy state then refresh of schedules + history.
- **Done when:** create/run/update/delete take effect without a page reload; invalid timing reports inline and saves nothing; preset selection fills a valid timing.
- **Depends on:** T1, T3. **Test expectation:** Playwright + backend-backed checks in `tests/integration/`. **TCs:** TC-US3-01, TC-US3-02, TC-US3-03, TC-US3-04.

## T6 — Ingest & Runs: full Run history UI

- **Title:** Render all `GET /api/audit/recent` rows (remove `rows[0]`-only render) with status, trigger, `scheduled_by`, times, and per-source count chips; limit control (1/10/25/100); admin tenant filter; empty state with Trigger ingest action.
- **Done when:** every run in the window lists newest-first; limit change re-fetches without leaving the view; tenant filter narrows; empty history offers ingest.
- **Depends on:** T3. **Test expectation:** `tests/integration/test_web_audit_ui.py` + Playwright. **TCs:** TC-US4-01, TC-US4-02, TC-US4-03.

## T7 — Search UI: filters, count, links, expansion flag

- **Title:** Source filter (all readers), admin-only tenant filter, result count + limit selector that preserves the query, clickable `source_url`s, `related` entries rendered as flagged "Graph-expanded" rows.
- **Done when:** source filter returns only that source (API-level); count shown; more/fewer without retyping; graph-expanded results identified as such.
- **Depends on:** T2, T3. **Test expectation:** Playwright + integration checks. **TCs:** TC-US5-01, TC-US5-02, TC-US5-03, TC-US5-04.

## T8 — Chat UI: citations + in-session transcript

- **Title:** Render sources with the answer (name + link where available, name-only when no link); keep the transcript visible in order; send `history` on follow-ups; show the 501 `remediation` text and remove the stale "not implemented" hint; clear transcript on sign-out.
- **Done when:** grounded answer shows its sources; follow-up keeps prior exchanges visible and is answered in context; unconfigured chat explains itself once.
- **Depends on:** T2, T3. **Test expectation:** Playwright (seeded grounded fixture) + integration checks. **TCs:** TC-US6-01, TC-US6-02, TC-US6-03, TC-US6-04.

## T9 — Forms, auth, accessibility polish

- **Title:** Visible `<label for>` on every services/channels field (account fields only for account-type sources); sign-up behind a toggle with password-length hint (≥8), inline validation, show/hide; `:focus-visible` ring on buttons/links; text+icon status everywhere; one-field-per-line forms at 390×844; preserve the 027 a11y baseline.
- **Done when:** labels visible at 1440×900 and 390×844; double-activate sends one request; expired session returns to sign-in; skip link lands on `#main` in both views.
- **Depends on:** T3. **Test expectation:** extend `tests/integration/test_web_a11y_remediation.py` + Playwright (keyboard Tab pass). **TCs:** TC-US7-01, TC-US7-02, TC-US7-03, TC-US7-04, TC-US8-01, TC-US8-02, TC-US8-03.

## T10 — Verification gate

- **Title:** Run the full suite plus `tests/integration/test_portability.py` and `tests/unit/test_knob_docs.py`; Playwright evidence at 1440×900 **and** 390×844 for admin and reader (Search first, Tenants, Schedules, Run history, Chat with citations); `grep` guards: no `rows[0]`-only audit render, no duplicate channels fetch.
- **Done when:** all 45 SRS ACs pass (via their TCs), existing web/a11y/tenant baseline stays green, no new external dependency, no host path in shipped code.
- **Depends on:** T1–T9. **Test expectation:** the TC set in `test-cases.md` all recorded Pass; evidence paths in the verify comment. **TCs:** all TC-US1..US8.

## Human input / access needs

- None blocking: Terry's approval is recorded; the §11 defaults (in-session chat, source filter for all readers) are adopted. If BUILD wants a server-side password minimum, that is a one-line follow-up decision for Terry — not a gate.
