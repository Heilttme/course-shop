#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/../.."
mkdir -p secrets/defense/{ca/issued,tls}
cd secrets/defense
if [[ ! -s ca/root.crt ]]; then
    openssl req -x509 -newkey rsa:3072 -nodes -days 365 -sha256 -subj '/CN=Quiet Desk Lab CA' \
        -addext 'basicConstraints=critical,CA:TRUE,pathlen:0' \
        -addext 'keyUsage=critical,keyCertSign,cRLSign' -addext 'subjectKeyIdentifier=hash' \
        -keyout ca/root.key -out ca/root.crt
    : > ca/index
    printf '1000\n' > ca/serial
fi

if [[ ! -s tls/server.crt || "${1:-}" == rotate ]]; then
    previous=
    if [[ -s tls/server.crt ]]; then
        previous="$(mktemp)"
        cp tls/server.crt "$previous"
        trap 'rm -f -- "$previous"' EXIT
    fi
    openssl req -new -newkey rsa:2048 -nodes -keyout ca/server.key -out ca/server.csr -subj '/CN=localhost'
    openssl ca -batch -config ../../api-gw-proxy/tls/ca.conf -in ca/server.csr -out ca/server.crt -notext
    openssl verify -x509_strict -CAfile ca/root.crt -verify_hostname localhost ca/server.crt
    install -m 600 ca/server.key tls/server.key
    install -m 644 ca/server.crt tls/server.crt
    rm -f ca/server.key ca/server.csr ca/server.crt
    if [[ -n "$previous" ]]; then
        openssl ca -batch -config ../../api-gw-proxy/tls/ca.conf -revoke "$previous" -crl_reason superseded
    fi
fi
openssl ca -batch -config ../../api-gw-proxy/tls/ca.conf -gencrl -out ca/root.crl
