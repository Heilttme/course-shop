#!/bin/bash
set -euo pipefail
source "$(dirname -- "$0")/deploy/common.sh"
preflight
deploy_app worker
