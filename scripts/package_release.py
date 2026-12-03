#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""打包完整版与轻量版发布 zip。

用法：
    python scripts/package_release.py
    python scripts/package_release.py --lite
    python scripts/package_release.py --full
    python scripts/package_release.py --version 0.9.0 --out dist/releases
"""

from __future__ import annotations

import argparse
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXCLUDE_DIRS = {".git", "dist", "build", "__pycache__", "projects", "成品", "site"}
EXCLUDE_FILES = {
    "dashboard/data.json",
    "dashboard/pricing.json",
}
LITE_EXCLUDE = {
    "dashboard",
    "launcher",
    "dashboard.exe",
    "dashboard.sh",
    "docs/05-前端需求.md",
}


def iter_files(lite: bool):
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(ROOT).as_posix()
        if any(part in EXCLUDE_DIRS for part in rel.split("/")):
            continue
        if rel in EXCLUDE_FILES:
            continue
        if lite and any(rel == item or rel.startswith(item + "/") for item in LITE_EXCLUDE):
            continue
        yield path, rel


def build(version: str, out_dir: Path, lite: bool) -> Path:
    kind = "lite" if lite else "full"
    name = f"translation-toolkit-{version}-{kind}"
    archive = out_dir / f"{name}.zip"
    out_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        for path, rel in iter_files(lite):
            arcname = f"{name}/{rel}"
            zf.write(path, arcname)
            if rel.endswith(".sh"):
                # 保留可执行位，解压后可直接 ./build.sh
                zf.infolist()[-1].external_attr = 0o100755 << 16
    return archive


def main() -> int:
    parser = argparse.ArgumentParser(description="打包完整版/轻量版")
    parser.add_argument("--version", default=(ROOT / "VERSION").read_text(encoding="utf-8").strip())
    parser.add_argument("--out", default="dist/releases")
    parser.add_argument("--lite", action="store_true", help="只打轻量版")
    parser.add_argument("--full", action="store_true", help="只打完整版")
    args = parser.parse_args()

    out_dir = Path(args.out)
    if not out_dir.is_absolute():
        out_dir = ROOT / out_dir

    builds = []
    if args.lite and not args.full:
        builds = [True]
    elif args.full and not args.lite:
        builds = [False]
    else:
        builds = [False, True]

    for lite in builds:
        archive = build(args.version, out_dir, lite)
        print(f"{'lite' if lite else 'full'}: {archive} ({archive.stat().st_size / 1024:.1f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
