#!/bin/bash
set -euo pipefail
umask 077
cd /project
bash api-gw-proxy/tls/cert.sh
if [[ -n "${SHOP_ADMIN_CIDRS:-}" || ! -s secrets/defense/tls/admin-cidrs.conf ]]; then
    IFS=, read -ra cidrs <<< "${SHOP_ADMIN_CIDRS:-172.30.95.1/32,172.30.95.20/32,127.0.0.1/32}"
    printf '%s 1;\n' "${cidrs[@]}" > secrets/defense/tls/admin-cidrs.conf
fi
