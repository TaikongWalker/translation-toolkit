# dashboard.exe

Windows 一键启动器。双击后：

1. 以 exe 所在目录为工作区；如果该目录没有 `projects/`，弹出文件夹选择框。
2. 调用 `scripts/dashboard_server.py`，随机选择一个本机空闲端口。
3. 等待 `/api/health` 就绪，打开浏览器。
4. 页面底部“停止服务”会关闭本地服务。

启动器依赖本机 Python 3.10+ 和完整工作区文件，不是独立打包的 Python 环境。

## 重新编译

```powershell
.\launcher\build.ps1
```

脚本调用 Windows 自带的 `csc.exe`，输出到工作区根目录的 `dashboard.exe`。

## 命令行参数

```powershell
dashboard.exe D:\path\to\workspace
```

不传参数时使用 exe 所在目录。
