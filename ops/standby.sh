#!/bin/sh
set -eu
export PGDATA=/var/lib/postgresql/data
if [ "$(id -u)" = 0 ]; then
 chown postgres:postgres "$PGDATA"
 chmod 700 "$PGDATA"
 exec su-exec postgres /bin/sh /standby.sh child
fi
if [ ! -s "$PGDATA/PG_VERSION" ]; then
 pg_basebackup -h postgres -U shop -D "$PGDATA" -R -X stream --checkpoint=fast
fi
exec postgres -c shared_buffers=16MB -c max_connections=25 -c work_mem=1MB -c max_wal_size=128MB -c "primary_conninfo=host=postgres port=5432 user=shop password=$PGPASSWORD"
