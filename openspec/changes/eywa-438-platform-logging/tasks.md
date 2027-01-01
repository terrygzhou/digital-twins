# Tasks: EYWA-438 — Platform Logging (Phase B)

Verify/describe pass over `ea31665` + `68f9be0` (ancestors of `b995020`).
Most tasks verify shipped code; T-5, T-7 are the only level/guard deltas.
Each task: title, verifiable done, dependencies, owner, TC IDs. TDD-ready:
test expectation stated before the check; no task without a TC.

- [ ] **T-1 — Verify knobs + docs (FR-1).** Done when: all five
      `logging.*` knobs resolve with stated defaults; all five appear in
      `config.example.yml`, `.env.example`, `docs/configuration.md`;
      `KB_LOGGING__LEVEL=DEBUG` changes behaviour with no code change.
      Deps: none. Owner: Chief Engineer. TCs: TC-US1-01, TC-US1-02.
      Test expectation: `test_knob_docs.py` (T027) green + env-level test.
- [ ] **T-2 — Verify one configure step from every entry point (FR-2).**
      Done when: CLI, MCP stdio, MCP HTTP, web, scheduler each call
      `configure_logging` once; invalid level/format fail fast naming the
      knob; second call emits one line per event; `WARNING` suppresses
      info/debug, `DEBUG` shows them. Deps: none. Owner: Chief Engineer.
      TCs: TC-US1-03, TC-US1-04, TC-US1-05. Test expectation:
      subprocess harness per entry point (stdio purity needs a real
      subprocess, QA 7); direct-call tests for idempotency/level.
- [ ] **T-3 — Verify fixed JSON record schema (FR-3).** Done when: sampled
      default output parses as one JSON object per line with timestamp,
      level, logger, event, `service: "digital-twins"` and all six context
      keys (`null` when unbound); `console` only when explicitly selected.
      Deps: none. Owner: Chief Engineer. TCs: TC-US1-06, TC-US1-07.
- [ ] **T-4 — Verify rotating file sink + rotation proxy (FR-4).** Done
      when: with `logging.file` set, parent dir is created, file count
      never exceeds `backup_count + 1`, no duplicate stderr lines; with no
      file, stderr only and working tree clean. AC-4.1 proven by the
      small-`max_bytes` rotation proxy test, not a soak run (QA 4).
      Deps: none. Owner: Chief Engineer. TCs: TC-US1-08, TC-US1-09.
- [ ] **T-5 — Freeze + enforce AC-5.2 golden list (FR-5).** Done when:
      the 23-site golden list in `design.md` §2.4 matches the code — 16
      sites promoted `warning` → `error`, `image.too_large` demoted to
      `debug`, 6 fallbacks stay `warning`; AC-5.1 grep/AST check green.
      Deps: none. Owner: Chief Engineer. TCs: TC-US2-01, TC-US2-02.
      Test expectation: grep for `warning`/`error`/`debug` per golden-list
      event; AST dotted-event check.
- [ ] **T-6 — Verify context binding + propagation (FR-6).** Done when:
      one run's lines share one `run_id` and tenant, including a worker
      thread; next request inherits nothing; unbound tenant is null/null;
      `keyva` run carries slug; scheduler tick logs owner caller + schedule
      tenant with install channel scope. Deps: none. Owner: Chief Engineer.
      TCs: TC-US2-03, TC-US2-04, TC-US2-05.
- [ ] **T-7 — Add formatter truncation guard + sentinel fixture (FR-7).**
      Done when: `_JsonFormatter`/`_ConsoleFormatter` cap `message` at 200
      chars with `…[truncated]` marker; sentinel fixture
      (`dtk_sentinel_TOKEN_7f3a9c`, `sk-sentinel-4d2b81`,
      `?q=sentinel-query-9z`, `sentinel-body-payload-55`) appears nowhere in
      parsed records; 200-item ingest emits no per-item `info`. This is the
      one mechanism delta (ADR-2). Deps: T-3. Owner: Chief Engineer.
      TCs: TC-US2-06, TC-US2-07. Test expectation: fixture run with
      sentinels in inputs, assert absence + ≤200-char bound on parsed
      records.
- [ ] **T-8 — Verify one `http.request` per request (FR-8).** Done when:
      one web and one MCP-HTTP request each emit exactly one `http.request`
      JSON line (method, path only, status, duration); scheduler status
      probes emit none. Deps: none. Owner: Chief Engineer.
      TCs: TC-US2-08, TC-US2-09.
- [ ] **T-9 — Verify tenant threading into audit rows (FR-9).** Done when:
      a non-install run writes audit run + items with that tenant; MCP,
      web, scheduler, CLI call sites pass the resolved tenant; audit rows
      survive tenant suspend and delete (keep-for-audit). Deps: none.
      Owner: Chief Engineer. TCs: TC-US3-01, TC-US3-02.
- [ ] **T-10 — Verify `apply_v9` backfill + schedule stamping (FR-10).**
      Done when: migrating a v8 DB preserves all schedules and stamps
      owner tenants by the preference rule (Keycloak-mirrored > lowest
      tenant id > install); a new `keyva` schedule stores `keyva` and
      fires with it, no runtime lookup. Deps: none. Owner: Chief Engineer.
      TCs: TC-US3-03, TC-US3-04.
- [ ] **T-11 — Verify audit visibility + cross-tenant view (FR-11, FR-12).**
      Done when: `keyva` admin sees only `keyva` rows even with
      `?tenant=<install>`; install admin narrows with `?tenant=<keyva>`;
      non-admin 403; SQL filters `WHERE tenant_id = ?`; no per-tenant
      stream route; cross-tenant view emits exactly one
      `audit.cross_tenant_view` naming caller + target. Deps: none.
      Owner: Chief Engineer. TCs: TC-US3-05, TC-US3-06, TC-US3-07, TC-US3-08.
- [ ] **T-12 — Verify Docker bounds on both paths (FR-13).** Done when:
      `docker compose config` shows app `max-size: "20m"` /
      `max-file: "5"`; `scripts/redeploy.sh` passes the equivalent
      `--log-opt` flags; AC-13.2 stated as inspection + rotation proxy
      (T-4), not a soak run; Qdrant/Neo4j defaults untouched. Deps: T-4.
      Owner: Chief Engineer. TCs: TC-US4-01, TC-US4-02.
- [ ] **T-13 — Verify docs enable debug without source (FR-14).** Done
      when: configuration doc + README carry knob rows, level table and
      watch commands incl. a debug example; scripted operator task
      (docs only) enables debug for one run and sees a debug event.
      Deps: none. Owner: Chief Engineer. TCs: TC-US4-03, TC-US4-04.
- [ ] **T-14 — Run full suite + guards (FR-15).** Done when: logging suite
      asserts on parsed JSON (level filtering, context incl. worker
      thread, idempotency, tenant threading, stdio purity); full suite
      passes incl. T006 portability and T027 knob-docs guards. Deps:
      T-1…T-13. Owner: QA Engineer. TCs: TC-US5-01, TC-US5-02.

## Human-input / access needs

None blocking. `openspec validate eywa-438-platform-logging` needs the
`openspec` CLI (not installed in this runtime) — run at first CLI
availability; hand-authored layout matches Phase A.
