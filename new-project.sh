#!/usr/bin/env bash
# 跨平台新建项目入口（macOS / Linux）；Windows 请用 scripts/new-project.ps1。
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "${PYTHON:-python3}" "$DIR/scripts/new_project.py" "$@"
