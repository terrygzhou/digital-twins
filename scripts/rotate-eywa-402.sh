#!/usr/bin/env bash
# EYWA-402 — host-side live credential rotation (Option 1, steps 1-4).
# Source: docs/security/rotation-runbook-2026-12-27.md
#
# Usage:
#   ./rotate-eywa-402.sh            # generate values + rotate Neo4j, then STOP
#                                   #   for the manual consumer recreates
#   ./rotate-eywa-402.sh --qdrant   # recreate qdrant from the infra compose
#                                   #   file with the new API key, then verify
#   ./rotate-eywa-402.sh --finish   # full post-rotation verification:
#                                   #   Neo4j + Qdrant + digital-twins + KeyVA
#
# Safety:
#   * New values live only in shell variables and in a 0600 local file
#     (rotate-eywa-402.env, by default). Never commit that file.
#   * The Neo4j new password is passed via `docker exec -e`, never in argv.
#   * Re-run guard: if $ENV_FILE already exists the rotate mode refuses to
#     run — it is the only copy of the new values, and the container env
#     still holds the OLD Neo4j password, so a second run would fail at
#     ALTER USER after destroying the only copy. Delete/move the file only
#     after --finish passes and the values are in your vault.
#   * This script does NOT run git filter-repo / force-push. That is gated
#     on confirmed rotation and is done by the Security & Compliance
#     Architect after Terry replies "rotated".
set -euo pipefail

ENV_FILE="${ROTATE_ENV_FILE:-$(pwd)/rotate-eywa-402.env}"
QDRANT_URL="${QDRANT_URL:-http://127.0.0.1:6333}"
# personal-kb docker dir (host-side only; override if the checkout moves).
PERSONAL_KB_DOCKER_DIR="${PERSONAL_KB_DOCKER_DIR:-/home/terry/projects/personal-kb/docker}"
MODE="rotate"

usage() {
  sed -n '2,17p' "$0"; echo "Usage: $0 [--qdrant|--finish]"
}

case "${1:-}" in
  "" ) MODE="rotate" ;;
  --qdrant ) MODE="qdrant" ;;
  --finish ) MODE="finish" ;;
  -h|--help ) usage; exit 0 ;;
  * ) echo "Usage: $0 [--qdrant|--finish]" >&2; exit 2 ;;
esac

for cmd in docker curl openssl; do
  command -v "$cmd" >/dev/null || { echo "ERROR: missing required command: $cmd" >&2; exit 1; }
done

# Load the stored new values without printing them. Fails if missing.
load_env_file() {
  [ -f "$ENV_FILE" ] || { echo "ERROR: $ENV_FILE not found — run without arguments first." >&2; exit 1; }
  # shellcheck disable=SC1090
  set -a; . "$ENV_FILE"; set +a
  : "${NEW_NEO4J_PW:?missing NEW_NEO4J_PW in $ENV_FILE}"
  : "${NEW_QDRANT_KEY:?missing NEW_QDRANT_KEY in $ENV_FILE}"
}

# Boolean-only check: is $2's value present in $1's container env as NAME=?
# Prints OK / MISMATCH only — never the value. Returns 0/1.
container_env_matches() {
  local container="$1" name="$2" want="$3"
  local got
  got="$(docker inspect "$container" --format '{{range .Config.Env}}{{println .}}{{end}}' 2>/dev/null \
         | sed -n "s/^${name}=//p" | head -n1)"
  if [ -n "$got" ] && [ "$got" = "$want" ]; then
    echo "    OK: $container $name matches the rotated value"
    return 0
  fi
  echo "ERROR: $container $name does not match the rotated value (or is unset)" >&2
  return 1
}

