FROM node:22-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-15 redis-server git ca-certificates jq ripgrep \
    && rm -rf /var/lib/apt/lists/*
RUN mkdir -p /var/lib/postgresql/bench && chown postgres /var/lib/postgresql/bench \
    && echo postgres > /tmp/pw && chown postgres /tmp/pw \
    && su postgres -c "/usr/lib/postgresql/15/bin/initdb -D /var/lib/postgresql/bench -U postgres --pwfile=/tmp/pw --auth=md5" \
    && su postgres -c "/usr/lib/postgresql/15/bin/pg_ctl -D /var/lib/postgresql/bench -w start" \
    && PGPASSWORD=postgres psql -h localhost -U postgres -c "create database fakeflix_test" \
    && su postgres -c "/usr/lib/postgresql/15/bin/pg_ctl -D /var/lib/postgresql/bench -w stop" && rm /tmp/pw
COPY start-services.sh /usr/local/bin/start-services.sh
RUN chmod +x /usr/local/bin/start-services.sh && git config --system --add safe.directory '*'
ENV NX_DAEMON=false NX_TUI=false CI=true
ENTRYPOINT ["/usr/local/bin/start-services.sh"]
