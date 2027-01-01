# EYWA-429 — Architecture Solution (design.md): Frontend UI

**Phase:** B (Architecture Solution) · **Change:** `eywa-429-frontend-ui` (same change as Phase A)
**SRS:** `docs/sdlc/EYWA-429-srs.md` at `7681ba0` — approved by Terry ("approve", 2026-12-30, no changes).
**Status:** Proposed. No requirement is re-derived or expanded here; every element traces to an approved FR/AC (see §1).

## Decisions that resolve the Phase A reviews

| # | Review flag | Decision (this design) |
|---|---|---|
| D1 | QA [BLOCKING] AC-12.1: no `source` param on search | Server-side `source` body param, applied as a Qdrant filter **before** `limit` (§3.2). UI-only filtering rejected (would break AC-12.1 semantics). |
| D2 | QA [BLOCKING] AC-16.2: chat is single-turn | Client keeps the transcript in-session and sends `history` on follow-ups; server prepends it to the prompt. No persistence, no storage (§3.4). |
| D3 | CE: no `/api/schedules*` routes; MCP-only | Six new web routes reusing `scheduler.schedules` helpers + `can_access_schedule` + the dispatch error-code mapping; run-now delegates to `_kb_schedule_run_body` via an `MCPContext` (§3.3). One underlying schedule set — MCP agreement by construction. |
| D4 | CE/Safety: graph expansion is `related` siblings only (`{item_id, content_hash}`) | Render each `related` entry as its own flagged row ("Graph-expanded"), derived from presence of `related`. No invented sibling text, no second fetch (§3.2). |
| D5 | Safety: where do non-admin schedules live? Diagram 1 put Schedules under Admin | **Ingest & Runs** (all roles, own scope; admin sees all). Admin tab = Tenants, Services, Channels, Accounts (§2). |
| D6 | Safety: `403 tenant_suspended` vs FR-20's 401 rule | Central handler: any `401` → sign-in; `403` with `error: "tenant_suspended"` → sign-in too (session unusable); other `403`s stay inline (§3.1). |
| D7 | Legal: delete wording / `deleted` rows | Delete confirm reads "Retire tenant …? The record is kept for audit; its data store is dropped separately." List shows `deleted` as a text state (§3.3/§4). |
| D8 | QA: AC-20.1 password threshold unstated | Client-side minimum **8**, hint + inline validation. Server unchanged (accepts any non-empty password today) — backend minimum deferred to BUILD only if the task plan adds it; TC pins the client rule (§3.5). |
| D9 | QA: AC-9.1 preset list unpinned | Presets are the five canonical values from `scheduler.presets.preset_values()`; `GET /api/schedules/presets` is the single source the UI reads (§3.3). |
| D10 | Legal: write-only `*_set` rule has no AC | TC-US7-04 pins it: no credential value reaches any new surface (§4). |
| D11 | Open Q2 (chat persistence) / Q4 (source filter audience) | Terry's bare "approve" takes the SRS defaults: in-session only; source filter for **all** readers. Flagged in the handoff comment, not re-litigated. |

## 1. Solution overview

**What changes:** `digital_twins/web/static/index.html` + `style.css` (single-file vanilla JS, no build step) becomes a four-tab, task-based UI (Search / Ingest & Runs / Chat / Admin); `digital_twins/web/app.py` gains six schedule routes and two thin body extensions (`source` on search, `history` on chat). No schema, no migration, no new dependency, no new framework.

```mermaid title="EYWA-429 HLD context (FR-1..FR-22)"
flowchart LR
    Reader["KB reader (non-admin)"] --> UI["Web UI — single file, vanilla JS"]
    Admin["Admin"] --> UI
    UI -->|"tabs: Search / Ingest & Runs / Chat"| API["/api/* REST (app.py)"]
    UI -->|"Admin tab (admin only)"| API
    API --> Sched["scheduler.schedules + MCPContext run body"]
    API --> Stores["Qdrant + Neo4j (tenant-scoped, existing)"]
    API --> DB["state DB (accounts, sessions, tenants, audit_runs)"]
    MCP["MCP tools"] --> Sched
```

**Traceability (US → FR/AC → HLD → LLD → task → TC):** full matrix in §5.

## 2. HLD

### 2.1 Container / component view (C4 L1–L2)

