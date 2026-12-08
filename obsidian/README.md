# Babel Translation · Obsidian 插件

在 Obsidian 侧边栏查看翻译项目状态、术语数与逐单元进度，并一键跳到本地对照编辑器。

## 安装（侧载）

1. 把本目录复制到：

```text
<your-vault>/.obsidian/plugins/babel-translation/
```

2. Obsidian → 设置 → 第三方插件 → 关闭安全模式 → 启用 **Babel Translation**。
3. 在插件设置里填：
   - 本地服务地址：默认 `http://127.0.0.1:8787`
   - 项目目录：例如 `projects/underworld`（相对 vault 根目录）

## 前置

本地看板服务需要先启动：

```powershell
python scripts/dashboard_server.py --workspace <工作区>
```

插件只读项目文件；编辑、保存、导出仍在看板里完成。

## 功能

- 侧边栏“翻译工作台”
- 读取 `project.json`、`notes/progress.csv`、`glossary/terms.csv`
- 单元数、汉字数、术语数、状态分布
- 每个单元“对照”按钮，打开：

```text
http://127.0.0.1:8787/#/compare/<slug>/<unit>
```

- 命令面板：“打开翻译工作台”“在浏览器打开看板”

## 限制

- 桌面端 only（需要本地服务）。
- 只支持 vault 内的项目目录。
- 不直接编辑正文；Phase 2 再做 Obsidian 原生双栏与句级高亮。

后端数据契约与看板接口参见 [`../docs/05-前端需求.md`](../docs/05-前端需求.md) 与 [`../dashboard/README.md`](../dashboard/README.md)。
