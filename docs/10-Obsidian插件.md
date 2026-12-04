# Obsidian 插件：可行性与路线

日期：2026-12-04  
状态：Phase 1 原型

## 1. 结论

可以做，但不建议把整套 Python/LaTeX 工具链塞进插件。

推荐 **“Obsidian 前端 + 本地服务”**：

- Obsidian 负责：项目面板、原文/译文阅读、术语查询、跳转对照、笔记。
- 本地 `dashboard_server.py` 负责：导入、对齐、保存、导出、LaTeX/PDF、质检。
- 插件通过 `http://127.0.0.1:8787` 打开或嵌入现有看板，不重复实现重型逻辑。

这样既能马上用，又不会把插件做成一个难以维护的“Electron 里再套一个应用”。

## 2. 能映射到 Obsidian 的功能

| 工作区功能 | Obsidian 里的形态 | 可行性 |
|---|---|---|
| 项目列表 | 侧边栏 / 自定义 View | 高 |
| 进度与状态 | 面板表格，读 `project.json`、`progress.csv` | 高 |
| 术语表 | 搜索、悬浮提示、插入译名 | 高 |
| 原文/译文对照 | 双栏 Markdown View 或嵌入看板 | 中 |
| 句级高亮 | CodeMirror 6 装饰器 | 中 |
| 段落保存 | Vault API 直接写 Markdown；TeX 走本地服务 | 高 |
| 导入 EPUB/PDF/DOCX | 调本地服务；插件不做解析 | 高 |
| 导出 DOCX/EPUB/PDF | 调本地服务或 Pandoc | 高 |
| 审校报告 | 读 `notes/reviews/*.md`，渲染问题表 | 高 |
| 整体报告 | 调 `/api/report` 或读 `notes/report.json` | 高 |
| 抽样审校 | 调 `audit.py` 的 JSON 输出 | 中 |

## 3. 三种架构

### A. 纯 TypeScript 插件

插件自己解析 Markdown、做对齐、写文件、导出。

- 优点：不依赖 Python，安装即用。
- 缺点：EPUB/PDF/DOCX 解析、LaTeX、质检、术语检查都要重写；插件体积和维护成本高。
- 适合：只做 Markdown 项目的轻量翻译。

### B. 薄客户端（推荐）

插件是本地服务的第二前端：状态面板、术语、打开对照页、触发导入/导出。

- 优点：复用现有能力，迭代快；插件代码少。
- 缺点：必须启动本地服务；移动端不可用。
- 适合：桌面端、个人译者、已有工作区。

### C. 混合

Phase 1 薄客户端；Phase 2 用 CodeMirror 6 做原生双栏与句级高亮；重型任务仍交给服务。

- 优点：体验逐步接近原生 Obsidian。
- 缺点：两套渲染逻辑，需要约定数据格式。
- 建议：先 B，验证使用频率后再做 C。

## 4. Phase 1 原型

已提供 `obsidian/` 目录，可直接复制到 vault：

```text
<vault>/.obsidian/plugins/babel-translation/
├─ manifest.json
├─ main.js
├─ styles.css
└─ README.md
```

功能：

- 侧边栏“翻译工作台”面板
- 读取 `project.json`、`notes/progress.csv`、`glossary/terms.csv`
- 显示单元数、状态分布、汉字数、术语数
- 逐单元“对照”按钮，打开本地看板 `#/compare/<slug>/<unit>`
- “打开看板”“刷新”
- 设置：服务地址、项目目录（相对 vault）

限制：

- 只读状态；编辑仍在看板里完成。
- 需要本地服务运行。
- 桌面端 only。

## 5. Phase 2 原生对照

- 自定义 `ItemView`，左右两个 `MarkdownView` 或 CM6 编辑器。
- 读 `notes/alignment/<unit>.json`，按段落滚动同步。
- 点击中文句，给英文句加 decoration；句数不一致时降级为段落高亮。
- 段落保存：Markdown 项目直接写 vault；TeX 项目调 `/api/paragraph`。
- 术语面板：输入时匹配 `terms.csv`，支持插入和“禁用译名”提示。

## 6. Phase 3 导入/导出

- 命令面板：“新建翻译项目”“导入原文”“导出当前单元”。
- 调本地服务的新 API：`/api/import`、`/api/export`。
- 导入向导弹窗：选择文件 → 预览章节 → 选择项目目录 → 生成 `source/` 与 `progress.csv`。
- 导出：Markdown/DOCX/EPUB/PDF，显示目标路径与覆盖确认。

## 7. 数据约定

插件只认工作区结构，不认具体书名：

```text
<project>/
├─ project.json
├─ source/*.md
├─ chapters/*.tex 或 chapters/*.md
├─ glossary/terms.csv
├─ notes/progress.csv
├─ notes/reviews/*.md
└─ notes/alignment/*.json
```

如果项目目录不在 vault 内，Obsidian 无法直接读；Phase 1 只支持 vault 内项目，或通过本地服务 API 读。

## 8. 风险

- **双前端不一致**：看板与插件各有一套状态，必须约定同一数据源。
- **文件写入冲突**：Obsidian 编辑器与看板同时改同一段，需要锁或“最后写入者赢”提示。
- **移动端**：本地服务不可达；插件标记 desktop only。
- **CSP/iframe**：不同 Obsidian 版本对 iframe 限制不同，Phase 1 用“打开浏览器”而不是强依赖 iframe。
- **发布**：Obsidian 社区插件需要 GitHub release、manifest、版本号与审核；原型阶段先侧载。

## 9. 建议

先做 B 的 Phase 1，观察是否真的需要在 Obsidian 里逐段编辑。如果大部分时间仍在看板，保持薄客户端即可；如果阅读与查术语发生在 Obsidian，再做 Phase 2 的双栏与句级高亮。