```mermaid title="EYWA-429 HLD components (FR-1, FR-3, FR-20)"
flowchart TB
    subgraph Browser["Browser — single-file UI (index.html + style.css)"]
        SHELL["Tab shell: hash routing, lazy view loaders, central api() wrapper"]
        SEARCH["Search view"]
        INGEST["Ingest & Runs view (ingest, schedules, run history)"]
        CHAT["Chat view (in-session transcript)"]
        ADMIN["Admin view (tenants, services, channels, accounts)"]
        AUTH["Auth view (sign-in primary, sign-up behind toggle)"]
    end
    subgraph Server["Python — digital_twins/web/app.py (stdlib http.server, no framework)"]
        GATE["Bearer gate + _dispatch_rest"]
        HAND["Handlers: search, chat, tenants, audit, schedules (new), config"]
    end
    SHELL --> SEARCH & INGEST & CHAT & ADMIN & AUTH
    SEARCH & INGEST & CHAT & ADMIN & AUTH -->|"fetch, authHeaders() bearer"| GATE
    GATE --> HAND
    HAND --> SCH["scheduler.schedules / mcp.dispatch bodies"]
    HAND --> DB2["state DB (SQLite)"]
    HAND --> Q["Qdrant + Neo4j"]
```

Components and responsibilities:

| Component | Responsibility | FRs |
|---|---|---|
| Tab shell | Hash routing (`#search` default), view visibility, lazy per-view loaders, per-view-entry fetch-once cache, single `<main id="main">` landmark, central `api()` wrapper (401 / `tenant_suspended` handling, busy guard, error slots) | FR-1, FR-2, FR-3, FR-19, FR-20, FR-21 |
| Search view | Query + source filter (+ admin tenant filter), result count + limit control, linked sources, graph-expanded flagging, empty/error states | FR-12, FR-13, FR-14 |
| Ingest & Runs view | Ingest run, schedule list/create/update/delete/run-now, full run history with limit control + admin tenant filter, empty state → trigger ingest | FR-7, FR-8, FR-9, FR-10, FR-11 |
| Chat view | Citations rendering, in-session transcript, `history` sending, 501 remediation display | FR-15, FR-16, FR-17 |
| Admin view | Tenants (list/create/suspend/delete with confirm), services/channels (labelled, conditional account fields), accounts overview | FR-4, FR-5, FR-6, FR-18 |
| Auth view | Sign-in primary; sign-up behind explicit toggle; password hint + inline validation; show/hide password | FR-20 |
| Schedule routes (new, `app.py`) | Presets + list/create/update/delete/run (six routes), owner-scoped, `schedule_id` naming, dispatch error codes | FR-7, FR-8, FR-9 |
| Search/chat body extensions | `source` filter (Qdrant `must` on payload `source`, pre-limit); `history` sanitised and prepended to chat prompt | FR-12, FR-16 |

### 2.2 Data / control flow

- **Tab entry (FR-3):** shell calls the view's loader once per entry; loader records loaded endpoint keys in a per-entry set; re-entering a view after leaving reloads (data may have changed), but one entry never fetches an endpoint twice (the duplicate `/api/config/channels` fetch is removed — one `loadChannels()` call site).
- **Search:** `POST /api/kb/search {query, limit, source?, expand:true}` — `expand:true` is now always sent (graph-expanded flagging needs `related`); server adds `FieldCondition(key="source", MatchValue)` when `source` is a non-empty string. Client renders count, limit selector (1/5/20/50/100, default 5, preserves query on change), linked `source_url`s, and `related` entries as flagged rows.
- **Schedules:** all six routes resolve the caller role server-side (`accounts.get_role`), owner-scope with `can_access_schedule`; list returns `_to_r2`-style dicts (`schedule_id`, `owner`, `source`, `preset`, `param`, `fire_time`, `enabled`, `next_fire_at`, `acl`). Run-now reuses `_kb_schedule_run_body` so the audit row is written by the same pipeline path as MCP runs (trigger `mcp`, `scheduled_by` = caller).
- **Chat:** client transcript (in-memory array only, cleared on sign-out) is sent as `history`; server validates `history` (list, ≤10 entries, `role ∈ {user, assistant}`, `content` string ≤4000 chars; anything else ignored, never an error) and prepends a "Prior conversation:" block to the prompt. Response shape unchanged (`{ok, answer, sources}`); 501 path unchanged.
- **Session (FR-20):** central `api()` checks every response status; `401` → `showAuthView()`; `403` + `error === "tenant_suspended"` → `showAuthView()` with the error shown. No per-panel 401 handling remains.

### 2.3 Named integration points (no new infra assumed)

Existing: `GET/POST /api/tenants`, `POST /api/tenants/suspend|delete`, `GET /api/audit/recent`, `POST /api/kb/search`, `POST /api/kb/chat`, `POST /api/ingest/run`, `GET/POST /api/config/services|channels`, `POST /api/config/services/probe`, `GET /api/me`, auth routes. Reused helpers: `scheduler.schedules.{list,create,update,delete}_schedule`, `scheduler.presets.preset_values`, `mcp.acl.can_access_schedule`, `mcp.dispatch._kb_schedule_run_body`, `accounts.get_role`. **No new infra, no migration, no external dependency.**

