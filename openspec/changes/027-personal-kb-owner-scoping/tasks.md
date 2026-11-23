# Tasks — 027 Personal KB Owner-Scoping

## P1 — Search filter semantics (ship-ready)

- [x] **T001** — Unit test (RED):
  `_kb_search_body` with `caller_email=None` produces
  `query_filter=None` (no `meta.owner_tag` FieldCondition in the
  `query_points` call). Place in
  `tests/unit/test_mcp_dispatch.py` (or the nearest existing
  test module for `kb_search` dispatch).
- [x] **T002** — Implement: in
  `digital_twins/mcp/dispatch.py::_kb_search_body`, replace
  `owner_tag = owner_tag_for(ctx.caller_email)` with:
  ```python
  owner_tag = (
      None if ctx.caller_email is None
      else owner_tag_for(ctx.caller_email)
  )
  ```
  and branch the `Filter(...)` construction on `owner_tag is not
  None`. GREEN on T001.
- [x] **T003** — Unit test: `kb_search` with a personal
  `caller_email` still applies the owner filter (regression
  guard, existing behavior preserved).
- [x] **T004** — Unit test: `kb_search` with the shared
  service token (`caller_email="svc@dt.local"`) filters on
  `"svc@dt.local-ingest"` (regression guard for the live 9,415
  points).

## P1 — Ingest stamp consistency

- [x] **T005** — Unit test (RED): `kb_ingest` /
  `kb_ingest_folder` with `caller_email=None` passes
  `owner=None` to `run_pipeline`; the Qdrant payload carries
  `"owner_tag": None` (not `"None-ingest"`). Confirm the
  existing pipeline stamp code
  (`f"{owner}-ingest" if owner else None`) already produces
  `None` when `owner=None` — the test pins that contract.
- [x] **T006** — Unit test: `kb_ingest` with a personal
  `caller_email` stamps `"owner": email, "owner_tag":
  f"{email}-ingest"` (regression guard).

## P1 — Integration

- [x] **T007** — Integration test: a per-tenant service token
  (tier 2) calls `kb_search` against a provisioned tenant's
  `kb-<slug>` collection; pre-existing points (stamped by any
  owner) are returned. No `"None-ingest"` dead-filter path.
- [x] **T008** — Integration test: a personal account's
  `kb_search` in the same collection still sees only its own
  points (owner filter still applied for tier 3/4).

## P2 — Backfill (out of 027 scope, tracked here)

- [ ] **T009** — (P2) CLI `digital-twins tenant
  reindex-owners <slug>` to re-stamp points whose
  `owner_tag` is `None` or `"None-ingest"` with a tenant-level
  sentinel (or leave them owner-less, depending on the follow-up
  decision). Only implement after 027 P1 ships and a live tenant
  still has residue.
  <!-- P2 follow-up: deliberately out of 027 P1 scope; left unchecked. -->

## Standing guards

- [x] **T010** — `pytest tests/unit/test_mcp_dispatch.py
  tests/integration/test_mcp_http_tenant.py` all green.
- [x] **T011** — `pytest tests/integration/test_portability.py`
  and `tests/unit/test_knob_docs.py` green (no config or
  portability regression).