if [ "$MODE" = "qdrant" ]; then
  load_env_file
  # The API key is defined ONLY in docker-compose.infra.yml (the base
  # docker-compose.yml has no QDRANT__SERVICE__API_KEY). Editing the base
  # file alone changes nothing. Recreate must use the infra file.
  [ -f "$PERSONAL_KB_DOCKER_DIR/docker-compose.infra.yml" ] || {
    echo "ERROR: $PERSONAL_KB_DOCKER_DIR/docker-compose.infra.yml not found" >&2; exit 1; }
  command -v docker >/dev/null && docker compose version >/dev/null 2>&1 \
    || { echo "ERROR: docker compose v2 plugin not available" >&2; exit 1; }
  echo "==> Recreating qdrant with the new API key (infra compose file)..."
  # Value passed via environment, never in argv or echoed.
  ( cd "$PERSONAL_KB_DOCKER_DIR" \
    && QDRANT__SERVICE__API_KEY="$NEW_QDRANT_KEY" \
       docker compose -f docker-compose.infra.yml up -d qdrant )
  echo "==> Verifying Qdrant enforces the new API key..."
  curl -fsS -H "api-key: $NEW_QDRANT_KEY" "$QDRANT_URL/collections" >/dev/null \
    && echo "    OK: authenticated request succeeded" \
    || { echo "ERROR: authenticated Qdrant request failed" >&2; exit 1; }
  code="$(curl -s -o /dev/null -w '%{http_code}' "$QDRANT_URL/collections")"
  [ "$code" = "401" ] || { echo "ERROR: unauthenticated Qdrant request returned HTTP $code (expected 401)" >&2; exit 1; }
  echo "    OK: unauthenticated request returned 401"
  echo "Qdrant done. Next: recreate digital-twins (KB_QDRANT__API_KEY +"
  echo "KB_NEO4J__PASSWORD) and KeyVA (KEYVA_GRAPH_NEO4J_PASSWORD, plus a"
  echo "Qdrant-key env if the KeyVA image honors one), then run --finish."
  exit 0
fi

if [ "$MODE" = "finish" ]; then
  load_env_file
  rc=0
  echo "==> 1/4 Neo4j accepts the new password..."
  docker exec -e NEW="$NEW_NEO4J_PW" neo4j sh -c \
    'cypher-shell -u neo4j -p "$NEW" "RETURN 1 AS ok;"' \
    | grep -q 'ok' && echo "    OK: Neo4j accepts the new password" \
    || { echo "ERROR: Neo4j verification failed" >&2; rc=1; }
  echo "==> 2/4 Qdrant enforces the new API key..."
  if curl -fsS -H "api-key: $NEW_QDRANT_KEY" "$QDRANT_URL/collections" >/dev/null; then
    echo "    OK: authenticated request succeeded"
  else
    echo "ERROR: authenticated Qdrant request failed" >&2; rc=1
  fi
  code="$(curl -s -o /dev/null -w '%{http_code}' "$QDRANT_URL/collections")"
  if [ "$code" = "401" ]; then
    echo "    OK: unauthenticated request returned 401"
  else
    echo "ERROR: unauthenticated Qdrant request returned HTTP $code (expected 401)" >&2; rc=1
  fi
  echo "==> 3/4 digital-twins env matches the rotated values..."
  container_env_matches digital-twins KB_NEO4J__PASSWORD "$NEW_NEO4J_PW" || rc=1
  container_env_matches digital-twins KB_QDRANT__API_KEY "$NEW_QDRANT_KEY" || rc=1
  echo "==> 4/4 KeyVA env matches the rotated Neo4j password..."
  container_env_matches keyva-webapp-keyva-webapp-1 KEYVA_GRAPH_NEO4J_PASSWORD "$NEW_NEO4J_PW" || rc=1
  if [ -n "${KEYVA_HEALTH_URL:-}" ]; then
    curl -fsS -o /dev/null "$KEYVA_HEALTH_URL" \
      && echo "    OK: KeyVA health probe $KEYVA_HEALTH_URL responded" \
      || { echo "ERROR: KeyVA health probe $KEYVA_HEALTH_URL failed" >&2; rc=1; }
  else
    echo "    (skip: set KEYVA_HEALTH_URL to also probe the KeyVA HTTP surface)"
  fi
  [ "$rc" = "0" ] || { echo "FAIL: one or more --finish checks failed" >&2; exit 1; }
  echo
  echo "ALL CHECKS PASSED. Remaining manual propagation (host .env files,"
  echo "OpenBao secret/data/keyva/qdrant-dt-api-key, kb.local.yml — neo4j"
  echo "password there is already empty, so propagation is harmless) is"
  echo "yours; then reply 'rotated' — only then does the worker rewrite"
  echo "git history. $ENV_FILE may then be moved/deleted."
  exit 0
