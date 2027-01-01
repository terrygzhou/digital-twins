# Change: EYWA-429 — Frontend UI: Task-Based Navigation, Missing Surfaces, Form & Session Polish

## Why
The web UI is a single scrolling stack of cards with no navigation:
Search shares one card with Ingest and Audit, the admin side column
is first in DOM order on mobile, and three backend capabilities have
no UI at all — Tenants (`GET/POST /api/tenants` plus suspend/delete),
Schedules (MCP tools only), and full run history (`/api/audit/recent`
returns N runs; only `rows[0]` is rendered). Chat discards the
`sources` the backend already returns; services/channels inputs have
aria-labels but no visible labels. Source: the rendered UI review
(`docs/eywa-429-ui-review.md`, commit `ee3af25`; Playwright
1440×900 and 390×844, 45 web UI/a11y/tenant tests green).

## What changes
1. **Task-based navigation (FR-1–FR-3).** Search, Ingest & Runs,
   Chat, and Admin (admin only) become distinct top-level tasks;
   Search is first on every viewport. Task data loads lazily, never
   twice per entry.
2. **Admin completion (FR-4–FR-11).** Tenants panel (list/create/
   suspend/delete with confirmation), Schedules panel (list with
   next-run, create/update/delete/run, cadence presets), and full
   Run history (all runs newest-first, per-source counts, tenant
   filter).
3. **Search & chat depth (FR-12–FR-17).** Source filter (admin
   tenant filter), result count and size control, linked source URLs,
   graph-expanded flag; chat citations and in-session conversation;
   honest unconfigured state.
4. **Form & session polish (FR-18–FR-22).** Visible labels,
   conditional channel fields, busy/single-submit discipline, sign-up
   behind a toggle, centralised 401 → sign-in, skip link to a stable
   main landmark, focus rings on buttons/links, colour-independent
   status, mobile primary-first stacking.

This change is the OpenSpec source for the Phase A SRS
(`docs/sdlc/EYWA-429-srs.md`, US-1–US-8, FR-1–FR-22, AC-1.1–AC-22.2).
Phase B (`design.md`, `tasks.md`, `test-cases.md`) continues this
change after Terry's approval. No framework, build step, or external
dependency is introduced; existing APIs and 027 a11y fixes preserved.

## Non-goals
- New framework or build step; new backend storage or schema unless
  Phase B proves one is needed.
- Keycloak sign-in UI (EYWA-425); schedule templates across tenants;
  chat history surviving sign-out; password reset / email
  verification; search ranking or highlighting changes; page-title /
  favicon polish (no FR).

## Open questions (for Terry)
1. Schedule cadence presets (FR-9, Should) — approve in Phase B or
   free-form only? 2. Chat history across sign-out — in-session only
   (recommended) or persisted? 3. Ingest queue view, or busy-while-
   running only? 4. Source filter for all readers, or admins only?
