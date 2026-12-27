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
#   ./rotate-eywa-402.sh --gap3     # READ-ONLY Gap 3 verification (no
#                                   #   rotation, no mutation): boolean-only
#                                   #   checks that the shared
#                                   #   DT_SERVICE_TOKEN is retired and the
#                                   #   install-tenant empty-store fallback
#                                   #   is no longer reachable. See
#                                   #   docs/security/gap3-tenant-isolation-
#                                   #   2026-12-27.md for the migration.
#
# Safety:
#   * New values live only in shell variables and in a 0600 local file
#     (rotate-eywa-402.env, by default). Never commit that file.
#   * The Neo4j new password is passed via `docker exec -e`, never in argv.
#   * Re-run guard (two layers, both before generating anything):
#       1. if $ENV_FILE already exists, refuse — it is the only copy of
#          the new values, and the container env still holds the OLD
#          Neo4j password, so a second run would fail at ALTER USER
#          after destroying the only copy.
#       2. if Neo4j already REJECTS the container-env password
#          (NEO4J_AUTH), refuse — that means rotation already happened.
#          Delete/move the file only after --finish passes and the
#          values are in your vault.
#   * Revert path (printed on any Neo4j failure): the pre-rotation value
#     still sits in the neo4j container env (NEO4J_AUTH). Re-ALTER the
#     password back to that env value with `docker exec -e` (never in
#     argv) — do not recreate neo4j from a stale .env first.
#   * Qdrant bind (Gap 1, 2026-12-27): qdrant is currently published
#     0.0.0.0:6333-6334, so any LAN/tailnet host can read every
#     collection. The infra compose file must bind loopback only:
#       - "127.0.0.1:6333:6333"
#       - "127.0.0.1:6334:6334"
#     (BOTH docker-compose.infra.yml AND docker-compose.yml — the
#     base file's qdrant service is the one actually running today,
#     config_files label; --qdrant renders the infra file and refuses
#     unless the rendered bind is loopback.) The API key below closes
#     unauthenticated access; it is an INSTANCE-WIDE key, not tenant
#     isolation — every consumer shares one key, so a key holder can
#     still read any collection. Tenant isolation is the 025
#     collection/DB scoping, which is a separate workstream.
#   * KeyVA propagation (verified 2026-12-27 against the app code):
#     keyva-webapp-keyva-webapp-1 shares the live Neo4j password via
#     KEYVA_GRAPH_NEO4J_PASSWORD and reads Qdrant (collection kb-keyva)
#     with no key. Its code honors KEYVA_GRAPH_QDRANT_API_KEY
#     (keyva_webapp/services/vector.py `_graph_cfg("qdrant_api_key")`),
#     but docker-compose.yml does NOT pass that variable yet — the
#     compose file must gain
#       - KEYVA_GRAPH_QDRANT_API_KEY=${KEYVA_GRAPH_QDRANT_API_KEY:-}
#     before the new key can reach the app. Set both vars in its .env,
#     recreate via its compose project, then --finish probes it.
#   * This script does NOT run git filter-repo / force-push. That is gated
#     on confirmed rotation and is done by the Security & Compliance
#     Architect after Terry replies "rotated".
#   * Gap 3 — shared service token reads personal-kb (live-verified
#     2026-12-27, Mission Control addendum): DT_SERVICE_TOKEN (tenant 1)
#     + tenant 1's ("","") stores + qdrant_collection=personal_kb made
#     kb_search identical for the shared and tenant-2 tokens. Fix is
#     TWO parts, both Terry-gated before they are live:
#       (a) CODE (fail-closed fallback, see gap3 doc): an empty
#           tenant_stores[0] must return
#           {"ok": false, "error": {"code": "tenant_store_unbound"}}
#           instead of falling back to the config-default collection —
#           in dispatch._kb_search_body / _kb_chat_body,
#           web/app.py _handle_kb_search / chat, and the
#           _resolve_qdrant_factory "" path. The config-default
#           collection (personal_kb, pinned in health.py) is a tenant's
#           private collection, never a safe install fallback.
#       (b) CONFIG MIGRATION: retire DT_SERVICE_TOKEN (see the
#           --gap3 mode below + gap3 doc §2). Per-tenant tokens already
#           exist (CLI: digital-twins tenant service-token create
#           --slug <slug>). Bridge consumers move to the per-tenant
#           token for their tenant; a search-only scope is a separate
#           code change (tenant_service_tokens has no scope column).
#     --gap3 (below) verifies (a)+(b) read-only; it mutates nothing.
#     KeyVA scoped access: separate sub-plan in the gap3 doc §4 —
#     do NOT rotate keyva-webapp's shared Neo4j password outside the
#     EYWA-402 window (this script's rotate mode is that window).
set -euo pipefail

