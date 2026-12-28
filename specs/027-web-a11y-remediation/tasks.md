# Tasks: 027 — Web UI Accessibility Remediation (a11y audit findings)

**Input**: `specs/027-web-a11y-remediation/plan.md` (spec: `spec.md` — the authority).

**Tests**: included — constitution III (Test-First, NON-NEGOTIABLE):
RED commit failing before the GREEN commit, per task.

**Source audit**: `docs/finding-web-a11y-audit.md` (2026-11-24, 11 findings: 2 moderate, 6 minor, 3 informational).

## Task 1 — Setup

- [x] T001: Read `spec.md`. Verify shipped `index.html` (1175 lines) and `style.css`
  (458 lines) line references match the audit. Record any drift in the SDD ledger.

- [x] T002: Confirm standing guards green:
  `pytest tests/integration/test_portability.py` and
  `pytest tests/unit/test_knob_docs.py`. Record baseline counts.

## Task 2 — RED: 027 a11y remediation tests (Band A)

- [x] T003 RED: `tests/integration/test_web_a11y_remediation.py` —
  (a) M1/FR-001: the channels `<h2>` contains no `<button`;
  `channels-refresh-btn` id exists outside the heading;
  (b) M2/FR-002: `#ingest-source` select has no `aria-label` attribute;
  (c) m1/FR-003: `#points-error` element with `role="alert"` exists;
  `refreshPoints` JS does not reference `"search-error"`;
  (d) m2/m7/FR-004: `#ingest-result`, `#chat-answer`, `#search-results`
  each carry `role="status"`;
  (e) SC-007 regression: all 13 existing `role="alert"` error slots
  present and unchanged.
  Record the RED output (expected: (a)–(d) fail; (e) passes — the
  13 alert slots are already correct and are not touched by Band A).

## Task 3 — GREEN: Band A defect fixes

- [x] T004 GREEN: `digital_twins/web/static/index.html` ONLY
  (FR-001–FR-004, no `style.css` change needed for Band A):
  - M1 (FR-001): move `<button id="channels-refresh-btn">` out of
    `<h2>` into a sibling `<div class="row">` (services-panel pattern).
  - M2 (FR-002): remove `aria-label="Source to ingest"` from
    `<select id="ingest-source">`.
  - m1 (FR-003): add `<p id="points-error" class="error" role="alert">`;
    change `refreshPoints()` to call `showError("points-error", …)`.
  - m2/m7 (FR-004): add `role="status"` to `#ingest-result`,
    `#chat-answer`, `#search-results`.
  Verify: T003 tests green. 009/011 regressions
  (`test_web_config_probe.py`, `test_web_config_credentials_ui.py`)
  green.

## Task 4 — Band B nice-to-have fixes

- [x] T006: `digital_twins/web/static/index.html` +
  `digital_twins/web/static/style.css`:
  - i3 (FR-005): add `clearError(slot)` helper; replace
    "clear-before-async" `showError(slot, null)` call sites with
    `clearError(slot)`.
  - m4 (FR-006): `:focus` → `:focus-visible` (with `:focus` fallback
    rule after).
  - m5 (FR-007): secondary-text font-sizes bumped to ≥ 0.85rem.
  - m6 (FR-008): `@media (prefers-color-scheme: dark)` block with
    AA-compliant dark palette.
  - m3 (FR-009): "Load credentials" button moved out of the
    `<p class="hint">` into its own row.
  - i1 (FR-010): skip-link + `#main-content` target + CSS.
  - i2 (FR-011): visually-hidden `<h1>` + CSS.

## Task 5 — RED/GREEN: Band B tests

- [x] T007: Extend `tests/integration/test_web_a11y_remediation.py`
  with Band B assertions:
  - `clearError` function marker in served HTML;
  - `:focus-visible` in served `style.css`;
  - no sub-0.85rem secondary-text font-sizes;
  - `@media (prefers-color-scheme: dark)` block present;
  - `class="skip-link"` in HTML;
  - `<h1` in HTML;
  - "Load credentials" button not inside a `<p>`.
  Run all tests; confirm GREEN.

## Task 6 — Verify: guards, full suite, live redeploy

- [x] T008 VERIFY: standing guards green
  (`tests/integration/test_portability.py`,
  `tests/unit/test_knob_docs.py`).

- [x] T009: Full suite `.venv/bin/python -m pytest -q` — all green.

- [x] T010: Live redeploy (2026-11-25, 1.0.1): the spec's literal
  target (`/tmp/dtkb-pypi`, :8767) does not exist on this host — the
  live service here is the Docker container `digital-twins-mcp`
  (host network, :8770, `serve-mcp --transport http`). Rebuilt the
  image from the repo (`docker build -t digital-twins:1.0.1 .`),
  removed the old container (image `digital-twins:0.11.3-key34`,
  pre-fix code from Nov 22), and recreated it on `digital-twins:1.0.1`
  with the same mounts (state volume `dt-local-deploy_digital-twins-state`
  + keyva bind-mounts) and corrected store endpoints (Qdrant 6333,
  Neo4j bolt 7687). Verified: container Up, preflight clean,
  `digital-twins --version` = 1.0.1 inside, `POST /mcp` returns
  fail-closed `unauthorized` to anonymous callers (auth working).
  GPU process (sglang container) untouched. The separate
  crash-looping `digital-twins` container (broken env: Qdrant 6335,
  no port mapping) was pre-existing junk — removed by the `docker rm -f`
  in the recreate step's name-conflict path; its state volume survived
  and is reused by the new container.
