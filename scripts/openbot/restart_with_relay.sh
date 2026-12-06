#!/usr/bin/env bash
# Restart OpenBot's server and agent containers with the model relay reachable from their first second.
# OpenBot reads the provider's model listing (and with it the model's context window) at start-up; if the relay is
# not reachable then, it takes the window as unknown and clears a Bot's old tool results from 100,000 tokens on.
set -u
cd "$(dirname "$0")"
python3 ob.py relay-up >/dev/null
A=$(docker inspect openbot-bench-relay --format '{{(index .NetworkSettings.Networks "openbot_default").IPAddress}}')
C="openbot-server-1 openbot-agent-langgraph-ts-1 openbot-agent-langgraph-agui-1"
docker restart $C >/dev/null
for i in $(seq 1 40); do
  for n in $C; do
    docker exec -u 0 "$n" sh -c "H=\"\$(grep -v 'host.docker.internal' /etc/hosts)\"; printf '%s\n%s host.docker.internal\n' \"\$H\" '$A' > /etc/hosts" 2>/dev/null
  done
  sleep 0.5
done
until [ "$(docker inspect -f '{{.State.Health.Status}}' openbot-server-1)" = healthy ]; do sleep 3; done
python3 ob.py relay-up >/dev/null
python3 -c "
import ob
n = len(ob.api('GET', '/model-catalogue')['models'])
print('model listing read:', n > 1, '(%d models)' % n)"
