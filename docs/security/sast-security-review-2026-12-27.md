# SAST Scan & Security Review — digital-twins

- **Date:** 2026-12-27
- **Scope:** `digital_twins/` + `scripts/` (21,095 LOC shipped Python), `docker-compose.yml`,
  `digital_twins/compose/docker-compose.yml`, `pyproject.toml` / `uv.lock`
- **Tools:** Bandit 1.9.4 (`-r digital_twins scripts`), `pip-audit`, Gitleaks
  (working tree + 191-commit history), manual review of auth, web, MCP,
  ingest and migration code paths.
- **Verdict:** No exploitable injection / command-execution flaws. Two
  findings require action before any non-loopback exposure: an
  unauthenticated admin-password endpoint, and real credentials committed
  in documentation. The rest are hardening items.

> Secret values are **not reproduced** in this report. Locations are given
> so the owner can rotate and purge; treat every value at those locations
> as compromised (it is in git history).

---

## 1. Findings

### F-01 — HIGH: Unauthenticated disclosure of the first-admin password

`GET /api/auth/credentials` is listed in `_AUTH_EXEMPT`
(`digital_twins/web/app.py:91-98`) and handled by `_handle_credentials()`
(`digital_twins/web/app.py:406-465`), which reads
`<state_dir>/admin-credentials.txt` and returns `{"email", "password"}`
in plaintext. The existing tests call it with **no token** and expect
`200` (`tests/unit/test_web_app_auth.py:420-439`).

Impact: anyone who can reach the web port while the file still exists
gets full admin. The only current mitigations are the default loopback
bind (`web.bind` default `127.0.0.1`, `digital_twins/config/knobs.py:174`)
and the operator remembering to delete the file. Setting
`KB_WEB__BIND=0.0.0.0` (or a reverse proxy in front) turns this into
unauthenticated admin takeover. Any local process/user on the host can
also fetch it without file-system access.

Fix (pick one, in order of preference):

1. Delete `admin-credentials.txt` automatically on the first successful
   sign-in, and remove the endpoint.
2. If the recovery endpoint must stay, require a valid admin session
   (remove from `_AUTH_EXEMPT`, gate on `role == "admin"`), and document
   that it is a loopback-only recovery path.

### F-02 — HIGH: Real credentials committed in documentation / history

Gitleaks (working tree and `git` history) found live-looking secrets:

| File | Line | What |
|---|---|---|
| `docs/auth-posture-audit.md` | 53 | Neo4j password (`NEO4J_PASSWORD_DT=…`) |
| `docs/quick-win-q1-n1.patch` | 41, 47 | Neo4j password + Qdrant API key |
| `specs/025-multi-tenant/handoff.md` | 98 | API key (truncated in file) |

Present since commit `074e88ac` (191-commit scan). The audit doc itself
says the Neo4j value was the *original* random password and may be stale
— stale or not, **rotate both credentials now**, then purge the values
from the files and, if the repo is shared, from history
(`git filter-repo`). Do not rely on "it was rotated later" — the
Qdrant key was generated for this deployment and no rotation is recorded.

Related: `digital_twins/compose/docker-compose.yml:132` (and the root
`docker-compose.yml`) default `KB_NEO4J__PASSWORD` to the literal
`password` when `NEO4J_PASSWORD` is unset. Fail-fast instead: refuse to
start the stack without `NEO4J_PASSWORD` set to a non-default value.
The bundled compose also publishes the LLM (8000) and embedding (8080)
ports on all interfaces (`docker-compose.yml:27-28, 48-49`) — those
endpoints are unauthenticated by design, so bind them to loopback
unless remote access is intended.

### F-03 — MEDIUM: No throttling or lockout on credential endpoints

`POST /api/auth/signin` and `POST /signin` (`web/app.py:373-391`,
`web/server.py`) have no per-IP/per-account attempt limit, delay, or
lockout. The 100k-iteration PBKDF2 (`digital_twins/auth.py`) slows each
guess but does not stop a sustained online brute-force against a
loopback-exposed or proxied instance. Add a small in-process limiter
(e.g. exponential backoff after N failures, keyed by source IP + email)
or document a reverse-proxy rate-limit requirement before any public
exposure.

