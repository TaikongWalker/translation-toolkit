# Linux 入口

三个 `.sh` 都在仓库根目录的 `linux/` 下，会自动切到仓库根目录再调用对应脚本。

## 1. 检查环境

```bash
./linux/setup-linux.sh
```

自动检查：

- `python3`（必需）
- `xelatex`（必需）
- `latexmk`（必需）
- `pandoc`（可选）

缺少时给出对应发行版的安装命令。想自动安装：

```bash
./linux/setup-linux.sh --install
```

会自动识别 `apt-get`、`dnf` 或 `pacman`，非 root 用户会使用 `sudo`。

## 2. 新建项目

```bash
./linux/new-project.sh --name my-book --title "书名" --source ~/books/book.epub
```

## 3. 构建

```bash
./linux/build.sh --project projects/my-book
./linux/build.sh --project projects/my-book --clean --open
```

## 4. 看板

```bash
./linux/start-dashboard.sh
```

启动 `http://127.0.0.1:8787/` 并打开浏览器。

## 说明

这些入口只是包装，不改变原有命令。仍然可以直接运行：

```bash
python3 scripts/new_project.py --name my-book --title "书名"
python3 scripts/build.py --project projects/my-book
python3 scripts/dashboard_server.py --workspace .
```
