#!/bin/sh
# Run only in the isolated Docker service. State and socket live in its private tmpfs.
set -eu
set -o pipefail
umask 077
export PGDATA=/tmp/verify/data PGHOST=/tmp/verify PGUSER=erp
mkdir -p "$PGHOST"
verify() (
    set -e
    file=$(ls -t /backups/auto-erp_db-*.sql.gz | head -1)
    test -s "$file"
    test -n "$(find "$file" -mmin -300)"
    gzip -t "$file"
    dir=$(mktemp -d "$PGHOST/check.XXXXXX")
    export PGDATA="$dir"
    trap 'pg_ctl -D "$dir" -m immediate stop >/dev/null 2>&1 || true; rm -rf "$dir"' EXIT
    initdb -U erp --auth-local=trust --auth-host=reject -D "$dir" >/dev/null
    pg_ctl -D "$dir" -l "$dir/log" -o "-k $PGHOST -c listen_addresses='' -c shared_buffers=16MB" -w start >/dev/null
    gzip -dc "$file" | psql -Xq -v ON_ERROR_STOP=1 -d postgres >/dev/null 2>"$dir/restore.log"
    psql -XqAt -d postgres -v ON_ERROR_STOP=1 -c 'select version_num from alembic_version; select count(*) from products; select count(*) from journal_items;' > "$dir/result"
    test "$(wc -l < "$dir/result")" -eq 3
    echo "Restore verified: $(basename "$file")"
)
if [ "${1:-}" = check ]; then
    verify
    exit
fi
# A long container sleep can outlast the health window when Docker Desktop resumes.
# Recheck wall time every minute, including when the host clock moves backwards.
wait_for_next_check() {
    started=$(date +%s)
    while :; do
        elapsed=$(( $(date +%s) - started ))
        if [ "$elapsed" -lt 0 ] || [ "$elapsed" -ge "$1" ]; then
            return
        fi
        sleep 60
    done
}
while :; do
    if sh "$0" check; then
        touch /tmp/verified
        wait_for_next_check 7200
    else
        rm -f /tmp/verified
        echo "Restore check failed or no recent dump. Retrying in 10 minutes." >&2
        wait_for_next_check 600
    fi
done
