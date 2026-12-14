#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
command -v python3 >/dev/null 2>&1 || { echo "[x] python3 is required."; exit 1; }
command -v adb >/dev/null 2>&1 || { echo "[x] adb (Android Platform-Tools) is required."; exit 1; }
python3 root_stb.py "$@"
