# Live credential rotation runbook — EYWA-402 (Option 1, step 1)

Status as verified from the agent runtime on 2026-12-27 (no secret values recorded):

- `neo4j` container: auth enforced; `cypher-shell` with the current
  `NEO4J_AUTH` value returns `ok`. The live password equals the
  `KB_NEO4J__PASSWORD` held by the `digital-twins` consumer container.
  No 20+ character token from the historical copies of
  `docs/auth-posture-audit.md`, `docs/quick-win-q1-n1.patch`, and
  `specs/025-multi-tenant/handoff.md` (commit `074e88ac`) equals the live
  value — consistent with the live password having been set independently
  of the committed one, but this does **not** prove the committed value
  was ever invalidated on other hosts, so rotation is still required.
- `qdrant` container: **no API key enforced** — `GET /collections` on
  `127.0.0.1:6333` answers unauthenticated, and it is bound
  `0.0.0.0:6333-6334` (not loopback-only). The `digital-twins` container
  sets no `KB_QDRANT__API_KEY` — enforcement is new, not just rotation.
  The committed `QDRANT_DT_API_KEY` value is therefore not the live
  enforcement key; the exposure is that the vector store is currently
  open, not that a live key leaks.
- `keyva-webapp` (`keyva-webapp-keyva-webapp-1`): a **missed consumer**
  in the first draft. Its `KEYVA_GRAPH_NEO4J_PASSWORD` equals the live
  Neo4j password, and it reads Qdrant at `http://127.0.0.1:6333`
  (collection `kb-keyva`) with no API key. Rotating Neo4j and enforcing
  a Qdrant key breaks KeyVA graph/Qdrant access until its env is updated
  and it is recreated (compose labels present, host network,
  `unless-stopped`). The KeyVA code DOES honor a Qdrant key:
  `keyva_webapp/services/vector.py` reads the `[graph]` `qdrant_api_key`
  via `KEYVA_GRAPH_<KEY>` env override (`KEYVA_GRAPH_QDRANT_API_KEY`),
  and `QdrantClient` is constructed with it when non-empty. But
  `keyva-webapp/docker-compose.yml` does not pass that variable yet, and
  the app's `[graph]` section has no value — so the compose file must
  gain `- KEYVA_GRAPH_QDRANT_API_KEY=${KEYVA_GRAPH_QDRANT_API_KEY:-}`,
  the var must be set in the app's `.env`, and the container recreated
  before enforcement, or KeyVA graph/Qdrant access breaks.
- Reproducibility, corrected: `qdrant` **is** compose-managed — via
  `docker-compose.infra.yml` only (`QDRANT__SERVICE__API_KEY` is defined
  there, not in the base `docker-compose.yml`). Recreate with
  `-f docker-compose.infra.yml`. `digital-twins` has no compose labels
  (host network, `unless-stopped`, 10 bind mounts), so its recreate is
  manual only: snapshot its env first with a masked `docker inspect`
  (names + booleans only), then recreate. `neo4j` is also
  compose-managed (infra file).
- Agent runtime can reach Docker, but cannot read/write the host deploy
  definitions (`/home/terry/projects/personal-kb/docker/` is not
  writable) and has no OpenBao client. Server-only rotation would break
  the live consumers, so rotation must be run host-side. **Do not run
  `git filter-repo` until rotation below is confirmed.**

## Exact host-side steps (Terry)

```bash
# 1. Generate new values, stored only in the host .env / OpenBao — never in git.
NEW_NEO4J_PW="$(openssl rand -hex 32)"
NEW_QDRANT_KEY="$(openssl rand -hex 32)"

# 2. Rotate Neo4j: current password comes from the container env
#    (never printed); the new value is passed via -e, never in argv.
docker exec -e NEW="$NEW_NEO4J_PW" neo4j sh -c \
  'PW="${NEO4J_AUTH#*/}"; cypher-shell -u neo4j -p "$PW" \
     "ALTER USER neo4j SET PASSWORD '\''$NEW'\'';"'
#    Confirm with the new value (env-passed, not in argv):
docker exec -e NEW="$NEW_NEO4J_PW" neo4j sh -c \
  'cypher-shell -u neo4j -p "$NEW" "RETURN 1 AS ok;"'  # expect: ok / 1

# 3. Enforce + rotate Qdrant: run the patched script
#    scripts/rotate-eywa-402.sh --qdrant  (uses docker-compose.infra.yml,
#    the only file defining QDRANT__SERVICE__API_KEY; it also verifies
#    401 unauthenticated). Then set KB_QDRANT__API_KEY=${NEW_QDRANT_KEY}
#    (new — digital-twins has none today) and
#    KB_NEO4J__PASSWORD=${NEW_NEO4J_PW} on digital-twins and recreate it
#    manually (no compose labels: snapshot its env first with a masked
#    'docker inspect', names + booleans only).

# 4. Propagate to every consumer, including KeyVA: add
#    KEYVA_GRAPH_QDRANT_API_KEY to keyva-webapp/docker-compose.yml
#    (its code honors it; the compose file does not pass it yet), set
#    KEYVA_GRAPH_NEO4J_PASSWORD and KEYVA_GRAPH_QDRANT_API_KEY in the
#    app's .env, and recreate it:
#      cd keyva-ontology/keyva-webapp && docker compose up -d --wait keyva-webapp
#    Then host .env files, OpenBao secret/data/keyva/qdrant-dt-api-key,
#    kb.local.yml (neo4j password there is already empty — harmless
#    no-op). Then run scripts/rotate-eywa-402.sh --finish (default
#    health probe http://127.0.0.1:8092/health) — it verifies Neo4j,
#    Qdrant, digital-twins, and KeyVA with in-container auth probes, not
#    Qdrant alone. Only after it passes, reply 'rotated'.

# 5. Only after 1-4 verified: on a full clone of origin/main,
#    git filter-repo --replace-text <file with the old values>,
#    force-push, re-clone, and verify: gitleaks git --log-opts="--all"
#    reports no historical hits.
```