### 2.4 Technology choices (all keep-existing unless noted)

| Choice | Rationale |
|---|---|
| Single-file vanilla JS + `style.css`, no build step | §10 constraint (fixed by sources); patterns (`fetch` + `authHeaders()`, error slots) already exist. |
| Hash routing (`#search`, `#ingest`, `#chat`, `#admin`) | Default `#search` (FR-1); back-button works; no server routing change. SRS: deep-linking not required — hash is a Phase B nicety, not a requirement. |
| Stdlib `http.server` handlers, POST-body style for schedule mutations | Matches existing `_dispatch_rest` + tenants style; bearer gate already runs before dispatch. |
| Schedule routes delegate to `scheduler.schedules` + one `MCPContext` run body | Guarantees MCP agreement (AC-7.2) and one audit row per run (AC-8.1); no schedule logic duplicated. |
| Client-side password minimum (8) only | Server has no minimum today; adding one changes signup behaviour for existing flows — out of approved scope, flagged as a follow-up. |

**ADR / repo-pattern alignment:** no new ADR needed (no Type 1 decision — sync request/response, existing stores). Follows the 027 a11y baseline (skip link, hidden heading, `role="status"`/`role="alert"`, dedicated error slots) and the `_require_admin` / `_send_json` handler idiom. Deviation: schedule routes are the first non-MCP consumers of `scheduler.schedules` — that is the point of FR-7 (MCP-only before).

### 2.5 Non-functional approach

- **Performance:** lazy per-view loads (FR-3); no endpoint fetched twice per entry; search/chat stay async with reserved-height error slots. **Security/privacy:** write-only credentials unchanged (`*_set` flags only); all scoping server-side; `history` is in-session only, never stored; no host paths. **Reliability:** every fetch keeps a `catch` path; empty vs error states distinct; destructive actions confirm first. **Accessibility:** single `<main id="main" tabindex="-1">` for both views (fixes skip link, FR-21); `:focus-visible` ring on buttons/links too; text + icon status, never colour alone (FR-22); forms one field per line at 390×844. **Observability:** schedule run-now reuses the pipeline audit row (trigger `mcp`) — history shows it with `scheduled_by`; no new logging surface.

### 2.6 Risks / mitigations

| Risk | Mitigation |
|---|---|
| `_kb_schedule_run_body` expects MCP context (`tenant_stores` etc.) | Construct `MCPContext(db, caller_email, role, agent_kind="web")`; defaults cover the rest; unit tests monkeypatch `dispatch._resolve_mcp_run_config` as MCP tests do. |
| `source` payload key assumption | Payload sets top-level `"source": name` at ingest (`pipeline.py:414`); filter on `"source"`. TC captures the `query_points` filter. |
| `related` siblings have no text | Flagged rows use `item_id` + `content_hash` only — no invented content. |
| Hash routing + hidden panels confuse focus | On tab switch, focus moves to the view heading (tabindex="-1"); skip link targets `#main` (always present). |
| Chat `history` prompt drift | Sanitised, capped at 10 entries; prompt block labelled; TC captures the prompt sent to the LLM stub. |

## 3. LLD

### 3.1 Tab shell + central `api()` (`index.html`)

- **DOM:** one `<main id="main" tabindex="-1">` wrapping `#auth-view` and `#kb-view` (both `hidden`-toggled inside it). Skip link (`<a href="#main">Skip to content</a>`) is the first focusable element. Inside `#kb-view`: `<nav aria-label="Tasks">` with four tab buttons (`role="tab"`, `aria-selected`, `aria-controls`); tab panels are the four views (`role="tabpanel"`, `aria-labelledby` pointing at their tab), `hidden` except the active one. The tablist follows the APG keyboard pattern: Left/Right (and Up/Down) arrows move and activate, Home/End jump to first/last tab, roving `tabindex` (selected tab `0`, others `-1`). Tab order on load: Search first for every role; Admin button rendered only when `me.role === "admin"`.
- **Router:** `navigate(hash)` — `#search` (default, also for unknown/empty hash), `#ingest`, `#chat`, `#admin` (admin-only; non-admin → `#search`). On activation: hide all panels, show target, call its loader, move focus to the panel heading.
- **View loaders:** `loadSearch()` performs **no fetch** on entry — search is user-triggered only (no point-count-on-entry exception); `loadIngest()` (schedules + run history, once per entry), `loadChat()` (no fetch; transcript is client state), `loadAdmin()` (tenants + services + channels + accounts — **one call each**). Per-entry `loaded` set keyed by endpoint; cleared on tab switch away. **Async announcements:** search results, chat answers, busy settle, and inline validation errors each write to a named `role="status"` / `aria-live="polite"` region in their panel (results region in Search, answer region in Chat, per-form validation region in Admin/Ingest & Runs); error slots keep the 027 `role="alert"` pattern.
- **Central `api(path, options)`:** wraps `fetch`, parses JSON (null-safe), applies `authHeaders()`, handles `401` and `403 tenant_suspended` centrally, returns `{ok, status, data}`. Replaces direct `fetch()` call sites. Busy guard: `withBusy(actionId, fn)` — disables the button, sets `aria-busy="true"` and a busy label, ignores repeat activation while in flight, re-enables on settle (success or error). Used by save, probe, ingest, search, chat, schedule, and tenant actions (FR-19).
- **State:** `token`, `me`, `chatTranscript` (array, in-memory only), `currentView`. Sign-out clears all three **and removes the session token from `localStorage` (`TOKEN_KEY`)**, so a reload does not resurrect a signed-out session.

