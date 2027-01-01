#!/bin/bash
# Repo-owned redeploy of the digital-twins stack:
#   1. Build digital-twins:1.1.0 (alias personal-kb:1.0.1-eywa400) from $REPO.
#   2. Bring up Qdrant + Neo4j from docker/docker-compose.infra.yml and
#      wait until both report healthy.
#   3. Recreate the digital-twins app container with an EXPLICIT env list
#      (no capture loop over the old container's env).
#   4. Wait for the MCP server on :8770 and print a final verification.
#
# Host ~/.hermes is mounted ro at /host-hermes (HERMES_HOME=/host-hermes);
# the hermesprofiles source is built into the image (no entrypoint env, no
# module mounts), and the built-in hermes source is disabled.
# The gemini conversation db is bumped to the newest file at run time.
# Secrets are read from docker/.env (NEO4J_AUTH, QDRANT__SERVICE__API_KEY)
# and ~/dt-custom/mail.env (--env-file), never hand-typed here.
# KB_LLM__API_KEY has no file source (it was set by hand on first launch),
# so it is carried over from the previous container when one exists, taken
# from the host environment, or falls back to the LiteLLM master key in
# ~/.hermes/grafana-stack/litellm/config.yaml.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
IMAGE=digital-twins:1.1.0
IMAGE_ALIAS=personal-kb:1.0.1-eywa400
NAME=digital-twins
ENV_FILE="$REPO/docker/.env"
INFRA_FILE="$REPO/docker/docker-compose.infra.yml"
MAIL_ENV="$HOME/dt-custom/mail.env"

if [ ! -f "$ENV_FILE" ]; then
  echo "missing $ENV_FILE" >&2
  exit 1
fi
if [ ! -f "$INFRA_FILE" ]; then
  echo "missing $INFRA_FILE" >&2
  exit 1
fi

echo "== building $IMAGE (alias $IMAGE_ALIAS) from $REPO =="
docker build --build-arg "GIT_SHA=$(git -C "$REPO" rev-parse HEAD)" \
  -t "$IMAGE" -t "$IMAGE_ALIAS" "$REPO"

echo "== bringing up infra (qdrant + neo4j) =="
docker compose -f "$INFRA_FILE" --env-file "$ENV_FILE" up -d

echo "== waiting for infra healthy (max ~60s) =="
healthy=0
for _ in $(seq 1 30); do
  q=$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' qdrant 2>/dev/null || echo missing)
  n=$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' neo4j 2>/dev/null || echo missing)
  if [ "$q" = healthy ] && [ "$n" = healthy ]; then
    healthy=1
    break
  fi
  sleep 2
done
if [ "$healthy" != 1 ]; then
  echo "infra not healthy after ~60s: qdrant=$q neo4j=$n" >&2
  docker compose -f "$INFRA_FILE" --env-file "$ENV_FILE" ps >&2 || true
  exit 1
fi
echo "infra healthy: qdrant=$q neo4j=$n"

# Capture KB_LLM__API_KEY from the previous container (if any) before it is
# replaced — the only env value with no file source. Host env wins.
LLM_API_KEY="${KB_LLM__API_KEY:-}"
if [ -z "$LLM_API_KEY" ] && docker inspect "$NAME" >/dev/null 2>&1; then
  LLM_API_KEY=$(docker inspect "$NAME" \
    --format '{{range .Config.Env}}{{println .}}{{end}}' \
    | sed -n 's/^KB_LLM__API_KEY=//p' | head -1)
fi
if [ -z "$LLM_API_KEY" ]; then
  LLM_API_KEY=$(sed -n 's/^[[:space:]]*master_key:[[:space:]]*//p' \
    "$HOME/.hermes/grafana-stack/litellm/config.yaml" 2>/dev/null | head -1)
  [ -n "$LLM_API_KEY" ] && echo "KB_LLM__API_KEY: using LiteLLM master key fallback"
fi

