# Holistic Security Scan & Review — digital-twins (redo)

- **Date:** 2026-12-28
- **Scope:** `main` at `0594563` (release 1.1.0), i.e. current HEAD after the
  EYWA-402 remediation (PR #15) and the 1.1.0 changes since it
  (`hermesprofiles` source, shared IMAP mail source, chunk-hash dedup,
  `docker/docker-compose.infra.yml`, `scripts/redeploy.sh`).
  `digital_twins/` + `scripts/` (17,172 LOC scanned by Bandit), both
  `docker-compose.yml` files, `Dockerfile`, `uv.lock`, `.github/workflows/`.
- **Tools:** Bandit 1.9.4, Gitleaks 8.30.1 (working tree + 470-commit
  history, `--log-opts=HEAD`), Trivy 0.77.0 (`fs`, vuln/secret/misconfig),
  pip-audit 2.10.1 (against a `uv export --all-extras --no-hashes` of
  `uv.lock`), manual review of auth/web/MCP/ingest and the post-1.0.0
  diff, plus a test run.
- **Verdict:** No HIGH findings. All five actionable findings from the
  2026-12-27 scan (F-01…F-05) are fixed and verified in code; F-06 was
  kept deliberately. The redo turns up one dependency bump worth doing
  (filelock/setuptools), one new compose default to fail-fast, and a few
  LOW hardening items. Nothing blocks release.

> Provenance note: the original report (`ca6e7bd`, 2026-12-27) lives only
> on `agent/security-compliance-architect/eywa-402`; it was never merged
> into `main`, which is why this redo is a new file rather than an edit.
> Secret values are **not reproduced** here — locations only.

---

## 1. Findings

### N-01 — MEDIUM: filelock 4.2.2 / setuptools 84.0.0 behind fixed releases

pip-audit against the full locked environment (`--all-extras`, i.e.
including the `local-embedding` and `mcp` extras) reports 11 advisories:

| Package | Locked | Fixed | Notes |
|---|---|---|---|
| filelock | 4.2.2 | 4.3.0 | 10 distinct CVEs (CVE-2026-144334 … -144405) |
| setuptools | 84.0.0 | 84.1.0 | GHSA-xmj3-9gf7-h52w |

Trivy agrees on the set (31 vuln rows: 5 MEDIUM, 26 LOW — all in
`filelock`/`setuptools`). Neither package is a direct dependency; both
arrive transitively (torch / mcp stacks). Two traps to avoid:

- `pip-audit --path pyproject.toml` (direct deps only) reports "No known
  vulnerabilities" — it does **not** see the transitive lock.
- The CI `security` gate runs Trivy at `HIGH,CRITICAL` + `ignore-unfixed`,
  so all-MEDIUM/LOW filelock rows pass it; the weekly sweep includes
  MEDIUM but is non-blocking (`exit-code: "0"`).

Fix: `uv lock --upgrade-package filelock --upgrade-package setuptools`,
re-run `pip-audit -r` the export and Trivy, commit the lock.

### N-02 — MEDIUM (new): Neo4j default password + all-interfaces ports in `docker/docker-compose.infra.yml`

The infra file added after 1.0.0 defaults `NEO4J_AUTH` to
`neo4j/change_me_now` (`docker/docker-compose.infra.yml:57`) and
publishes `7474:7474` / `7687:7687` on all interfaces (lines 43–44) —
while Qdrant in the same file is correctly loopback-bound
(`127.0.0.1:6333/6334`). The root compose files already went fail-fast
(`NEO4J_PASSWORD:?`, EYWA-402/F-02); this file did not. The default only
applies on first start, but a forgotten `.env` leaves a guessable
password on the LAN. Fix: `${NEO4J_AUTH:?NEO4J_AUTH must be set in .env}`
and `127.0.0.1:7474:7474` / `127.0.0.1:7687:7687` unless remote access
is intended.

### N-03 — LOW: MCP HTTP body read is uncapped (web fix not mirrored)

`digital_twins/mcp/http.py:196-198` reads `int(Content-Length)` bytes
with no cap — the same unbounded-read shape F-04 fixed in
`web/app.py` / `web/server.py` (1 MiB, 413 before reading). Low impact:
MCP defaults to `127.0.0.1:8770` and the body is read only after auth.
Apply the same `_MAX_JSON_BODY_BYTES` cap for consistency.

### N-04 — LOW: Reference Dockerfile runs as root

`Dockerfile` has no `USER` switch; `.trivyignore` already accepts this
(`DS-0002`, "non-root migration … needs a reviewed image change",
owner: Chief Engineer, EYWA-211). Also `python:3.11-slim` is a mutable
tag and `pip install --upgrade pip` is unpinned. Acceptable for a
reference image with a volume-mounted `/data`; revisit with the planned
non-root migration rather than as a separate fix.

### N-05 — LOW: CI actions not SHA-pinned; dispatch gitleaks download unchecked

`actions/checkout@v4`, `astral-sh/setup-uv@v5`,
`aquasecurity/trivy-action@v0.36.0`, `gitleaks/gitleaks-action@v2`,
`github/codeql-action/upload-sarif@v3` are all tag-pinned, and the
`workflow_dispatch` gitleaks download in `security.yml` is a bare
`curl -sSfL … | tar -xzf` with no checksum. `security.yml` sets least
permissions (`contents: read`, `security-events: write`); `ci.yml` sets
none (workflow default). All jobs run on the self-hosted `pop-os`
runner, so the exposure is modest, but SHA-pinning the actions and
adding a `sha256sum -c` for the dispatch tarball is cheap supply-chain
insurance. (This is the `ci-secure` checklist, applied lightly.)

### N-06 — INFO (new code, design note): `hermesprofiles` ingests every profile

The new built-in source reads **all** `state.db` files under
`$HERMES_HOME` (default first, then `profiles/<name>/`), read-only
(`mode=ro`), parameterised SQL, roles filtered to
user/assistant/system. That is the intended behaviour, but it means
every profile's sessions land in the same KB — scope by
`extra.profiles` if profiles belong to different people. No code
change needed; recorded so the behaviour is a choice, not a surprise.

---

## 2. Previous findings — verified fixed

| # | Was | Now |
|---|---|---|
| F-01 | Unauthenticated `GET /api/auth/credentials` | Removed from `_AUTH_EXEMPT`; requires bearer + `role == "admin"` (`web/app.py:506-562`); plaintext file auto-deleted on first sign-in (`web/app.py:485-487`). |
| F-02 | Real Neo4j/Qdrant secrets in docs + history; `password` compose default | History purged + rotated (EYWA-402, `70c2fea`); both compose files fail-fast (`NEO4J_PASSWORD:?`); LLM/embedding ports loopback-bound. Gitleaks history: 5 hits, all synthetic test fixtures (`second-pw-456`, `svc-abcdef…`, a spec example). |
| F-03 | No sign-in throttling | Per-(IP, email) exponential backoff, 429 + `Retry-After`, capped state (10k keys), in `web/app.py:122-175` and mirrored in `web/server.py:155-177`. Limitation: in-process only — resets on restart, per-process. |
| F-04 | Unbounded `Content-Length` read | 1 MiB cap, 413 before reading, in `web/app.py:2329-2341` and `web/server.py:193-201` (MCP is N-03). |
| F-05 | No security headers | `nosniff`, CSP, `Referrer-Policy: no-referrer`, `Cache-Control: no-store` in `_send_bytes` (`web/app.py:2377-2387`). |
| F-06 | `?token=` query fallback | **Kept deliberately** (`web/app.py:2308-2327`) for browser static-asset flows; header-first, `log_message` suppression prevents request-line echo. Acceptable as-is. |

---

## 3. Checked and clean

- **Bandit:** 0 HIGH, 10 MEDIUM, 23 LOW over 17,172 LOC. The 10 MEDIUM
  are the same two families as 2026-12-27: 7× B310 (`urlopen` on
  operator-configured endpoints — `health.py`, `ingest/embedding.py`,
  `ingest/entities.py`, `ingest/llm.py`, `setup.py`) and 3× B608
  (bound-parameter SQL / internal constant lists —
  `scheduler/schedules.py:136`, `scheduler/status.py:80`,
  `state/models.py:325`). No new test IDs appeared.
- **No** `shell=True` / `os.system` / `eval` / `exec` / `pickle` /
  `yaml.load` / `verify=False` anywhere in `digital_twins/` or
  `scripts/*.py`; subprocess calls use argv lists.
- **Auth primitives unchanged:** PBKDF2-HMAC-SHA256, `hmac.compare_digest`
  throughout (`auth.py`, `tenant_service.py`, `mcp/auth.py:95`); tokens
  hashed at rest; MCP HTTP defaults to `127.0.0.1:8770`, auth before
  dispatch, fail-closed on missing account.
- **IMAP (new):** `imaplib.IMAP4_SSL` on 993 with default TLS context,
  `max_unseen` capped at 200, header/text assembled by marker (not
  first-hit), failures logged instead of swallowed.
- **Pipeline dedup (new):** `hashlib.sha256` over whitespace-normalised
  chunk text; scroll lookup fail-open; `create_payload_index` errors
  swallowed only as "already exists". No security surface added.
- **Tests:** `uv run pytest -q --ignore=tests/integration/test_pypi_build.py`
  on `0594563` → **1729 passed, 8 skipped**.
- **Live CI on `0594563`:** `CI` and `security` both `success`
  (runs `52205384508` / `52205384540`).

## 4. Tool summary

| Tool | Result |
|---|---|
| Bandit 1.9.4 | 0 HIGH, 10 MEDIUM, 23 LOW (all triaged) |
| Gitleaks 8.30.1 | Tree: 4 hits, history (470 commits): 5 hits — all test fixtures |
| Trivy 0.77.0 | 31 vuln rows (5 MEDIUM, 26 LOW), all filelock/setuptools; 0 misconfigs |
| pip-audit (full lock, all extras) | 11 advisories: filelock 4.2.2→4.3.0, setuptools 84.0.0→84.1.0 |
| pytest | 1729 passed, 8 skipped (PyPI-build test excluded) |

## 5. Recommended order

1. **N-01** — bump `filelock` + `setuptools` in `uv.lock` (one commit).
2. **N-02** — fail-fast `NEO4J_AUTH` + loopback Neo4j ports in
   `docker/docker-compose.infra.yml`.
3. **N-03, N-05** — MCP body cap; SHA-pin actions + checksum the dispatch
   gitleaks tarball.
4. **N-04** — ride along with the planned non-root image migration
   (EYWA-211).
