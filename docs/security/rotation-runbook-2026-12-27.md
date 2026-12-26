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
  `127.0.0.1:6333` answers unauthenticated. The `digital-twins` container
  sets no `KB_QDRANT__API_KEY`. The committed `QDRANT_DT_API_KEY` value
  is therefore not the live enforcement key; the exposure is that the
  vector store is currently open, not that a live key leaks.
- Agent runtime can reach Docker, but cannot read/write the host deploy
  definitions (`/home/terry/projects/personal-kb/docker/` is not
  writable; `neo4j`/`qdrant`/`digital-twins` have no compose labels, so
  their recreations cannot be reproduced safely) and has no OpenBao
  client. Server-only rotation would break the live consumer, so
  rotation must be run host-side. **Do not run `git filter-repo` until
  rotation below is confirmed.**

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

# 3. Enforce + rotate Qdrant: set QDRANT__SERVICE__API_KEY in the
#    qdrant service definition, recreate qdrant, then set
#    KB_QDRANT__API_KEY=${NEW_QDRANT_KEY} and KB_NEO4J__PASSWORD=${NEW_NEO4J_PW}
#    on the digital-twins service and recreate it. Verify:
#      curl -s -H "api-key: $NEW_QDRANT_KEY" http://127.0.0.1:6333/collections
#      curl -s http://127.0.0.1:6333/collections   # must now be 401

# 4. Propagate to every consumer: host .env files, OpenBao
#    secret/data/keyva/qdrant-dt-api-key, kb.local.yml — then confirm the
#    digital-twins container authenticates (neo4j query + qdrant search).

# 5. Only after 1-4 verified: on a full clone of origin/main,
#    git filter-repo --replace-text <file with the old values>,
#    force-push, re-clone, and verify: gitleaks git --log-opts="--all"
#    reports no historical hits.
```
