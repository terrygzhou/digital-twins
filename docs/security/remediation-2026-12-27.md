# Option 1 Remediation Status — EYWA-402

- **Date:** 2026-12-27
- **Ruling:** Terry — "go option 1" (rotate + purge + gate F-01 + F-03/F-04)
- **Builds on:** `docs/security/sast-security-review-2026-12-27.md` (commit `ca6e7bd`)

## Done in code (this branch)

| Finding | Fix |
|---|---|
| F-01 unauthenticated admin-password endpoint | `GET /api/auth/credentials` removed from `_AUTH_EXEMPT`; routed through the bearer gate and requires `role == "admin"` (403 otherwise). The UI's unauthenticated "Load credentials" affordance was removed. `admin-credentials.txt` is **auto-deleted on the first successful sign-in** (both `web/app.py` and the legacy `web/server.py`). |
| F-02 compose default password | `KB_NEO4J__PASSWORD` in both `docker-compose.yml` files now uses `${NEO4J_PASSWORD:?...}` — stack refuses to start without a value. LLM (8000) and embedding (8080) ports bound to `127.0.0.1` only. |
| F-02 secrets in working tree | Secret values redacted (locations only, `[REDACTED-ROTATE]`) from `docs/auth-posture-audit.md`, `docs/quick-win-q1-n1.patch`, `specs/025-multi-tenant/handoff.md`, and `specs/025-multi-tenant/plan.md` (an extra occurrence found during remediation). No known secret values remain in the worktree. |
| F-03 no sign-in throttling | Per-(client IP, email) failure limiter in both web servers: 5 failures → 429 + `Retry-After` with exponential backoff (30s, doubling, cap 1h); success clears the key. |
| F-04 unbounded body read | `Content-Length` > 1 MiB rejected with 413 before any bytes are buffered, in both web servers. |
| F-05 no security headers | `X-Content-Type-Options: nosniff`, CSP, `Referrer-Policy: no-referrer`, `X-Frame-Options: DENY`, `Cache-Control: no-store` on all responses from both servers. |
| F-06 `?token=` query fallback | Retained only for browser static-asset flows (tests pin it); documented as header-only-preferred. Server request logging stays suppressed so tokens are not echoed to stderr. |

## Verification (re-run after fixes)

- Full test suite: **unit 1387 passed / 4 skipped**; **integration 336 passed / 2 skipped**; 2 pre-existing errors in `tests/integration/test_pypi_build.py` reproduce identically on the clean base commit `ca6e7bd` (unrelated).
- Bandit 1.9.x (`-r digital_twins scripts`): 0 HIGH, 10 MEDIUM, 22 LOW — unchanged counts; no new findings.
- `pip-audit`: no known vulnerabilities.
- Gitleaks (worktree, `--no-git`): 4 hits, all pre-existing test-fixture / spec-text false positives (`second-pw-456`, `svc-abcdef…`-style values in `tests/` and `specs/006-web-app/tasks.md`). The F-02 real findings no longer fire.

## NOT done — owner action required (cannot be done from this branch)

1. **Rotate the live credentials** (treat as compromised — they are in git history):
   - Neo4j password used by the dt deploy (values in `docs/auth-posture-audit.md`, `docs/quick-win-q1-n1.patch`, `specs/025-multi-tenant/*`).
   - Qdrant API key `QDRANT_DT_API_KEY` (values in `docs/quick-win-q1-n1.patch`, `specs/025-multi-tenant/handoff.md`).
   Propagate to every consumer (`.env`, compose, OpenBao `secret/data/keyva/qdrant-dt-api-key`, `kb.local.yml`).
2. **History rewrite** (`git filter-repo`) to purge those values from all
   prior commits. This is a one-way-door: coordinate a force-push window,
   invalidate old clones, and re-clone. **Do not rewrite history before
   rotation** — clones would still hold live secrets until rotation
   propagates. `gitleaks git` still reports 10 historical hits until this
   is done (expected; the worktree is clean).
3. Any non-loopback exposure of the web/LLM/embedding ports remains
   gated on the reviewer re-checking the above.

## Residual notes

- `?token=` fallback (F-06) is accepted residual risk, documented in code.
- `web/server.py` (003 legacy surface) got the same F-03/F-04/F-05 fixes
  but has no credentials endpoint.