```mermaid title="EYWA-429 LLD session/task state machine (FR-1, FR-3, FR-20)"
stateDiagram-v2
    [*] --> Auth: load
    Auth --> SignedIn_Search: sign in / sign up (toggle)
    SignedIn_Search --> SignedIn_Ingest: tab #ingest (lazy load)
    SignedIn_Search --> SignedIn_Chat: tab #chat
    SignedIn_Ingest --> SignedIn_Chat: tab #chat
    SignedIn_Chat --> SignedIn_Search: tab #search
    SignedIn_Ingest --> SignedIn_Admin: tab #admin (admin only)
    SignedIn_Search --> SignedIn_Admin: tab #admin (admin only)
    SignedIn_Admin --> SignedIn_Search: tab #search
    SignedIn_Search --> Auth: 401 / 403 tenant_suspended
    SignedIn_Ingest --> Auth: 401 / 403 tenant_suspended
    SignedIn_Chat --> Auth: 401 / 403 tenant_suspended
    SignedIn_Admin --> Auth: 401 / 403 tenant_suspended
    SignedIn_Search --> [*]: sign out
    SignedIn_Ingest --> [*]: sign out
    SignedIn_Chat --> [*]: sign out
    SignedIn_Admin --> [*]: sign out
```

Covers FR-1, FR-2, FR-3, FR-19, FR-20; AC-1.1, AC-1.2, AC-2.1, AC-3.1, AC-3.2, AC-19.1, AC-20.2.

### 3.2 Search view + `source` filter (`app.py::_handle_kb_search`)

- **Request:** `POST /api/kb/search` body `{query, limit?, source?, expand: true}` (client always sends `expand: true`).
- **Server:** after `limit` clamping, if `body.get("source")` is a non-empty string, append `FieldCondition(key="source", match=MatchValue(value=source))` to the `must` list (alongside the existing `meta.owner_tag` condition). Filter applies **before** `limit`. Non-string/blank `source` → ignored. No other handler change.
- **Client:** source filter control (plain text input, validated non-empty to send; empty = unfiltered). Admins additionally get a tenant `<select>` populated from `GET /api/tenants` on Search entry (admins only); non-admins send no `?tenant` (server ignores it anyway). Result count line: "N result(s) — limit: [selector]". Limit selector (1 / 5 / 20 / 50 / 100) re-runs the **same** query+filters without retyping. All new surfaces render via `createElement` / `textContent` (no `innerHTML` interpolation); `source_url` renders as `<a href target="_blank" rel="noopener">` only when its scheme is `http`/`https` (other schemes render as plain text). Each `related` entry renders as a separate result row with `data-expanded="true"`, a "Graph-expanded" text label, `item_id` and truncated `content_hash`; direct rows carry no such label. Empty → "No results" state with next action (clear filter); error → existing error slot.

Covers FR-12, FR-13, FR-14; AC-12.1, AC-12.2, AC-13.1, AC-13.2, AC-14.1, AC-14.2.

### 3.3 Schedules + Tenants (`app.py` new routes; `index.html` Ingest & Runs / Admin)

**New routes (bearer-gated via `_dispatch_rest`):**