ENV_FILE="${ROTATE_ENV_FILE:-$(pwd)/rotate-eywa-402.env}"
QDRANT_URL="${QDRANT_URL:-http://127.0.0.1:6333}"
# personal-kb docker dir (host-side only; override if the checkout moves).
PERSONAL_KB_DOCKER_DIR="${PERSONAL_KB_DOCKER_DIR:-/home/terry/projects/personal-kb/docker}"
DT_CONTAINER="${DIGITAL_TWINS_CONTAINER:-digital-twins}"
KEYVA_CONTAINER="${KEYVA_CONTAINER:-keyva-webapp-keyva-webapp-1}"
KEYVA_DIR="${KEYVA_DIR:-/home/terry/projects/keyva-ontology/keyva-webapp}"
KEYVA_HEALTH_URL="${KEYVA_HEALTH_URL:-http://127.0.0.1:8092/health}"
MODE="rotate"

usage() {
  sed -n '2,87p' "$0"; echo "Usage: $0 [--qdrant|--finish|--gap3]"
}

case "${1:-}" in
  "" ) MODE="rotate" ;;
  --qdrant ) MODE="qdrant" ;;
  --finish ) MODE="finish" ;;
  --gap3 ) MODE="gap3" ;;
  -h|--help ) usage; exit 0 ;;
  * ) echo "Usage: $0 [--qdrant|--finish|--gap3]" >&2; exit 2 ;;
esac

# --gap3 is read-only and must not require docker/curl/openssl.
if [ "$MODE" = "gap3" ]; then
  # 1) Shared DT_SERVICE_TOKEN still present in any container env?
  #    Boolean-only (names, never values). DIGITAL_TWINS_CONTAINER is
  #    used here; the default digital-twins container runs host-network
  #    so its env is the surface that matters.
  echo "==> Gap 3 / 1: shared DT_SERVICE_TOKEN present in container env?"
  if docker inspect "$DT_CONTAINER" --format '{{range .Config.Env}}{{println .}}{{end}}' 2>/dev/null \
       | grep -q '^DT_SERVICE_TOKEN='; then
    echo "    FAIL: $DT_CONTAINER still carries DT_SERVICE_TOKEN — migrate consumers (gap3 doc §2) and recreate without it"
  else
    echo "    OK: DT_SERVICE_TOKEN not set in $DT_CONTAINER env"
  fi
  # 2) Same check on the KeyVA consumer (it should never hold a DT token).
  if docker inspect "$KEYVA_CONTAINER" --format '{{range .Config.Env}}{{println .}}{{end}}' 2>/dev/null \
       | grep -q '^DT_SERVICE_TOKEN='; then
    echo "    FAIL: $KEYVA_CONTAINER carries DT_SERVICE_TOKEN"
  else
    echo "    OK: DT_SERVICE_TOKEN not set in $KEYVA_CONTAINER env"
  fi
  # 3) Code check: empty-store fallback still present in the read paths?
  #    These greps flag the vulnerable pattern in the working tree; a
  #    clean tree after the fail-closed patch returns no matches.
  echo "==> Gap 3 / 2: empty-store -> config-default fallback still in code?"
  rc=0
  if grep -rn 'or qdrant_collection(ctx\.config)\|or qdrant_collection(self\.server\.config)' \
       digital_twins/mcp/dispatch.py digital_twins/web/app.py 2>/dev/null; then
    echo "    FAIL: fallback pattern still present (above) — patch per gap3 doc §1"
    rc=1
  else
    echo "    OK: no empty-store -> config-default fallback in dispatch.py / web/app.py"
  fi
  # 4) Ingest-side: "" collection must not reach the Qdrant factory
  #    silently (it falls back to the config default inside the factory).
  #    The guard pattern is specific to _resolve_qdrant_factory's body,
  #    not a bare `if collection:` elsewhere in the file.
  if sed -n '/^def _resolve_qdrant_factory/,/^def _resolve_write_channel_scope/p' \
       digital_twins/mcp/dispatch.py 2>/dev/null \
     | grep -q 'if collection:'; then
    echo "    NOTE: _resolve_qdrant_factory still treats empty collection as 'use config default' — see gap3 doc §1.3"
    rc=1
  fi
  [ "$rc" = "0" ] || echo "Gap 3 NOT closed — see docs/security/gap3-tenant-isolation-2026-12-27.md"
  exit "$rc"
