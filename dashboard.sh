#!/usr/bin/env bash
# 跨平台看板入口（macOS / Linux）；Windows 可双击 dashboard.exe。
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "${PYTHON:-python3}" "$DIR/scripts/dashboard_server.py" --workspace "$DIR" "$@"