| Route | Behaviour |
|---|---|
| `GET /api/schedules/presets` | `200 {"presets": preset_values()}` (canonical order). |
| `GET /api/schedules` | List: `list_schedules(db, owner=caller)` for non-admins; `list_schedules(db)` for admins; filter `can_access_schedule(s, caller_email, role)`. Shape: `{"schedules": [{schedule_id, owner, source, preset, param, fire_time, enabled, next_fire_at, acl}]}` (`id` → `schedule_id`, mirroring `dispatch._to_r2`). |
| `POST /api/schedules` | Body `{source, preset, param?, fire_time? (default "03:00"), acl? ("owner")}` → `create_schedule(db, owner=caller_email, …)`. `ValueError` → `400 {error: "invalid_preset" \| "invalid_param", message}`. Returns `200 {"schedule": …}`. |
| `POST /api/schedules/update` | Body `{schedule_id, preset?, param?, fire_time?, enabled?, acl?}`. 404 `schedule_not_found` if missing; 403 `permission_denied` if `not can_access_schedule`. `ValueError` mapping as create. Returns `200 {"schedule": …}`. |
| `POST /api/schedules/delete` | Body `{schedule_id}`. Same 404/403 rules. Returns `200 {"deleted": schedule_id}`. |
| `POST /api/schedules/run` | Body `{schedule_id}`. Same 404/403 rules. Delegates to `_kb_schedule_run_body(MCPContext(db, caller_email, role, agent_kind="web"), {"schedule_id": …})`; `ok: False` → `200` with the body as returned (`source_disabled` / `run_failed`); success → `200 {"schedule_id", "run": summary fields}`. |

- **State mapping (FR-7):** `enabled` bool → UI text "Enabled" / "Disabled" (never colour alone); next-run = `next_fire_at` (ISO) rendered as a readable time. No schema change — `schedules` table already carries all fields.
- **Client (Ingest & Runs):** schedule table (owner, source, preset/param/fire_time, state text, next-run time, actions: run now / edit / delete). Create/edit form: preset `<select>` populated from `GET /api/schedules/presets`; selecting a preset fills `preset` (and, for `every-N-hours`, focuses the `param` field with a ≥1 hint; for time-anchored presets, defaults `fire_time` to `03:00`); free-form preset + fire-time fields remain editable (presets fill, never lock). Client-side validation (preset in list, `param ≥ 1` for every-N-hours, `HH:MM` for time-anchored) shows inline errors **before** submit; server `invalid_preset`/`invalid_param` render inline too. After any mutation: re-list once (no page reload). Run-now shows busy state, then refreshes schedules + run history.
- **Tenants (Admin, existing routes):** list renders `active` / `suspended` / `deleted` as distinct text states (deleted rows shown, not hidden). Create form (slug, name, dimension) → on success re-list once; server error inline. Suspend → confirm? (No — suspend is reversible; delete only.) Delete → native `<dialog>` confirm with the soft-delete wording (D7): initial focus on the Cancel button (destructive action is not the default), Escape dismisses, and focus returns to the invoking Delete button on close; dismiss = no-op. After suspend/delete: re-list once. Non-admins never see the panel (Admin tab absent).

Covers FR-4, FR-5, FR-6, FR-7, FR-8, FR-9; AC-4.1, AC-4.2, AC-5.1, AC-5.2, AC-6.1, AC-6.2, AC-7.1, AC-7.2, AC-8.1, AC-8.2, AC-9.1, AC-9.2.

### 3.4 Run history (`app.py::_handle_audit_recent` — unchanged; client rewrite)

- Client renders **all** `data.runs` (removes the `rows[0]`-only render). Each row: status (text), trigger, `scheduled_by`, started/completed times, and `per_source_counts` decoded dict shown as `source: count` chips. Limit control: `<select>` 1 / 10 / 25 / 100 (default 10) re-fetching `?limit=` without leaving the view. Admins get a tenant filter (`<select>` from `GET /api/tenants`, "All tenants" default) passed as `?tenant=`; non-admins get no history section (route is admin-gated 403 — the panel renders an admin-only note instead of an error). Empty runs → empty state "No runs yet" with a **Trigger ingest** button that focuses the ingest form in the same view.
- No backend change (window control, `?tenant=`, decoded counts already exist).

Covers FR-10, FR-11; AC-10.1, AC-10.2, AC-11.1, AC-11.2.

### 3.5 Chat view + `history` (`app.py::_handle_chat`)

- **Server:** parse optional `body.history`: keep entries that are dicts with `role ∈ {"user", "assistant"}` and string `content` (trimmed, ≤4000 chars); cap at the last 10. If any survive, prepend to the prompt:

  ```
  Prior conversation:
  User: <content>
  Assistant: <content>
  (blank line, then existing Context:/Question: block)
  ```

  Response shape, 501 path, retrieval (top-5, owner-scoped) unchanged.
