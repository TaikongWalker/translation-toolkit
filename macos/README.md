# macOS 入口

三个 `.sh` 都在仓库根目录的 `macos/` 下，会自动切到仓库根目录再调用对应脚本。

## 1. 检查环境

```bash
./macos/setup-macos.sh
```

自动检查：

- `python3`（必需）
- `xelatex`（必需）
- `latexmk`（必需）
- `pandoc`（可选）

缺少时给出 Homebrew 命令。想自动安装：

```bash
./macos/setup-macos.sh --install
```

`--install` 会执行 `brew install python pandoc` 和 `brew install --cask mactex`；MacTeX 体积较大，请预留磁盘空间。

## 2. 新建项目

```bash
./macos/new-project.sh --name my-book --title "书名" --source ~/books/book.epub
```

## 3. 构建

```bash
./macos/build.sh --project projects/my-book
./macos/build.sh --project projects/my-book --clean --open
```

## 4. 看板

```bash
./macos/start-dashboard.sh
```

启动 `http://127.0.0.1:8787/` 并打开浏览器。

## 说明

这些入口只是包装，不改变原有命令。仍然可以直接运行：

```bash
python3 scripts/new_project.py --name my-book --title "书名"
python3 scripts/build.py --project projects/my-book
python3 scripts/dashboard_server.py --workspace .
```
