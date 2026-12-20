#!/usr/bin/env bash
set -euo pipefail

pid() {
    docker inspect -f '{{.State.Pid}}' "quiet-desk-defense-$1-1"
}
tcp() {
    nsenter -t "$(pid "$1")" -n -- timeout 3 bash -c 'exec 3<>/dev/tcp/$1/$2' _ "$2" "$3"
}
for service in waf haproxy web api api2 worker; do
    printf '\n### %s\n' "$service"
    nsenter -t "$(pid "$service")" -n -- iptables -S OUTPUT
done

tcp waf 172.30.95.11 8080
tcp haproxy 172.30.91.21 8000
tcp api 172.30.92.10 5432
if tcp web 172.30.92.10 5432 || tcp worker 172.30.93.10 6379; then
    echo 'Unexpectedly allowed traffic' >&2
    exit 1
fi
printf '\nAllowed connections pass, denied connections time out\n'

api_pid=$(pid api)
ipt=(nsenter -t "$api_pid" -n -- iptables -w 3)
db_rule=(-p tcp -d 172.30.92.10 --dport 5432 -j REJECT)
"${ipt[@]}" -I OUTPUT 1 "${db_rule[@]}"
trap '"${ipt[@]}" -D OUTPUT "${db_rule[@]}"' EXIT
if tcp api 172.30.92.10 5432; then
    echo 'Connection passed despite REJECT' >&2
    exit 1
fi
"${ipt[@]}" -D OUTPUT "${db_rule[@]}"
trap - EXIT
tcp api 172.30.92.10 5432
printf 'API → PostgreSQL failed under REJECT and recovered after its removal\n'