- **Client:** citations render via `createElement` / `textContent` with the same `http`/`https` scheme guard as Search (§3.2). `chatTranscript` array of `{role, content}`; each exchange renders in order (user question + assistant answer + citations) and stays visible after follow-ups. Follow-up sends `{query, history: chatTranscript}` (history excludes the new question). Citations: each `source` renders as a labelled item — `source` name, link when `source_url` present, chunk text excerpt; a source with no link still renders its name (FR-15). On `501`, show the backend `remediation` text; the stale "not implemented" hint is removed (the hint element is deleted — AC-17.2). Sign-out clears the transcript.

Covers FR-15, FR-16, FR-17; AC-15.1, AC-15.2, AC-16.1, AC-16.2, AC-17.1, AC-17.2.

### 3.6 Forms, auth, accessibility (`index.html` + `style.css`)

- **Labels (FR-18):** every services/channels input gets a visible `<label for="…">` (generated with the row, not `aria-label` alone). Account fields (email, IMAP host) render only for account-type sources — the row renderer checks the source's type metadata (the existing `email`/`imap` knob specs at `index.html:889ff`) and omits the fields otherwise.
- **Auth (FR-20):** sign-in form is the only auth form rendered initially; a "No account? Create one" toggle swaps to the sign-up form (and back). Sign-up shows "Password must be at least 8 characters", validates length inline before submit (no request on failure), and offers a show/hide password button. `doSignup` still chains into sign-in on success. Signed-in indicator (`me.email (me.role)`) unchanged and always visible while signed in (AC-20.3).
- **CSS:** `:focus-visible` ring on `button`, `a`, `input`, `select`, `[tabindex]` (2px outline, offset; non-text contrast ≥ 3:1 against adjacent colours); status pills include text/icon, not colour alone (probe pills, dashboard rows, schedule/tenant states). **WCAG 2.2 AA thresholds (pinned):** text contrast ≥ 4.5:1 (≥ 3:1 for large text), non-text/focus-indicator contrast ≥ 3:1, interactive targets ≥ 24×24 px (AA floor) and ≥ 44×44 px for tabs, show/hide-password, and row actions. Verified by an automated axe-core run (page-injected, no Node toolchain) plus target-size assertions at 1440×900 and 390×844 (TC-US8-01/TC-US8-02, T10). At `≤ 640px` width: forms stack one field per line (`display: block` fields, full-width), tab nav scrolls horizontally, primary task (Search) remains first in DOM and visual order. Dark-mode media block and the 027 rules (hidden heading, `role="status"`/`role="alert"`, reserved-height error slots) preserved.

Covers FR-18, FR-19, FR-20, FR-21, FR-22; AC-18.1, AC-18.2, AC-19.1, AC-19.2, AC-20.1, AC-20.2, AC-20.3, AC-21.1, AC-21.2, AC-22.1, AC-22.2.

## 4. Data model / schema

**No schema change. No migration. DB `user_version` stays 6.** The `schedules` table (owner, source, preset, param, fire_time, enabled, next_fire_at, acl, created_at, updated_at) already carries every field FR-7–FR-9 need; `tenants` already carries `status` (`active`/`suspended`/`deleted`); `audit_runs` already carries `per_source_counts`. Client-only state: `chatTranscript` (memory), per-entry `loaded` set, busy-guard set — none persisted.

## 5. Traceability (US → FR/AC → HLD → LLD → task → TC)

| US | FR / AC | HLD | LLD | Tasks | TCs |
|---|---|---|---|---|---|
| US-1 | FR-1, FR-2, FR-3 / AC-1.1, AC-1.2, AC-2.1, AC-2.2, AC-3.1, AC-3.2 | §2.1 tab shell | §3.1 | T3 | TC-US1-01..03, TC-US1-04 |
| US-2 | FR-4, FR-5, FR-6 / AC-4.1, AC-4.2, AC-5.1, AC-5.2, AC-6.1, AC-6.2 | §2.1 Admin | §3.3 Tenants | T4 | TC-US2-01..03, TC-US2-04 |
| US-3 | FR-7, FR-8, FR-9 / AC-7.1, AC-7.2, AC-8.1, AC-8.2, AC-9.1, AC-9.2 | §2.1 Ingest & Runs | §3.3 Schedules | T1, T5 | TC-US3-01..03, TC-US3-04 |
| US-4 | FR-10, FR-11 / AC-10.1, AC-10.2, AC-11.1, AC-11.2 | §2.1 Ingest & Runs | §3.4 | T6 | TC-US4-01..04 |
| US-5 | FR-12, FR-13, FR-14 / AC-12.1, AC-12.2, AC-13.1, AC-13.2, AC-14.1, AC-14.2 | §2.1 Search | §3.2 | T2, T7 | TC-US5-01..03, TC-US5-04 |
| US-6 | FR-15, FR-16, FR-17 / AC-15.1, AC-15.2, AC-16.1, AC-16.2, AC-17.1, AC-17.2 | §2.1 Chat | §3.5 | T2, T8 | TC-US6-01..03, TC-US6-04 |
| US-7 | FR-18, FR-19, FR-20 / AC-18.1, AC-18.2, AC-19.1, AC-19.2, AC-20.1, AC-20.2, AC-20.3 | §2.1 shell + auth | §3.1, §3.6 | T3, T9 | TC-US7-01..03, TC-US7-04 |
| US-8 | FR-21, FR-22 / AC-21.1, AC-21.2, AC-22.1, AC-22.2 | §2.1 shell | §3.1, §3.6 | T3, T9 | TC-US8-01..03 |

