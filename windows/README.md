# Windows 入口

三个 `.cmd` 都在仓库根目录的 `windows\` 下，双击或在 PowerShell / cmd 里运行都可以。它们会自动切到仓库根目录，再调用对应脚本。

## 1. 检查环境

```powershell
.\windows\setup-windows.ps1
```

自动检查：

- `python`（必需）
- `xelatex`（必需）
- `latexmk`（必需）
- `pandoc`（可选）

缺少时给出 winget 命令。想自动安装：

```powershell
.\windows\setup-windows.ps1 -Install
```

`-Install` 只会执行 `winget install`，不修改系统 PATH 之外的设置；安装完请重开终端。

## 2. 新建项目

```powershell
.\windows\new-project.cmd -Name my-book -Title "书名" -Source "D:\books\book.epub"
```

等价于在仓库根目录运行 `scripts\new-project.ps1`。

## 3. 构建

```powershell
.\windows\build.cmd -Project projects\my-book
.\windows\build.cmd -Project projects\my-book -Clean -Open
```

`build.cmd` 用 `-ExecutionPolicy Bypass` 调 `scripts\build.ps1`，避免 PowerShell 执行策略拦截。

## 4. 看板

```powershell
.\windows\start-dashboard.cmd
```

启动 `http://127.0.0.1:8787/` 并打开浏览器。也可以直接双击 `dashboard.exe`。

## 说明

这些入口只是包装，不改变原有命令。仍然可以直接运行：

```powershell
.\scripts\new-project.ps1 -Name my-book -Title "书名"
.\scripts\build.ps1 -Project projects\my-book
python scripts\dashboard_server.py --workspace .
```
