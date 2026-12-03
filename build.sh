#!/usr/bin/env bash
# 跨平台构建入口（macOS / Linux）；Windows 请用 scripts/build.ps1。
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "${PYTHON:-python3}" "$DIR/scripts/build.py" "$@"