## 6. Test strategy (summary — full cases in `test-cases.md`)

- **Backend (pytest, `tests/unit/`):** schedule routes (scope, error codes, run-now audit row), search `source` filter (captured `query_points` filter), chat `history` (captured prompt). Harness pattern: migrated state DB in `tmp_path`, `build_web_app` on 127.0.0.1:0, `http.client` — as in `test_web_app_audit.py` / `test_web_tenant.py`.
- **Frontend unit (pytest string/DOM checks, `tests/integration/`):** existing pattern (`test_web_a11y_remediation.py` asserts on `index.html` content / helpers). Tab shell, labels, busy guard, graph-expanded rendering.
- **E2E (Python `pytest` + `sync_playwright`, `tests/e2e/test_*.py` — the existing repo pattern, e.g. `test_keycloak_signin.py`; no Node/TS Playwright config):** T0 scaffolding provides the server/auth-seed fixture (admin + reader accounts) and 1440×900 / 390×844 viewport contexts. Admin + reader evidence — Search first, Tenants, Schedules, Run history, Chat with citations, APG keyboard pass, axe-core contrast/target checks (SRS §6). ACs marked `demo` are verified here or by inspection as the SRS assigns.
- **Regression gates:** full `pytest` suite, `tests/integration/test_portability.py`, `tests/unit/test_knob_docs.py`, `grep` guards (no `rows[0]` audit render, no duplicate channels fetch).

## 7. Open items deferred to BUILD (with reasons)

- Backend password minimum: client-only in this change (server accepts any non-empty password today); adding a server minimum is a one-line follow-up if BUILD wants symmetry.
- Deep-linking: hash routing covers it at no server cost; no further routing work.
- Ingest queue view: deferred (SRS §11 Q3) — busy-while-running only, per SRS default.

---

# Task plan (from `openspec/changes/eywa-429-frontend-ui/tasks.md`, identical IDs)

## T0 — E2E scaffolding (Python Playwright harness)

- **Title:** Establish `tests/e2e/test_*.py` on the existing Python `pytest` + `sync_playwright` pattern (`playwright>=1.40`, `tests/e2e/test_keycloak_signin.py` precedent — no Node/TS config): a fixture that starts the web server with seeded admin and reader accounts, viewport contexts for 1440×900 and 390×844, and a page-injected axe-core helper.
- **Done when:** a smoke test signs in as admin and as reader at both viewports against the seeded server; every later e2e TC names its `tests/e2e/test_*.py` file and test function.
- **Depends on:** none. **Test expectation:** the fixture + `test_e2e_smoke.py` smoke pass. **TCs:** TC-US1-01, TC-US8-01.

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
- **Depends on:** T0, T1, T2 (harness + routes exist for loaders). **Test expectation:** `tests/integration/test_web_tabs.py` (shell structure + loader calls) plus a Playwright APG keyboard pass in `tests/e2e/test_tabs.py` (arrow/Home/End activation, roving tabindex, `role="tabpanel"` labelling) and smoke in T10. **TCs:** TC-US1-01, TC-US1-02, TC-US1-03, TC-US1-04, TC-US7-02, TC-US7-03, TC-US8-01.

## T4 — Admin: Tenants UI

- **Title:** Tenants panel in the Admin tab over the existing routes: list with text states (active/suspended/deleted), create with inline server errors, suspend, delete behind a confirm with soft-delete wording; re-list once after each mutation.
- **Done when:** create/suspend/delete take effect without a page reload; dismissed delete deletes nothing; deleted tenants show as `deleted`; the delete confirm is a native `<dialog>` (initial focus on Cancel, Escape dismisses, focus returns to the invoking Delete button); non-admins have no Tenants surface.
- **Depends on:** T3. **Test expectation:** Playwright + `tests/integration/` panel checks. **TCs:** TC-US2-01, TC-US2-02, TC-US2-03, TC-US2-04.

## T5 — Ingest & Runs: Schedules UI

