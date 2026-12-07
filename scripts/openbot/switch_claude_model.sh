#!/usr/bin/env bash
# Set the model every Bot runs on (OpenBot signed in to the Claude subscription) and recreate the server and engines.
# Usage: switch_claude_model.sh claude-haiku-5-5        Do not run it while a Bot run is in progress.
set -eu
cd "$(dirname "$0")/../../openbot"
sed -i "s/^BOT_MODEL=.*/BOT_MODEL=$1/" .env
export COMPOSE_FILE=docker-compose.yml:docker-compose.healthchecks.yml COMPOSE_PROGRESS=quiet
docker compose --profile openbot --profile claude-plan --env-file backend-images.env --env-file .env up -d --no-deps --pull never --no-build server agent-langgraph-ts agent-langgraph-agui >/dev/null
until [ "$(docker inspect -f '{{.State.Health.Status}}' openbot-server-1)" = healthy ]; do sleep 3; done
docker inspect openbot-server-1 --format '{{range .Config.Env}}{{println .}}{{end}}' | grep '^BOT_MODEL='
