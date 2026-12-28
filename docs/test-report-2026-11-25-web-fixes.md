# Test report — 2026-11-25 web fixes

**Date:** 2026-11-25
**Scope:** `/api/kb/points` 503 fix + web UI accessibility remediation (11 findings from `docs/finding-web-a11y-audit.md`)
**Suite result:** **1646 passed, 6 skipped, 0 failed** (157.63s) — post-session total (1630 baseline + 16 new tests: 2 owner-count-cache unit tests + 14 a11y static-contract tests)

Baseline at 1.0.0 (`2cabec4`): 1547 passed / 2 skipped. The suite has since grown to ~1630 tests across the 025–028 feature cycle.

---

## Files changed

| File | Change |
|---|---|
| `digital_twins/web/app.py` | 503 fix: owner_count cache (**TTL added** — recomputes after 300s so ingested points are reflected), bounded scroll, Qdrant client `timeout=30`, `_score`-sort comment corrected (documented no-op) |
| `digital_twins/web/static/index.html` | 10 a11y fixes: Band A (M1, M2, m1, m2/m7) + Band B (i3 `clearError`, m3 button-out-of-`<p>`, i1 skip-link, i2 hidden `<h1>`) |
| `digital_twins/web/static/style.css` | `.visually-hidden` + `.skip-link` utilities; `:focus` → `:focus-visible`; secondary-text font-sizes bumped to ≥ 0.85rem (m5); `@media (prefers-color-scheme: dark)` block (m6) |
| `tests/integration/test_web_a11y_remediation.py` | **NEW** — 14 static-contract tests for FR-001..FR-011 + SC-007 + NFR-13 (spec 027 T003/T007) |
| `tests/integration/test_web_config_credentials_ui.py` | Added `clearError()` stub to `_NODE_PRELUDE` |
| `tests/unit/test_web_app_kb.py` | `FakeQdrantClient.scroll()` honours `scroll_filter`; `web_app` fixture resets `_owner_count_cache`; **NEW** cache-hit + TTL-expiry tests |
| `specs/027-web-a11y-remediation/tasks.md` | Checkboxes synced (T001–T009 done; T010 live-redeploy pending) |
| `.superpowers/sdd/027-web-a11y-remediation/progress.md` | **NEW** — SDD ledger for this work |

---

## Failures encountered and resolved

### 1. 503 on `/api/kb/points` (production)

**Cause:** Owner-filtered count on a 6M-point collection without a Qdrant payload index took 49s, exceeding the web server's 30s httpx timeout → `httpx.ReadTimeout` → 503. Secondary issue: unbounded `client.scroll()` pulled all 6M points into memory.

**Fix:**
- Cache `owner_count` per `owner_tag` (class-level `_owner_count_cache` dict, storing `(count, populated_at)` tuples) — recomputed after a 300s TTL so ingested points are reflected on a long-lived server instead of being a process-lifetime snapshot.
- Replace unfiltered scroll with server-side filtered, bounded scroll (`limit * 10` points max).
- Add `timeout=30` to `QdrantClient` construction.

**Verification:** Live endpoint returns correct JSON in <1s (see `docs/finding-kb-points-timeout.md`).

---

### 2. Three `test_web_config_credentials_ui.py` failures (integration)

**Cause:** The 503 fix introduced a `clearError(slot)` JS helper called by `saveService` and other function-entry sites. The integration test regex-extracts named JS functions from `index.html` and evals them in Node with a prelude of stubs (`showError`, `fetch`, etc.). `clearError` was not in the prelude → `ReferenceError: clearError is not defined` → 3 tests failed.

**Fix:** Added `function clearError() {}` to `_NODE_PRELUDE` in `test_web_config_credentials_ui.py`.

**Verification:** All 9 credential-UI tests pass.

---

### 3. Three `test_web_app_kb.py` failures (unit)

**Cause:** Two independent test-harness defects exposed by the `app.py` response-shape change:

#### 3a. `FakeQdrantClient.scroll()` ignored `scroll_filter`

The old `app.py` called `client.scroll(coll, with_payload=True)` (no filter) and filtered client-side in Python. The 503 fix changed this to `client.scroll(coll, scroll_filter=scroll_filter, limit=limit*10, with_payload=True)` — passing the filter server-side. The test stub's `scroll()` swallowed `scroll_filter` in `**_kw` and returned all points unfiltered, so:

- `test_kb_points_source_filter`: expected 3 fs rows, got 5 (all 4 owner + 1 other-owned leaked in).
- `test_kb_points_count_owner_count_sample`: sample rows spanned all sources instead of just the caller's owner-scoped set.

**Fix:** `scroll()` now accepts `scroll_filter` and applies it via the existing `_matches()` helper (the same helper `count()` already uses).

#### 3b. `_owner_count_cache` leaked across tests

The 503 fix added a class-level `_owner_count_cache: dict = {}` on `_WebAppHandler`. This dict persists across all test instances in the same process. Once `test_kb_points_count_owner_count_sample` populated the cache with `owner_count=4`, the subsequent `test_kb_points_empty_collection` (which creates a fresh `FakeQdrantClient()` with zero points) still read `owner_count=4` from the stale cache entry instead of computing `0` from the empty collection.

**Fix:** The `web_app` fixture now calls `_WebAppHandler._owner_count_cache.clear()` at setup, resetting the cache before each test.

**Verification:** All 20 `test_web_app_kb.py` tests pass.

---

## Test suite breakdown