- **Title:** Schedule list (owner, state text, next-run time), create/edit form with preset select from `GET /api/schedules/presets` filling preset/param/fire-time defaults plus free-form entry, inline validation before submit, run-now with busy state then refresh of schedules + history.
- **Done when:** create/run/update/delete take effect without a page reload; invalid timing reports inline and saves nothing; preset selection fills a valid timing.
- **Depends on:** T1, T3. **Test expectation:** Playwright + backend-backed checks in `tests/integration/`. **TCs:** TC-US3-01, TC-US3-02, TC-US3-03, TC-US3-04.

## T6 — Ingest & Runs: full Run history UI

- **Title:** Render all `GET /api/audit/recent` rows (remove `rows[0]`-only render) with status, trigger, `scheduled_by`, times, and per-source count chips; limit control (1/10/25/100); admin tenant filter; empty state with Trigger ingest action.
- **Done when:** every run in the window lists newest-first; limit change re-fetches without leaving the view; tenant filter narrows; empty history offers ingest.
- **Depends on:** T3. **Test expectation:** `tests/integration/test_web_audit_ui.py` + `tests/e2e/test_run_history.py`. **TCs:** TC-US4-01, TC-US4-02, TC-US4-03, TC-US4-04.

## T7 — Search UI: filters, count, links, expansion flag

- **Title:** Source filter (all readers), admin-only tenant filter, result count + limit selector that preserves the query, clickable `source_url`s, `related` entries rendered as flagged "Graph-expanded" rows.
- **Done when:** source filter returns only that source (API-level); count shown; more/fewer without retyping; graph-expanded results identified as such.
- **Depends on:** T2, T3. **Test expectation:** Playwright + integration checks. **TCs:** TC-US5-01, TC-US5-02, TC-US5-03, TC-US5-04.

## T8 — Chat UI: citations + in-session transcript

- **Title:** Render sources with the answer (name + link where available, name-only when no link); keep the transcript visible in order; send `history` on follow-ups; show the 501 `remediation` text and remove the stale "not implemented" hint; clear transcript on sign-out.
- **Done when:** grounded answer shows its sources; follow-up keeps prior exchanges visible and is answered in context; unconfigured chat explains itself once.
- **Depends on:** T2, T3. **Test expectation:** `tests/e2e/test_chat.py` (`test_chat_followup_keeps_transcript_and_context`, seeded grounded fixture) + integration checks. **TCs:** TC-US6-01, TC-US6-02, TC-US6-03, TC-US6-04.

## T9 — Forms, auth, accessibility polish

- **Title:** Visible `<label for>` on every services/channels field (account fields only for account-type sources); sign-up behind a toggle with password-length hint (≥8), inline validation, show/hide; APG tablist keyboard pattern (arrows/Home/End, roving tabindex, labelled panels); named `role="status"`/`aria-live` regions for results, chat answers, busy settle, and validation errors; `:focus-visible` ring on buttons/links; WCAG 2.2 AA contrast (≥4.5:1 text, ≥3:1 non-text/focus) and target sizes (≥24px floor, ≥44px for tabs/show-hide/row actions) with an axe-core run; text+icon status everywhere; one-field-per-line forms at 390×844; preserve the 027 a11y baseline.
- **Done when:** labels visible at 1440×900 and 390×844; double-activate sends one request; expired session returns to sign-in; skip link lands on `#main` in both views.
- **Depends on:** T3. **Test expectation:** extend `tests/integration/test_web_a11y_remediation.py` + `tests/e2e/test_a11y.py` (Tab + arrow/Home/End keyboard pass, axe-core contrast/target assertions at 1440×900 and 390×844). **TCs:** TC-US7-01, TC-US7-02, TC-US7-03, TC-US7-04, TC-US8-01, TC-US8-02, TC-US8-03.

## T10 — Verification gate

- **Title:** Run the full suite plus `tests/integration/test_portability.py` and `tests/unit/test_knob_docs.py`; Playwright evidence at 1440×900 **and** 390×844 for admin and reader (Search first, Tenants, Schedules, Run history, Chat with citations) including the axe-core contrast/target run; TC-US2-04 is an inspection record in the verify comment (no file evidence — by design); `grep` guards: no `rows[0]`-only audit render, no duplicate channels fetch.
- **Done when:** all 45 SRS ACs pass (via their TCs), existing web/a11y/tenant baseline stays green, no new external dependency, no host path in shipped code.
- **Depends on:** T0–T9. **Test expectation:** the TC set in `test-cases.md` all recorded Pass; evidence paths in the verify comment. **TCs:** all TC-US1..US8.

## Human input / access needs

- None blocking: Terry's approval is recorded; the §11 defaults (in-session chat, source filter for all readers) are adopted. If BUILD wants a server-side password minimum, that is a one-line follow-up decision for Terry — not a gate.