fi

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

# In-container auth probe: run the Python snippet inside $1 with the
# rotated values injected via `docker exec -e` (never argv). The snippet
# must exit 0 only when it actually authenticated and read something
# back — env-match alone is not authentication.
auth_probe() { # <container> <label> <python-snippet>
  if docker exec -e NEW_NEO4J_PW="$NEW_NEO4J_PW" -e NEW_QDRANT_KEY="$NEW_QDRANT_KEY" \
       "$1" python3 -c "$3" >/dev/null 2>&1; then
    echo "    OK: $2 authenticated with the rotated values"
  else
    echo "ERROR: $2 auth probe failed" >&2
    return 1
  fi
}

# Shared snippet: Neo4j RETURN 1 + Qdrant list_collections, both with the
# env-injected rotated values (container-local URLs; the host curl checks
# cannot see a consumer's env).
CONSUMER_PROBE='
from neo4j import GraphDatabase
from qdrant_client import QdrantClient
import os
d = GraphDatabase.driver(os.environ.get("KB_NEO4J__URL", "bolt://127.0.0.1:7687"),
                         auth=("neo4j", os.environ["NEW_NEO4J_PW"]))
with d.session() as s:
    assert s.run("RETURN 1 AS ok").single()["ok"] == 1
d.close()
q = QdrantClient(url=os.environ.get("KB_QDRANT__URL", "http://127.0.0.1:6333"),
                 api_key=os.environ["NEW_QDRANT_KEY"], check_compatibility=False)
assert q.get_collections() is not None
print("ok")
'

if [ "$MODE" = "qdrant" ]; then
  load_env_file
  # The API key is defined ONLY in docker-compose.infra.yml (the base
  # docker-compose.yml has no QDRANT__SERVICE__API_KEY). Editing the base
  # file alone changes nothing. Recreate must use the infra file.
  [ -f "$PERSONAL_KB_DOCKER_DIR/docker-compose.infra.yml" ] || {
    echo "ERROR: $PERSONAL_KB_DOCKER_DIR/docker-compose.infra.yml not found" >&2; exit 1; }
  command -v docker >/dev/null && docker compose version >/dev/null 2>&1 \
    || { echo "ERROR: docker compose v2 plugin not available" >&2; exit 1; }
  # Gap 1: refuse to recreate on a non-loopback bind. Render the infra
  # file (with the key injected) and require 127.0.0.1 on both ports.
  # A bare "6333:6333" renders with an empty host_ip (0.0.0.0) — that
  # is the live defect, and it must be fixed in the compose file, not
  # papered over here. `config --format json` is compose v2 only.
  echo "==> Checking the rendered qdrant bind is loopback-only..."
  bind_json="$(cd "$PERSONAL_KB_DOCKER_DIR" \
    && QDRANT__SERVICE__API_KEY="$NEW_QDRANT_KEY" \
       docker compose --env-file /dev/null -f docker-compose.infra.yml \
         config --format json qdrant 2>/dev/null)"
  if [ -z "$bind_json" ]; then
    echo "ERROR: 'docker compose config --format json qdrant' failed —" >&2
    echo "cannot prove the loopback bind. Fix the infra compose file and re-run." >&2
    exit 1
  fi
  if printf '%s' "$bind_json" | python3 -c '
