#!/bin/sh
set -eu
mkdir -p "$PGDATA" /var/run/postgresql
chown postgres:postgres "$PGDATA" /var/run/postgresql
chmod 700 "$PGDATA"
exec su-exec postgres patroni /etc/patroni/patroni.yml
