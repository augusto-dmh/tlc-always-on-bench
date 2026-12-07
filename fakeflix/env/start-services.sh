#!/bin/bash
# Postgres and Redis inside the same container as the agent, so `localhost` works as the repository expects.
su postgres -c "/usr/lib/postgresql/15/bin/pg_ctl -D /var/lib/postgresql/bench -l /tmp/pg.log -w start" >/dev/null 2>&1
redis-server --daemonize yes --save "" --loglevel warning >/dev/null 2>&1
exec "$@"