import json, sys
doc = json.load(sys.stdin)
svc = doc.get("services", {}).get("qdrant", doc)  # config renders the project
ports = {str(p.get("published")): p.get("host_ip", "") for p in svc.get("ports", [])}
sys.exit(0 if ports.get("6333") == "127.0.0.1" and ports.get("6334") == "127.0.0.1" else 1)
' 2>/dev/null; then
    echo "    OK: qdrant bind is 127.0.0.1:6333 / 127.0.0.1:6334"
  else
    echo "ERROR: qdrant bind is NOT loopback-only in docker-compose.infra.yml" >&2
    echo "Set ports to \"127.0.0.1:6333:6333\" and \"127.0.0.1:6334:6334\" (and the" >&2
    echo "same in docker-compose.yml — its qdrant service is the running one), then re-run." >&2
    exit 1
  fi
  echo "==> Recreating qdrant with the new API key (infra compose file)..."
  # Persist the key into the compose project .env first: without this a
  # later `docker compose up` (e.g. `kb bootstrap`) re-reads the empty
  # default and silently drops enforcement. Written only if the .env is
  # present; the env-var form below still wins for this recreate.
  if [ -f "$PERSONAL_KB_DOCKER_DIR/.env" ]; then
    # Replace the existing line if present, else append. The key is
    # passed via a shell variable, never interpolated into a script.
    if grep -q '^QDRANT__SERVICE__API_KEY=' "$PERSONAL_KB_DOCKER_DIR/.env" 2>/dev/null; then
      KEY="$NEW_QDRANT_KEY" perl -i -pe \
        'BEGIN { $k = $ENV{KEY} } s/^QDRANT__SERVICE__API_KEY=.*$/QDRANT__SERVICE__API_KEY=$k/' \
        "$PERSONAL_KB_DOCKER_DIR/.env"
    else
      printf 'QDRANT__SERVICE__API_KEY=%s\n' "$NEW_QDRANT_KEY" \
        >> "$PERSONAL_KB_DOCKER_DIR/.env"
    fi
    echo "    OK: QDRANT__SERVICE__API_KEY persisted in $PERSONAL_KB_DOCKER_DIR/.env"
  else
    echo "    WARN: $PERSONAL_KB_DOCKER_DIR/.env not found — key only applied" >&2
    echo "    via this run's environment; set QDRANT__SERVICE__API_KEY in" >&2
    echo "    your .env before any later compose up, or enforcement lapses." >&2
  fi
  # Value passed via environment, never in argv or echoed. Infra file
  # alone reproduces the running qdrant (verified: `docker compose
  # --env-file /dev/null -f docker-compose.infra.yml config qdrant`
  # matches the base file's image/ports/volumes, plus the API key).
  ( cd "$PERSONAL_KB_DOCKER_DIR" \
    && QDRANT__SERVICE__API_KEY="$NEW_QDRANT_KEY" \
       docker compose -f docker-compose.infra.yml up -d --wait qdrant )
  echo "==> Verifying Qdrant enforces the new API key..."
  curl -fsS -H "api-key: $NEW_QDRANT_KEY" "$QDRANT_URL/collections" >/dev/null \
    && echo "    OK: authenticated request succeeded" \
    || { echo "ERROR: authenticated Qdrant request failed" >&2; exit 1; }
  code="$(curl -s -o /dev/null -w '%{http_code}' "$QDRANT_URL/collections")"
  [ "$code" = "401" ] || { echo "ERROR: unauthenticated Qdrant request returned HTTP $code (expected 401)" >&2; exit 1; }
  echo "    OK: unauthenticated request returned 401"
  echo "Qdrant done. Next: recreate $DT_CONTAINER (KB_QDRANT__API_KEY +"
  echo "KB_NEO4J__PASSWORD) and $KEYVA_CONTAINER (KEYVA_GRAPH_NEO4J_PASSWORD +"
  echo "KEYVA_GRAPH_QDRANT_API_KEY — see KeyVA step in the manual list),"
  echo "then run --finish."
  exit 0
fi

