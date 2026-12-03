#!/usr/bin/env bash
# 检查 Linux 上的翻译工具链依赖。
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

INSTALL=0
if [ "${1:-}" = "--install" ]; then
  INSTALL=1
fi

say() { printf '%s\n' "$*"; }

say ""
say "翻译工具链 · Linux 环境检查"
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

check python3 1 "安装 python3"
check xelatex 1 "安装 texlive-xetex"
check latexmk 1 "安装 latexmk"
check pandoc 0 "安装 pandoc"

if [ "${#missing[@]}" -eq 0 ]; then
  say ""
  say "核心依赖齐全，可以开始："
  say "  ./linux/new-project.sh --name my-book --title \"书名\""
  say "  ./linux/build.sh --project projects/my-book"
  say "  ./linux/start-dashboard.sh"
  exit 0
fi

if [ "$INSTALL" -ne 1 ]; then
  say ""
  say "缺少核心依赖。重新运行并加 --install 自动安装，或手动执行对应发行版的命令："
  say "  ./linux/setup-linux.sh --install"
  exit 1
fi

SUDO=""
if [ "$(id -u)" -ne 0 ]; then
  SUDO="sudo"
fi

if command -v apt-get >/dev/null 2>&1; then
  CMD="$SUDO apt-get update && $SUDO apt-get install -y python3 texlive-xetex texlive-lang-chinese latexmk pandoc fonts-noto-cjk"
elif command -v dnf >/dev/null 2>&1; then
  CMD="$SUDO dnf install -y python3 texlive-xetex texlive-lang-chinese latexmk pandoc google-noto-sans-cjk-fonts google-noto-serif-cjk-fonts"
elif command -v pacman >/dev/null 2>&1; then
  CMD="$SUDO pacman -S --needed --noconfirm python texlive-xetex texlive-langchinese latexmk pandoc noto-fonts-cjk"
else
  say ""
  say "未识别的包管理器。请手动安装 python3、texlive-xetex、texlive-lang-chinese、latexmk 和可选 pandoc。"
  exit 1
fi

say ""
say "执行：$CMD"
say ""
if eval "$CMD"; then
  say ""
  say "安装完成。请重新运行检查："
  say "  ./linux/setup-linux.sh"
else
  say ""
  say "安装命令失败。请检查网络、权限或发行版包名。"
  exit 1
fi
