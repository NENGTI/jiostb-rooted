#!/usr/bin/env bash
set -euo pipefail
exec "$(dirname "$0")/1-Click-Root.sh" --step patch-boot "$@"