if [ "$MODE" = "finish" ]; then
  load_env_file
  rc=0
  echo "==> 1/5 Neo4j accepts the new password (cypher-shell, host-side)..."
  docker exec -e NEW="$NEW_NEO4J_PW" neo4j sh -c \
    'cypher-shell -u neo4j -p "$NEW" "RETURN 1 AS ok;"' \
    | grep -q 'ok' && echo "    OK: Neo4j accepts the new password" \
    || { echo "ERROR: Neo4j verification failed" >&2; rc=1; }
  echo "==> 2/5 Qdrant enforces the new API key (and is loopback-only)..."
  bind_actual="$(docker inspect qdrant --format '{{json .HostConfig.PortBindings}}' 2>/dev/null)"
  if printf '%s' "$bind_actual" | python3 -c '
import json, sys
b = json.load(sys.stdin)
def ok(p):
    return p and all(x.get("HostIp", "") == "127.0.0.1" for x in p)
sys.exit(0 if ok(b.get("6333/tcp")) and ok(b.get("6334/tcp")) else 1)
' 2>/dev/null; then
    echo "    OK: qdrant published bind is 127.0.0.1 only"
  else
    echo "ERROR: qdrant is still published on a non-loopback interface" >&2
    echo "    (HostIp != 127.0.0.1 for 6333/6334) — tighten the compose" >&2
    echo "    ports and recreate; the key alone does not close LAN access." >&2
    rc=1
  fi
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
  echo "==> 3/5 $DT_CONTAINER env matches the rotated values..."
  container_env_matches "$DT_CONTAINER" KB_NEO4J__PASSWORD "$NEW_NEO4J_PW" || rc=1
  container_env_matches "$DT_CONTAINER" KB_QDRANT__API_KEY "$NEW_QDRANT_KEY" || rc=1
  echo "==> 4/5 $KEYVA_CONTAINER env matches the rotated values..."
  container_env_matches "$KEYVA_CONTAINER" KEYVA_GRAPH_NEO4J_PASSWORD "$NEW_NEO4J_PW" || rc=1
  container_env_matches "$KEYVA_CONTAINER" KEYVA_GRAPH_QDRANT_API_KEY "$NEW_QDRANT_KEY" || rc=1
  echo "==> 5/5 In-container auth probes (Neo4j query + Qdrant read)..."
  # Env match alone does not prove the credential works (wrong collection
  # name, bad URL, stale singleton). Probe with the rotated values
  # injected via `docker exec -e` into each consumer's own runtime.
  auth_probe "$DT_CONTAINER" "$DT_CONTAINER" "$CONSUMER_PROBE" || rc=1
  auth_probe "$KEYVA_CONTAINER" "$KEYVA_CONTAINER" "$CONSUMER_PROBE" || rc=1
  if [ -n "$KEYVA_HEALTH_URL" ]; then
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

# Second re-run guard: if Neo4j already REJECTS the container-env
# password, rotation already happened (the env still holds the old
# value). Refuse before generating anything. A rejected auth attempt is
# harmless — it only reads.
echo "==> Checking Neo4j has not already been rotated..."
if docker exec neo4j sh -c \
     'PW="${NEO4J_AUTH#*/}"; cypher-shell -u neo4j -p "$PW" "RETURN 1 AS ok;"' \
     >/dev/null 2>&1; then
  echo "    OK: container-env password still authenticates (not yet rotated)"
else
  echo "ERROR: Neo4j rejects the container-env password — already rotated?" >&2
  echo "Do NOT re-run. Run --finish first; only if it fails, revert Neo4j" >&2
  echo "to the container-env value (see revert path below), then start over." >&2
  exit 1
fi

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
if docker exec -e NEW="$NEW_NEO4J_PW" neo4j sh -c \
     'cypher-shell -u neo4j -p "$NEW" "RETURN 1 AS ok;"' \
     | grep -q 'ok'; then
  echo "    OK: Neo4j accepts the new password"
else
  echo "ERROR: Neo4j verification failed — ROTATION STATE UNKNOWN." >&2
  cat >&2 <<'REVERT'