# Newest gemini conversation db (replaces the captured DB_PATH).
GEMINI_DB=$(ls -t "$HOME"/.gemini/antigravity/conversations/*.db 2>/dev/null | head -1 || true)
if [ -z "${GEMINI_DB:-}" ]; then
  echo "no gemini db found in ~/.gemini/antigravity/conversations/" >&2
  exit 1
fi
echo "gemini db: $GEMINI_DB"

# Explicit env list — every KB_* / HERMES_HOME value from the running
# container (inspected 2026-12-28), with secrets sourced as noted above.
ENV_ARGS=(
  -e KB_STATE_DIR=/data
  # Persistent JSON log file in the state volume (survives redeploys;
  # stderr/docker logs still carry the same stream). Rotated 10 MB x 3.
  -e KB_LOGGING__FILE=/data/logs/digital-twins.jsonl
  -e KB_QDRANT__URL=http://127.0.0.1:6333
  -e KB_NEO4J__URL=bolt://127.0.0.1:7687
  # 029: authenticate MCP/web callers against the idp-infra Keycloak
  # (one realm per tenant: iss -> slug -> tenant_id -> kb-<slug> /
  # neo4j channel scope).  Tenant channels (025 T5): keyva sees only
  # keyva* + fs channels, personal-kb only fs + personal; install
  # sees all configured sources.
  -e KB_KEYCLOAK__ENABLED=true
  -e KB_KEYCLOAK__BASE_URL=https://idp.eywalink.org/auth
  -e 'KB_NEO4J__TENANT_CHANNELS={"install":["*"],"keyva":["keyva*","fs"],"personal-kb":["fs","personal"]}'
  -e KB_NEO4J__USER=neo4j
  -e KB_LLM__ENDPOINT=http://127.0.0.1:4001/v1
  -e KB_LLM__MODEL=muse-glimmer-1.5-30b
  -e KB_EMBEDDING__ENDPOINT=http://127.0.0.1:11435/v1
  -e KB_EMBEDDING__MODEL=all-minilm:33m
  -e KB_PIPELINE__SUB_BATCH_SIZE=200
  # LLM entity extraction → Neo4j Entity/MENTIONED/REL writes. Default is
  # false, so runs wrote Qdrant + bare SourceItem stubs only (graph went
  # stale 2026-12-26 when the legacy kb CLI stopped). Verified live
  # 2026-12-31: muse-glimmer-1.5-30b extraction returns clean JSON.
  -e KB_EXTRACTION__ENABLED=true
  -e KB_EXTRACTION__CONCURRENCY=4
  -e HERMES_HOME=/host-hermes
  -e KB_SOURCES__HERMES__ENABLED=false
  -e KB_SOURCES__HERMESPROFILES__ENABLED=true
  -e KB_SOURCES__HERMESPROFILES__EXTRA__WINDOW_HOURS=24
  -e KB_SOURCES__HERMESPROFILES__EXTRA__MIN_MESSAGES=2
  -e KB_SOURCES__HERMESPROFILES__EXTRA__SESSIONS_DIR=/home/terry/.hermes
  -e KB_SOURCES__GEMINI__ENABLED=true
  -e "KB_SOURCES__GEMINI__EXTRA__DB_PATH=$GEMINI_DB"
  -e KB_SOURCES__CODEX__ENABLED=true
  -e KB_SOURCES__CODEX__EXTRA__DB_PATH=/home/terry/.codex/sessions
  -e KB_SOURCES__CODEX__EXTRA__SESSIONS_DIR=/home/terry/.codex/sessions
  -e KB_SOURCES__DSH__ENABLED=true
  -e KB_SOURCES__DSH__EXTRA__SESSIONS_DIR=/home/terry/.dsh/sessions
  -e KB_SOURCES__MULTICA__ENABLED=true
  -e KB_SOURCES__MULTICA__EXTRA__SESSIONS_DIR=/home/terry/.multica/hermes-sessions
  -e KB_SOURCES__MULTICA__EXTRA__WINDOW_HOURS=87600
  -e KB_SOURCES__OPENCODE__ENABLED=true
  -e KB_SOURCES__OPENCODE__EXTRA__DB_PATH=/home/terry/.local/share/opencode/opencode.db
  -e KB_SOURCES__PI__ENABLED=true
  -e KB_SOURCES__PI__EXTRA__SESSIONS_DIR=/home/terry/.pi/agent/sessions
  -e KB_SOURCES__FS__ENABLED=true
  -e "KB_SOURCES__FS__EXTRA__DIR=/home/terry/workspace/Obsidian Vault"
)

# Canonical Neo4j password from docker/.env (NEO4J_AUTH=neo4j/<pw>).
_neo4j_pw=$(sed -n 's/^NEO4J_AUTH=neo4j\///p' "$ENV_FILE" | head -1)
[ -n "$_neo4j_pw" ] && ENV_ARGS+=(-e "KB_NEO4J__PASSWORD=$_neo4j_pw") \
  || echo "WARN: NEO4J_AUTH not in $ENV_FILE — KB_NEO4J__PASSWORD unset"

# Qdrant API key from docker/.env (QDRANT__SERVICE__API_KEY).
_qdrant_key=$(sed -n 's/^QDRANT__SERVICE__API_KEY=//p' "$ENV_FILE" | head -1)
[ -n "$_qdrant_key" ] && ENV_ARGS+=(-e "KB_QDRANT__API_KEY=$_qdrant_key") \
  || echo "WARN: QDRANT__SERVICE__API_KEY not in $ENV_FILE — KB_QDRANT__API_KEY unset"

[ -n "$LLM_API_KEY" ] && ENV_ARGS+=(-e "KB_LLM__API_KEY=$LLM_API_KEY") \
  || echo "WARN: KB_LLM__API_KEY not found (host env or previous container) — unset"

# Mail sources (gmail/yahoo): each source is enabled INDEPENDENTLY, only when
# its own app password exists in mail.env. An enabled source with missing
# prerequisites raises PrerequisiteError and aborts the WHOLE run, so never
# flip a flag without its password.
MAIL_ARGS=()
if [ -f "$MAIL_ENV" ] && grep -qsE '^GMAIL_APP_PASSWORD=.+' "$MAIL_ENV"; then
  MAIL_ARGS+=(--env-file "$MAIL_ENV"
    -e KB_SOURCES__GMAIL__ENABLED=true
    -e KB_SOURCES__GMAIL__EXTRA__IMAP_HOST=imap.gmail.com)
  echo "mail: gmail ENABLED"
else
  echo "WARN: gmail app password not in $MAIL_ENV — gmail left DISABLED"
fi
if [ -f "$MAIL_ENV" ] && grep -qsE '^YMAIL_APP_PASSWORD=.+' "$MAIL_ENV"; then
  MAIL_ARGS+=(--env-file "$MAIL_ENV"
    -e KB_SOURCES__YAHOO__ENABLED=true
    -e KB_SOURCES__YAHOO__EXTRA__IMAP_HOST=imap.mail.yahoo.com)
  echo "mail: yahoo ENABLED"
else
  echo "WARN: ymail app password not in $MAIL_ENV — yahoo left DISABLED"
fi

MOUNTS=(
  -v dt-local-deploy_personal-kb-state:/data
  -v /home/terry/.hermes:/host-hermes:ro
  -v /home/terry/.codex/sessions:/home/terry/.codex/sessions:ro
  -v /home/terry/.dsh/sessions:/home/terry/.dsh/sessions:ro
  -v /home/terry/.multica/hermes-sessions:/home/terry/.multica/hermes-sessions:ro
  -v "/home/terry/workspace/Obsidian Vault:/home/terry/workspace/Obsidian Vault:ro"
  -v /home/terry/.pi/agent/sessions:/home/terry/.pi/agent/sessions:ro
  -v "$GEMINI_DB:$GEMINI_DB:ro"
  -v /home/terry/.local/share/opencode/opencode.db:/home/terry/.local/share/opencode/opencode.db:ro
)

if docker inspect "$NAME" >/dev/null 2>&1; then
  echo "== stopping/removing old $NAME =="
  docker stop "$NAME"
  docker rm "$NAME"
fi

echo "== starting new $NAME =="
# PL-20: bounded log driver (json-file 20m x 5 = 100 MiB).
docker run -d --name "$NAME" --network host --restart=unless-stopped \
  --log-opt max-size=20m --log-opt max-file=5 \
  "${ENV_ARGS[@]}" "${MAIL_ARGS[@]}" "${MOUNTS[@]}" \
  "$IMAGE" serve-mcp --transport http --port 8770

echo "== waiting for MCP :8770 =="
code=000
for i in $(seq 1 20); do
  sleep 2
  code=$(curl -s -o /dev/null -w '%{http_code}' -X POST http://127.0.0.1:8770/mcp \
    -H 'Content-Type: application/json' -d '{"tool":"kb_health","args":{}}' || true)
  [ "$code" != "000" ] && break
done
echo "mcp http code: $code (401/200 = server up)"

echo "== verification =="
for c in digital-twins qdrant neo4j; do
  docker ps --filter "name=^/${c}$" --format '{{.Names}}  {{.Image}}  {{.Status}}'
done
for c in digital-twins qdrant neo4j; do
  docker inspect --format '{{.Name}} status={{.State.Status}} health={{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$c" 2>/dev/null || echo "$c: missing"
done
