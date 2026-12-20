#!/bin/bash
set -euo pipefail
# Retain the release entrypoint used by validation.py.
exec bash "$(dirname -- "$0")/deploy.sh" "$@"