| Directory | Tests collected |
|---|---|
| `tests/unit/` | 1296 |
| `tests/integration/` | 340 |
| **Total** | **1636** (1630 executed + 6 skipped) |

### Skipped tests (6)

The 6 skipped tests are pre-existing skips (marked with `@pytest.mark.skip` or conditional skips) — none related to this session's changes.

### Warnings (17)

All 17 warnings are pre-existing `UserWarning` instances from:
- `qdrant_client` API-key-with-insecure-connection (4×)
- `qdrant_client` server-version check failure (12×)

No new warnings introduced.

---

## Accessibility findings disposition

All 11 findings from `docs/finding-web-a11y-audit.md`:

| ID | Severity | Description | Status |
|---|---|---|---|
| **M1** | Moderate | Button nested inside `<h2>` (invalid HTML) | ✅ Fixed — button moved to sibling `<div>` |
| **M2** | Moderate | `aria-label` overrides visible `<label>` on `#ingest-source` (double-label) | ✅ Fixed — `aria-label` removed |
| **m1** | Minor | `#points-error` lacked `role="alert"` | ✅ Fixed |
| **m2** | Minor | `#search-results` lacked `role="status"` | ✅ Fixed |
| **m3** | Minor | "Load credentials" button mixed inline into `<p class="hint">` | ✅ Fixed — moved to its own row |
| **m4** | Minor | `:focus` used instead of `:focus-visible` | ✅ Fixed — CSS swapped |
| **m5** | Minor | Secondary text below 0.85rem (low-vision legibility) | ✅ Fixed — 10 selectors bumped to 0.85rem |
| **m6** | Minor | No dark-mode palette | ✅ Fixed — `@media (prefers-color-scheme: dark)` block |
| **m7** | Minor | `#chat-answer` / `#ingest-result` lacked `role="status"` | ✅ Fixed |
| **i1** | Info | `showError(slot, null)` API is misleading (clear-before-async) | ✅ Fixed — `clearError(slot)` helper added; genuine catch-path uses preserved |
| **i2** | Info | No `<h1>` in DOM (page starts at `<h2>`) | ✅ Fixed — added `<h1 class="visually-hidden">` |
| **i3** | Info | No skip-to-content link | ✅ Fixed — `<a class="skip-link" href="#auth-view">` added |

**All 11 findings addressed** (the audit's 2 moderate + 6 minor + 3 informational).
The one remaining item is the audit's *near-miss* contrast pair
(`--muted` on `--bg` at 4.53:1), which the audit explicitly marked
"no change required" and is left as-is.

---

## Remaining recommendations

1. **Qdrant payload index on `meta.owner_tag`** — the `_owner_count_cache` (now TTL-bound, 300s) works but is a workaround. An index would make filtered counts near-instant and eliminate the need for the cache entirely. See `docs/finding-kb-points-timeout.md` §Remaining Recommendation.

2. **Unbounded scroll for `source_count`** — when `?source=` is absent, `source_count` is computed via an unbounded full-collection scroll (`app.py` `_handle_kb_points`, the `else` branch — `client.scroll(coll, with_payload=True)` with **no** `limit`). At the current 6M-point scale this re-introduces the original timeout/OOM risk on every unfiltered `GET /api/kb/points`. Bounding the scroll would change the distinct-source value (it must stay collection-wide distinct), so the proper fix is a payload index / distinct-count API. **Deferred to Rec #1** — not changed this session to avoid altering production semantics without a spec change.

3. **`personal_kb` vs `digital-twins-kb` collection scope** — the handler currently reads `qdrant_collection(config)` which resolves to a single collection. Clarify whether `/api/kb/points` should count `personal_kb` only or both collections.

4. **`_score` sort is a documented no-op** — the sample rows are sorted by `payload.get("_score", 0.0)`, but ingest never writes a `_score` field, so every point defaults to 0.0 and the sort preserves scroll (most-recent-first) order. The sample is *not* relevance-ranked. The misleading "ranked by `_score`" comment/docstring was corrected this session; the dead sort is kept only for source stability. If relevance-ranked samples are wanted, stamp a `_score` at ingest or replace the sort with a real ranked query.

---

## Process rectification (review follow-up)

A review of this report found the work had been done ad-hoc (coding before
the spec's Test-First ceremony), left uncommitted, with the spec's 9 task
boxes unchecked and the mandated `test_web_a11y_remediation.py` never written.
The following was done to rectify:

- **SDD ledger** created at `.superpowers/sdd/027-web-a11y-remediation/
  progress.md` (note: the "027" number collides with the existing
  `027-personal-kb-owner-scoping` ledger — distinct by directory name).
- **Spec 027 task boxes** synced: T001–T009 checked; T010 (live redeploy)
  left open until it is actually run.
- **`tests/integration/test_web_a11y_remediation.py`** written (14 static-
  contract tests covering FR-001..FR-011 + SC-007 + NFR-13) — this was the
  Test-First artifact the spec required but was missing.
- **Cache TTL** added to `_owner_count_cache` so ingested points bump
  `owner_count` on a long-lived server (correctness, not just perf).
- **Two new unit tests** pin the cache-hit path and the TTL-expiry
  (recompute) path.
- **`_score`-sort comment** corrected (it is a no-op — ingest never writes
  `_score`).

## Reproducing

```bash
cd /home/terry/projects/digital-twins
.venv/bin/python -m pytest --tb=short -q
```

Full suite: **1646 passed, 6 skipped** in ~158s (post-session; the 1630 baseline in the header predates the new tests added during this session's review follow-up).