fi

# ---- rotate mode ----
# Re-run guard: the env file is the only copy of the new values. Never
# overwrite it before rotation has been verified, and never run twice
# against a container whose env still holds the old password.
if [ -e "$ENV_FILE" ]; then
  echo "ERROR: $ENV_FILE already exists — refusing to overwrite the only" >&2
  echo "copy of the new values. If rotation already happened, run" >&2
  echo "--finish first; move/delete the file only after it passes." >&2
  exit 1
fi

echo "This will rotate the LIVE Neo4j password and generate a new Qdrant key."
echo "The current Neo4j password is read from the container env (never printed)."
read -r -p "Type 'yes' to continue: " answer
[ "$answer" = "yes" ] || { echo "Aborted."; exit 1; }

echo "==> Generating new values (stored only in $ENV_FILE, mode 0600)..."
NEW_NEO4J_PW="$(openssl rand -hex 32)"
NEW_QDRANT_KEY="$(openssl rand -hex 32)"
umask 077
printf 'NEW_NEO4J_PW=%s\nNEW_QDRANT_KEY=%s\n' "$NEW_NEO4J_PW" "$NEW_QDRANT_KEY" > "$ENV_FILE"
chmod 600 "$ENV_FILE"

echo "==> Rotating Neo4j password..."
docker exec -e NEW="$NEW_NEO4J_PW" neo4j sh -c \
  'PW="${NEO4J_AUTH#*/}"; cypher-shell -u neo4j -p "$PW" \
     "ALTER USER neo4j SET PASSWORD '\''$NEW'\'';"'

echo "==> Verifying Neo4j with the new password..."
docker exec -e NEW="$NEW_NEO4J_PW" neo4j sh -c \
  'cypher-shell -u neo4j -p "$NEW" "RETURN 1 AS ok;"' \
  | grep -q 'ok' && echo "    OK: Neo4j accepts the new password" \
  || { echo "ERROR: Neo4j verification failed" >&2; exit 1; }

cat <<EOF

Neo4j rotated. STOP here — recreate the consumers host-side, in order:

  1. Qdrant (compose-managed, reproducible): run this script with
     --qdrant. It uses $PERSONAL_KB_DOCKER_DIR/docker-compose.infra.yml
     (the only file defining QDRANT__SERVICE__API_KEY) — do NOT edit
     the base docker-compose.yml for this. Note: qdrant is bound
     0.0.0.0:6333-6334, not loopback-only; key enforcement closes
     unauthenticated access, but tightening the bind is a separate fix.
  2. digital-twins (no compose labels, host network, 10 bind mounts —
     manual recreate only): snapshot its current env first with a
     masked 'docker inspect' (names + booleans only), then set
     KB_QDRANT__API_KEY=NEW_QDRANT_KEY (new — it had none) and
     KB_NEO4J__PASSWORD=NEW_NEO4J_PW and recreate it.
  3. KeyVA (keyva-webapp-keyva-webapp-1; compose labels present, host
     network, unless-stopped): it shares the live Neo4j password via
     KEYVA_GRAPH_NEO4J_PASSWORD and reads Qdrant at 127.0.0.1:6333 with
     NO API key today. Update KEYVA_GRAPH_NEO4J_PASSWORD, and if the
     KeyVA image honors a Qdrant-key env var, set it to NEW_QDRANT_KEY
     (otherwise Qdrant enforcement breaks KeyVA graph/Qdrant access —
     patch the image first). Recreate it via its compose project.
  4. Propagate both values to host .env files, OpenBao
     secret/data/keyva/qdrant-dt-api-key, and kb.local.yml (neo4j
     password there is already empty — harmless no-op).
  5. Run this script with --finish (set KEYVA_HEALTH_URL to also probe
     KeyVA) to verify Neo4j, Qdrant, digital-twins, and KeyVA.
  6. Reply 'rotated' — only then does the worker rewrite git history.

New values are in $ENV_FILE (0600). Do not commit it.
EOF
