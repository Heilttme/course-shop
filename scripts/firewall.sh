#!/bin/bash
set -euo pipefail

apply_rules() {
 "${ipt[@]}" -P OUTPUT ACCEPT
 "${ipt[@]}" -F OUTPUT
 "${ipt[@]}" -A OUTPUT -o lo -j ACCEPT
 "${ipt[@]}" -A OUTPUT -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
 while [ "$#" -gt 0 ]; do
  local dest="$1" port="$2"; shift 2
  "${ipt[@]}" -A OUTPUT -p tcp -d "$dest" --dport "$port" -j ACCEPT
 done
 "${ipt[@]}" -P OUTPUT DROP
}

service_rules() {
 case "$1" in
  waf) apply_rules 172.30.95.11 8080 ;;
  haproxy) apply_rules 172.30.91.10 80 172.30.91.20 8000 172.30.91.21 8000 ;;
  web) apply_rules ;;
  api|api2) apply_rules 172.30.92.10 5432 172.30.92.11 5432 172.30.93.10 6379 172.30.94.10 5672 172.30.94.11 5672 172.30.94.12 5672 ;;
  worker) apply_rules 172.30.92.10 5432 172.30.92.11 5432 172.30.94.10 5672 172.30.94.11 5672 172.30.94.12 5672 ;;
  *) return 2 ;;
 esac
}

if [[ "${1:-}" == namespace ]]; then
 ipt=(iptables -w 3)
 service_rules "$2"
 exit
fi
if [[ "${1:-}" == defense ]]; then
 container_prefix=quiet-desk-defense
else
 cd /opt/quiet-desk
 container_prefix=
fi

# Rules are confined to the application's network namespaces.
configure() {
 local svc="$1"
 local container pid
 if [[ -n "$container_prefix" ]]; then
  container=$(docker ps -q --filter "label=com.docker.compose.project=$container_prefix" --filter "label=com.docker.compose.service=$svc")
 else
  container=$(docker compose ps -q "$svc")
 fi
 if [ -z "$container" ]; then return 0; fi
 pid=$(docker inspect -f '{{.State.Pid}}' "$container")
 if [ "$pid" -le 1 ]; then return 0; fi
 local ipt=(nsenter -t "$pid" -n -- iptables -w 3)
 if [[ -z "$container_prefix" && "$svc" == web ]]; then
  apply_rules 172.30.91.20 8000
 else
  service_rules "$svc"
 fi
}
if [[ -n "$container_prefix" ]]; then
 configure waf
 configure haproxy
 configure api2
fi
configure web
configure api
configure worker
