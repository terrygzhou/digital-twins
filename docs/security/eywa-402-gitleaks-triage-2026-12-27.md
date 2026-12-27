# EYWA-402 — Historical `generic-api-key` triage (2026-12-27)

Scope: the 10 findings reported by the `security` workflow's gitleaks job
(full-history scan, `fetch-depth: 0`) on run
[52030788324](https://github.com/terrygzhou/digital-twins/actions/runs/52030788324)
(head `98beade`, PR #15). Reproduced locally with gitleaks 8.30.1
(`gitleaks detect --source .`): **476 commits, 10 findings — identical set**.
Secret values are **not** reproduced here; findings are identified by
location and by the first 12 hex chars of the SHA-256 of the matched value
(`sha256[:12]`) so Terry can match them against a local gitleaks report.

Result: **5 findings are real credentials (3 distinct values) → rotate +
history purge. 5 findings are test fixtures / a false positive (4 distinct
values) → allowlisted by fingerprint in gitleaks.toml. Nothing
unclassified was allowlisted.**

## Classification

| # | Location | Commit / date | Value ID | Class | Evidence (values redacted) | Action |
|---|---|---|---|---|---|---|
| 1 | `.pi/fabric/mesh/state.json:73` | `0b1ea51` 2026-08-28 | `78db48af427a` | **REAL (treat as credential)** | 86-char high-entropy token used as both JSON key and `"key"` field in pi fabric runtime state (session metadata). File was untracked later (`4cb432a` "untrack pi runtime state") and is absent at HEAD — history only. Shape is credential-like, not a UUID/placeholder; cannot prove it is a non-secret session ID from context alone. | Join `filter-repo` replace-text; invalidate/rotate the fabric token if it is still live. Do **not** allowlist. |
| 2 | `docs/auth-posture-audit.md:53` | `074e88a` 2026-11-17 | `6dd239d1ac47` | **REAL** | Documented verbatim as the `.env` `NEO4J_PASSWORD_DT` — "the **original** random password", superseded by `dt-neo4j`. Still present at HEAD. | Replace-text; Neo4j password rotation (covered by Terry's rotation). Do **not** allowlist. |
| 3 | `docs/quick-win-q1-n1.patch:41` | `074e88a` 2026-11-17 | `6dd239d1ac47` | **REAL** (same value as #2) | Removed line (`-NEO4J_PASSWORD_DT=…`) of the patch that replaced the original password with `dt-neo4j`. Same literal → one replace-text entry covers #2 and #3. | Replace-text. Do **not** allowlist. |
| 4 | `docs/quick-win-q1-n1.patch:47` | `074e88a` 2026-11-17 | `d888970a7b4d` | **REAL** | 64-char `QDRANT_DT_API_KEY`, header comment: "Generated QDRANT_DT_API_KEY (already registered in openbao …)". Live Qdrant key for `qdrant-dt`. Still present at HEAD. | Replace-text; Qdrant key rotation (Terry's rotation). Do **not** allowlist. |
| 5 | `specs/006-web-app/tasks.md:54` | `ce1df6a` 2026-08-29 | `16cb6be7171b` | **FALSE POSITIVE** | 18-char lowercase slash-separated identifier (11 letters + `/` + 6 letters, no digits, no case mix, no entropy) in spec prose: "Wrap all Qdrant access: … → 502/503". Not a credential format. Still at HEAD (same line). | Allowlisted by fingerprint in gitleaks.toml. |
| 6 | `specs/006-web-app/tasks.md:54` | `74b9e62` 2026-08-29 | `16cb6be7171b` | **FALSE POSITIVE** (same value as #5) | Earlier commit of the same spec line. | Allowlisted by fingerprint in gitleaks.toml. |
| 7 | `specs/025-multi-tenant/handoff.md:98` | `020216b` 2026-11-16 | `d888970a7b4d` | **REAL** (same value as #4) | Live `curl -H "api-key: …"` example against Qdrant on `:6335`. Still present at HEAD. | Replace-text; Qdrant key rotation. Do **not** allowlist. |
| 8 | `tests/integration/test_cli_signup.py:84` | `c43b3fb` 2026-08-29 | `6b812a94acc8` | **TEST FIXTURE** | 13-char `--password` for `second@example.com` in a signup integration test against a tmp state dir. No backend, never live. Still at HEAD. | Allowlisted by fingerprint in gitleaks.toml. |
| 9 | `tests/integration/test_status_server_auth.py:37` | `98c646d` 2026-08-29 | `edd59d60ef49` | **TEST FIXTURE** | `_SERVICE_TOKEN` (36 chars) injected only via `monkeypatch.setenv(_SERVICE_TOKEN_ENV, …)` into an in-process test server. Never set on live infra by this test. Still at HEAD. | Allowlisted by fingerprint in gitleaks.toml. |
| 10 | `tests/integration/test_web_server.py:202` | `a0bc324` 2026-08-29 | `6b812a94acc8` | **TEST FIXTURE** (same value as #8) | Same 13-char signup password for `second@example.com`, web-server variant. Still at HEAD. | Allowlisted by fingerprint in gitleaks.toml. |

## What this commit does / does not do

- **Does:** adds `gitleaks.toml` (default ruleset + the 5 fingerprint
  allowlists above, each with rationale), the cleanup pre-step in
  `.github/workflows/security.yml`, and pins `GITLEAKS_VERSION: 8.30.1` /
  `GITLEAKS_CONFIG: gitleaks.toml` there — the action's bundled gitleaks
  8.24.3 ignores `commits`+`fingerprints` allowlists and auto-detects only
  `gitleaks.toml` (verified locally on both versions; 8.30.1 finds the
  identical 10 pre-config findings). Expected result: gitleaks reports
  **5 findings** (the real ones, #1–#4, #7) and zero
  test-fixture/false-positive findings.
- **Does not:** rotate any live credential, rewrite history, or touch PR #15.
  Those stay Terry-gated, in Mission Control's revised order:
  rotate live → history purge → re-run `security`.

## History purge — replace-text (Terry-gated, do not commit the real file)

`git filter-repo --replace-text` needs the **literal** values, so the real
replace-text file must be generated privately from a local gitleaks JSON
report and must **never be committed**. A redacted template is provided at
`docs/security/eywa-402-filter-repo-replace-text.template` — it lists the
three real values by `sha256[:12]` with `==>REDACTED` replacements and
generation instructions. One entry per distinct value (Neo4j `6dd239d1ac47`,
Qdrant `d888970a7b4d`, fabric state `78db48af427a`) covers all five real
findings, since #2/#3 and #4/#7 share literals.

After the purge, `security` should report **0 findings** on a fresh
`workflow_dispatch` run — that green is the rotation/purge confirmation,
not a precondition for rotation.
