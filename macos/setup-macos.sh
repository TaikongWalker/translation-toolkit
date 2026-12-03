#!/usr/bin/env bash
# 检查 macOS 上的翻译工具链依赖。
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

INSTALL=0
if [ "${1:-}" = "--install" ]; then
  INSTALL=1
fi

say() { printf '%s\n' "$*"; }

say ""
say "翻译工具链 · macOS 环境检查"
say "工作区：$ROOT"
say ""

missing=()

check() {
  local name="$1"
  local required="$2"
  local hint="$3"
  if command -v "$name" >/dev/null 2>&1; then
    say "[OK]   $(printf '%-8s' "$name") $([ "$required" = "1" ] && echo 必需 || echo 可选)"
  else
    say "[MISS] $(printf '%-8s' "$name") $([ "$required" = "1" ] && echo 必需 || echo 可选)   $hint"
    if [ "$required" = "1" ]; then
      missing+=("$name")
    fi
  fi
}

check python3 1 "brew install python"
check xelatex 1 "brew install --cask mactex"
check latexmk 1 "随 MacTeX 安装"
check pandoc 0 "brew install pandoc"

if [ "${#missing[@]}" -eq 0 ]; then
  say ""
  say "核心依赖齐全，可以开始："
  say "  ./macos/new-project.sh --name my-book --title \"书名\""
  say "  ./macos/build.sh --project projects/my-book"
  say "  ./macos/start-dashboard.sh"
  exit 0
fi

if [ "$INSTALL" -ne 1 ]; then
  say ""
  say "缺少核心依赖。重新运行并加 --install 自动安装，或手动执行上面的 brew 命令："
  say "  ./macos/setup-macos.sh --install"
  exit 1
fi

if ! command -v brew >/dev/null 2>&1; then
  say ""
  say "未找到 Homebrew。请先安装：https://brew.sh"
  exit 1
fi

say ""
say "安装 Python 与 Pandoc…"
brew install python pandoc || true

say ""
say "安装 MacTeX（体积较大）…"
brew install --cask mactex || true

say ""
say "安装命令已执行。请重开终端，再运行一次检查。"