REVERT PATH: the pre-rotation value still sits in the neo4j container
env (NEO4J_AUTH). Re-ALTER it back (authenticate with the new password
from $ENV_FILE, value via `docker exec -e` only):
  docker exec -e NEW="$(grep ^NEW_NEO4J_PW= $ENV_FILE | cut -d= -f2)" \
    -e OLD="$(docker inspect neo4j --format '{{range .Config.Env}}{{println .}}{{end}}' | sed -n 's/^NEO4J_AUTH=neo4j\///p' | head -n1)" \
    neo4j sh -c 'cypher-shell -u neo4j -p "$NEW" "ALTER USER neo4j SET PASSWORD '\''$OLD'\'';"'
(If the new password never took effect, the old one still authenticates
and the ALTER above is a no-op-safe restore.) Do NOT delete $ENV_FILE
until the revert is verified — it holds the only copy of the new values.
REVERT
  exit 1
fi

cat <<EOF

Neo4j rotated. STOP here — recreate the consumers host-side, in order:

  1. Qdrant (compose-managed, reproducible): run this script with
     --qdrant. It uses $PERSONAL_KB_DOCKER_DIR/docker-compose.infra.yml
     (the only file defining QDRANT__SERVICE__API_KEY) — do NOT edit
     the base docker-compose.yml for this. FIRST tighten the bind in
     BOTH compose files — the qdrant ports are currently
     "6333:6333"/"6334:6334" (0.0.0.0, LAN/tailnet reachable) and
     --qdrant refuses to recreate until the rendered bind is
     "127.0.0.1:6333:6333" / "127.0.0.1:6334:6334" (the base file's
     qdrant service is the one actually running today, per its
     config_files label). The API key is instance-wide only: it
     closes unauthenticated access but is NOT tenant isolation —
     every consumer shares one key and a key holder can still read
     any collection. Tenant isolation is the 025 collection/DB
     scoping, a separate workstream.
  2. digital-twins (no compose labels, host network, 10 bind mounts —
     manual recreate only): snapshot its current env first with a
     masked 'docker inspect' (names + booleans only), then set
     KB_QDRANT__API_KEY=NEW_QDRANT_KEY (new — it had none) and
     KB_NEO4J__PASSWORD=NEW_NEO4J_PW and recreate it.
  3. KeyVA ($KEYVA_CONTAINER; compose labels present, host network,
     unless-stopped, project at $KEYVA_DIR): it shares the live Neo4j
     password via KEYVA_GRAPH_NEO4J_PASSWORD and reads Qdrant
     (collection kb-keyva) with NO API key today. Its code DOES honor
     KEYVA_GRAPH_QDRANT_API_KEY (services/vector.py reads the
     [graph] qdrant_api_key via KEYVA_GRAPH_<KEY>), but its
     docker-compose.yml does not pass the variable yet — first add
       - KEYVA_GRAPH_QDRANT_API_KEY=\${KEYVA_GRAPH_QDRANT_API_KEY:-}
     to that file, then set both KEYVA_GRAPH_NEO4J_PASSWORD and
     KEYVA_GRAPH_QDRANT_API_KEY in $KEYVA_DIR/.env and recreate:
       cd $KEYVA_DIR && docker compose up -d --wait keyva-webapp
     Verify with --finish (env match + in-container Neo4j/Qdrant auth
     probe + http://127.0.0.1:8092/health).
  4. Propagate both values to host .env files, OpenBao
     secret/data/keyva/qdrant-dt-api-key, and kb.local.yml (neo4j
     password there is already empty — harmless no-op).
  5. Run this script with --finish (set KEYVA_HEALTH_URL to also probe
     KeyVA) to verify Neo4j, Qdrant, digital-twins, and KeyVA.
  6. Gap 3 (separate, Terry-gated — see
     docs/security/gap3-tenant-isolation-2026-12-27.md): issue
     per-tenant tokens, repoint bridge consumers, recreate
     digital-twins WITHOUT DT_SERVICE_TOKEN, then run --gap3.
  7. Reply 'rotated' — only then does the worker rewrite git history.

New values are in $ENV_FILE (0600). Do not commit it.
EOF
