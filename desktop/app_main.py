#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""巴别记独立桌面应用入口（PyInstaller + pywebview 原生窗口）。

特性：
- 内嵌本地 ThreadingHTTPServer（绑定 127.0.0.1 随机空闲端口，零端口冲突）
- 使用 Windows 自带 Edge WebView2 渲染原生桌面窗口（无需安装 Python，不占浏览器标签页）
- 自动发现工作区目录（命令行参数 > 同目录/上级目录 projects/ > 上次记忆目录 > 原生文件夹选择框）
- 支持 `--smoke-test` 无头自检模式，便于构建后自动验证
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import urllib.request
import webbrowser
from http.server import ThreadingHTTPServer
from pathlib import Path

# 确保打包态与源码态都能正确导入 scripts/ 下的模块
if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    BUNDLE_ROOT = Path(sys._MEIPASS)  # type: ignore[attr-defined]
    APP_DIR = Path(sys.executable).resolve().parent
else:
    BUNDLE_ROOT = Path(__file__).resolve().parent.parent
    APP_DIR = BUNDLE_ROOT

SCRIPTS_DIR = BUNDLE_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import dashboard_server as srv  # noqa: E402


def _user_config_path() -> Path:
    base = Path(os.environ.get("APPDATA") or Path.home())
    return base / "BabelWorkbench" / "desktop.json"


def _load_saved_workspace() -> Path | None:
    cfg_path = _user_config_path()
    if not cfg_path.exists():
        return None
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
        ws = Path(data.get("workspace") or "")
        if ws.is_dir() and (ws / "projects").is_dir():
            return ws.resolve()
    except Exception:
        return None
    return None


def _save_workspace(ws: Path) -> None:
    cfg_path = _user_config_path()
    try:
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        cfg_path.write_text(
            json.dumps({"workspace": str(ws.resolve())}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    except OSError:
        pass


def _find_workspace(explicit: str = "") -> Path | None:
    if explicit:
        p = Path(explicit).expanduser().resolve()
        if p.is_dir():
            return p

    # 依次检查当前目录、可执行文件所在目录及其两级父目录
    candidates = [
        Path.cwd().resolve(),
        APP_DIR,
        APP_DIR.parent,
        APP_DIR.parent.parent,
    ]
    for cand in candidates:
        if (cand / "projects").is_dir():
            return cand

    saved = _load_saved_workspace()
    if saved is not None:
        return saved
    return None


def _pick_workspace_dialog() -> Path | None:
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        chosen = filedialog.askdirectory(title="选择《巴别记》翻译工作区目录（包含 projects 文件夹）")
        root.destroy()
        if chosen:
            return Path(chosen).resolve()
    except Exception:
        return None
    return None


def start_embedded_server(workspace: Path, port: int = 0) -> tuple[ThreadingHTTPServer, str]:
    srv.DashboardHandler.workspace = workspace.resolve()
    server = ThreadingHTTPServer(("127.0.0.1", port), srv.DashboardHandler)
    actual_port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{actual_port}/"


class DesktopBridge:
    """暴露给前端的轻量桌面桥接能力。"""

    def __init__(self, url: str) -> None:
        self._url = url

    def open_in_browser(self) -> bool:
        webbrowser.open(self._url)
        return True


def main() -> int:
    parser = argparse.ArgumentParser(description="巴别记 · 独立桌面翻译工作台")
    parser.add_argument("--workspace", default="", help="工作区根目录路径")
    parser.add_argument("--port", type=int, default=0, help="指定端口（0 为自动分配空闲端口）")
    parser.add_argument("--smoke-test", action="store_true", help="无头自检：验证内嵌服务与前端静态资源后退出")
    args = parser.parse_args()

    workspace = _find_workspace(args.workspace)
    if workspace is None and not args.smoke_test:
        workspace = _pick_workspace_dialog()
    if workspace is None:
        if args.smoke_test:
            workspace = Path.cwd().resolve()
        else:
            return 0

    _save_workspace(workspace)
    server, url = start_embedded_server(workspace, port=args.port)

    if args.smoke_test:
        try:
            with urllib.request.urlopen(url, timeout=5) as r1:
                html = r1.read().decode("utf-8", errors="replace")
                assert r1.status == 200 and "compare.js" in html and "glossary.js" in html
            with urllib.request.urlopen(url + "api/data", timeout=5) as r2:
                payload = json.loads(r2.read().decode("utf-8"))
                assert r2.status == 200 and "projects" in payload
            print(f"[SMOKE OK] url={url} workspace={workspace} projects={len(payload.get('projects', []))}")
            return 0
        finally:
            server.shutdown()
            server.server_close()

    try:
        import webview

        bridge = DesktopBridge(url)
        webview.create_window(
            title=f"巴别记 · 翻译工作台 ({workspace.name})",
            url=url,
            width=1440,
            height=920,
            min_size=(1024, 680),
            resizable=True,
            text_select=True,
            js_api=bridge,
        )
        webview.start(gui="edgechromium")
    except Exception as exc:
        # 若极端环境缺少 WebView2，优雅降级为默认浏览器打开
        print(f"WebView2 启动失败，降级使用浏览器打开：{exc}", file=sys.stderr)
        webbrowser.open(url)
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass
    finally:
        server.shutdown()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