### F-04 — MEDIUM: Unbounded request-body read (memory DoS)

`_WebAppHandler._read_json_body` (`digital_twins/web/app.py:2224-2234`)
reads `int(Content-Length)` bytes with no cap. A client can declare a
huge `Content-Length` and force the server thread to buffer it. Cap at
1 MiB (no legitimate auth/API payload approaches this) and reject
larger values with `413` before reading.

### F-05 — LOW: No security response headers

`_send_bytes` (`digital_twins/web/app.py:2247-2252`) sets only
`Content-Type` / `Content-Length`. No `X-Content-Type-Options`,
`Content-Security-Policy`, `Referrer-Policy`, or `Cache-Control`.
Impact is low today (JSON API + Bearer tokens in headers, no cookies,
no CORS), but the static HTML UI makes CSP + `nosniff` cheap insurance.
Add them in `_send_bytes`.

### F-06 — LOW: Session token accepted via `?token=` query parameter

`_extract_token` (`digital_twins/web/app.py:2211-2222`) falls back to a
query-string token. Query strings leak into server/proxy logs and
browser history. Prefer header-only; if the query fallback is needed
for the UI, log-redact the parameter.

---

## 2. Checked and clean

- **Injection:** Bandit B608 hits are false positives — constant column
  lists (`scheduler/status.py:80`), a fixed `param IS NULL` / `param IS ?`
  fragment with bound parameters (`scheduler/schedules.py:136-141`), and
  migration table names from an internal constant list
  (`state/models.py:314-329`). Neo4j Cypher is parameterised everywhere
  except `neo4j_migration.py:77`, where the label comes from the same
  internal `_LEGACY_LABELS` constant.
- **Command execution:** no `shell=True`, `os.system`, `eval`, `exec`,
  `pickle` or unsafe `yaml.load` anywhere. All `subprocess` calls use
  argv lists with fixed binaries (`setup.py`, `sources/hermes.py`).
- **Auth primitives:** PBKDF2-HMAC-SHA256, 100k iterations, 16-byte
  random salts; `hmac.compare_digest` on every verification
  (`auth.py`, `tenant_service.py`, `mcp/auth.py`). Tokens are hashed at
  rest; 32-byte random session/personal tokens. MCP HTTP transport
  defaults to `127.0.0.1` and authenticates before dispatch
  (`mcp/http.py:135-180`). Tenant fail-closed checks present.
- **Path traversal:** `/static/*` decoding, `..` rejection and
  root-prefix check in `_serve_static` (`web/app.py:231-255`).
- **Secrets in code:** `IMAP4_SSL` used; no `verify=False`; health/LLM/
  embedding `urlopen` calls target operator-configured endpoints only
  (Bandit B310s are config-driven, not attacker input — acceptable).
  Research providers use HTTPS.
- **Dependencies:** `pip-audit` on the installed environment reports
  **no known vulnerabilities**. Re-run against `uv.lock` in CI.
- **Gitleaks false positives (test fixtures only):** `second-pw-456`,
  `svc-abcdef…` in `tests/` — synthetic values, no action.

## 3. Tool summary

| Tool | Result |
|---|---|
| Bandit 1.9.4 | 0 HIGH, 10 MEDIUM (all triaged above / false positives), 22 LOW (mostly `except: pass` and `subprocess` import notes) |
| pip-audit | No known vulnerabilities (installed env) |
| Gitleaks | 4 real findings in history (F-02); 4 test-fixture false positives |

## 4. Recommended order

1. **F-02** — rotate Neo4j + Qdrant credentials; purge from docs/history.
2. **F-01** — remove or admin-gate `/api/auth/credentials`; auto-delete
   the file on first sign-in.
3. **F-03, F-04** — sign-in throttling + body-size cap.
4. **F-02 compose defaults, F-05, F-06** — hardening pass; add Bandit +
   Gitleaks + `pip-audit` to CI so this stays green.
