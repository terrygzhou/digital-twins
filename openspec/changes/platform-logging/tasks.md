# Tasks: Platform Logging

Test-first per constitution III: each task lands the failing test before
the implementation that makes it pass. Standing guards throughout:
`tests/integration/test_portability.py` (T006) and
`tests/unit/test_knob_docs.py` (T027) must stay green.

## Phase 1 — Core: one definition, levels that filter

- [ ] 1.1 Add `GROUP_LOGGING` + the five knobs (`logging.level`,
      `logging.format`, `logging.file`, `logging.max_bytes`,
      `logging.backup_count`) to `digital_twins/config/knobs.py`
      (PL-01). Add matching rows to `config.example.yml`,
      `.env.example`, and `docs/configuration.md`.
- [ ] 1.2 Write `tests/unit/test_log_setup.py`: default `INFO` + JSON to
      stderr; `KB_LOGGING__LEVEL=DEBUG` enables debug sites; invalid
      level/format fail fast naming the knob; `configure_logging`
      called twice emits one line per event (PL-02, PL-03).
- [ ] 1.3 Implement `digital_twins/log_setup.py`: `configure_logging(cfg)`
      (root handler, JSON `logging.Formatter`, console formatter),
      idempotent handler replacement, `bind_log_context` /
      `clear_log_context` contextvars + filter (stubs returning the
      bound values; PL-10/11 fields present, `null` when unbound).
- [ ] 1.4 Wire `configure_logging` into every entry point: CLI group
      callback (after `pre_command` config load), `mcp/__main__.main()`,
      web-serve CLI command, `scheduler.loop.run_serve` after first
      fresh config load (PL-02).
- [ ] 1.5 Implement `logging.file` via `RotatingFileHandler`
      (`max_bytes`/`backup_count`, parent-dir creation, file replaces
      stderr) — test with `tmp_path` (PL-05).

## Phase 2 — Tenancy: context and audit rows

- [ ] 2.1 Add `tenant_id: int = 1` to `run_pipeline` and thread it
      through `start_audit_run` / `finish_audit_run` /
      `record_audit_item`; bind `run_id` + `tenant_id` into log context
      for the run (PL-11, PL-16). Test: `tenant_id=2` writes tenant-2
      audit rows.
- [ ] 2.2 Bind context at the MCP boundary (`caller_tenant_id` +
      `caller_email` from `MCPContext`) and the web boundary (account
      tenant / admin `?tenant` override); pass the resolved tenant to
      `run_pipeline` (PL-12, PL-17). Test: keyva caller → keyva audit
      row + `tenant_slug: "keyva"` in logs; no leak into the next request.
- [ ] 2.3 `schedules.tenant_id` (Q4/PL-30): `apply_v9` (user_version
      8 → 9, guarded `ALTER`, idempotent), backfill from owner accounts
      (Keycloak-mirrored row preferred, else lowest tenant id,
      unresolved → 1); register in `migrations.MIGRATIONS`; stamp the
      `--as` account's tenant at schedule creation. Scheduler tick:
      bind owner + `schedules.tenant_id`, pass tenant to
      `run_pipeline` (PL-13, PL-17). Test: v8 DB migrates with owner
      tenants stamped; a keyva schedule fires as keyva.
- [ ] 2.4 CLI `--as`: resolve the account's tenant for the run and bind
      context (PL-17).
- [ ] 2.5 Secret discipline: extend `tests/unit/test_secret_hygiene.py`
      (or a new log capture test) to assert no token/password/query
      string appears in captured records (PL-14).
- [ ] 2.6 Cross-tenant visibility: resolve `(role, accounts.tenant_id)`
      in `_handle_audit_recent` (install admin → all / `?tenant=N`;
      admin in tenant *T* → only *T*, `?tenant` ignored; non-admin →
      403); `WHERE tenant_id=?` in SQL, never post-filter (PL-25,
      PL-26). Tests: keyva admin sees no install rows; install admin
      with `?tenant=<keyva>` sees only keyva; same email in two tenants
      resolves to the auth row's tenant. Context is labelling only —
      clear on exit (PL-28).

## Phase 3 — Polish: access records, event names, sinks

- [ ] 3.1 One structured `http.request` record per web/MCP request
      (`method`, path only, `status`, `duration_ms`); scheduler status
      server stays quiet (PL-19). Test: one request → one JSON line.
- [ ] 3.2 Convert the 5 `print()` sites (`sources/imap_mail.py`,
      `sources/hermes_profiles.py`) to module loggers (PL-07, PL-23).
- [ ] 3.3 Convert free-form messages to dotted event names with
      `extra=` details; run the warning→error audit (PL-08, PL-09,
      PL-23). Keep `test_web_ingest_logging.py` /
      `test_pipeline_dimension_guard.py` green.
- [ ] 3.4 Docker bounds: `logging:` driver in `docker-compose.yml`
      and `--log-opt max-size=20m --log-opt max-file=5` in
      `scripts/redeploy.sh` (PL-20). Verify `docker compose config`.
- [ ] 3.5 Log install-admin cross-tenant audit views as
      `audit.cross_tenant_view` (`caller` + target tenant) (PL-29).
- [ ] 3.6 Docs: level table + watch commands in `docs/configuration.md`
      and `README.md` (PL-24); record Q1–Q6 decisions in the spec's
      Review table.

## Verification

- `pytest tests/unit/test_log_setup.py tests/unit/test_knob_docs.py -q`
- `pytest tests/integration/test_portability.py -q`
- `pytest -q` (full suite; baseline 1730 passed / 5 skipped at 1.0.0)
