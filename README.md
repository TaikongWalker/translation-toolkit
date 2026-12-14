# 翻译工作区

用于书籍与长篇文章的**英译中**（可扩展至其他语种）翻译工作区。以「原文可追溯、术语可统一、质量可检查、排版可迭代」为目标，源文件用 Markdown 管理，成书用 LaTeX（XeLaTeX）排版，最终导出 PDF。

各项目总体进度与待办见 [`REPORT.md`](REPORT.md)。

## 快速开始

```powershell
# 1. 新建项目（从模板复制，可选自动抽取 EPUB/PDF/MOBI/DOCX/TXT 等）
python scripts/new_project.py --name my-book --title "书名" --source "D:\path\book.epub"
# Windows PowerShell 亦可用：.\scripts\new-project.ps1 -Name my-book -Title "书名" -Source "D:\path\book.epub"

# 2. 进入项目、开始翻译
cd projects\my-book
#    编辑 generated 以外的文件：chapters/*.tex、glossary/terms.csv、notes/context.md

# 3. 构建 PDF（自动生成术语表、目录，编译并做质量检查）
python ..\..\scripts\build.py --project .
# 或在任意位置：python scripts/build.py --project projects/my-book（PowerShell 亦可用 .\scripts\build.ps1）

# 4. 只跑质量检查
python ..\..\scripts\check.py --project .

# 5. 查看进度、首译与复核成本
python ..\..\scripts\progress.py --project . --detail --price-in 0.27 --price-out 1.10
#    复核单价默认沿用首译单价，可加 --review-price-in/--review-price-out 单独指定

# 6. 启动本地看板（在工作区根目录）
python scripts/dashboard_server.py --workspace .

# 7. 打开成果
dist\<slug>.pdf
```

## 一键启动（Windows）

双击根目录的 `dashboard.exe`：

- 自动扫描当前工作区的 `projects/`，启动本地服务并打开浏览器。
- 如果 `dashboard.exe` 不在工作区根目录，会弹出文件夹选择框。
- 页面底部有“停止服务”，关闭后即可退出。
- 启动器依赖本机 Python 3.10+，不是独立打包的运行环境。

重新编译启动器：

```powershell
.\launcher\build.ps1
```

## 本地工作台核心功能

启动 `dashboard.exe` 或 `python scripts/dashboard_server.py --workspace .` 后，除进度总览与成本估算外，内置四大审校工作台模块：

- **双栏对照与注释编辑器（`#/compare/<项目>/<章节>`）**：
  - **智能与手动对齐**：融合术语表/数字/引号锚点的 Gale-Church 双向对齐，自动处理 PDF 跨页切块源文，支持悬停左栏 `↑ 归上段` / `↓ 归下段` 手动锁定微调。
  - **词级联动与行内注释**：划词双向检索术语表与全书双语例句，点击行内 `〔译注N〕` 在段落下方展开编辑/插入/删除，支持拆段、合段、快照 Diff 对比与一键还原。
  - **AI 划词直译与整段/单句润色**：内置 **Gemini 4 Hydrogen / Gemini 4 Carbon / Gemini 2.5 Pro / DeepSeek / OpenRouter / 本地 Ollama** 快捷预设，支持按风格润色、不满意重新生成与多版本切换。
  - **沉浸式长篇审校阅读**：快捷键 `F` 进入暖纸沉浸模式，底部悬浮 HUD 支持「双栏 / 仅看译文」切换、`[` / `]` 跳转质检问题段，并自动记忆各章阅读进度。
- **独立术语表管理页 + 安全全局替换（`#/glossary/<项目>`）**：
  - 支持术语增删改查、正文出现频次与**禁用变体残留扫描**；全局替换提供逐章红绿上下文预览与勾选，自动跳过 LaTeX 命令与 `%` 注释，防止重叠重复替换，写入前自动备份并可选将旧译名加入禁用变体。
- **全书批量质检中心（`#/qa/<项目>`）**：
  - 扫描全书 `A2 / A4 / A5 / A6 / A10 / A13` 问题并精确落到 `(章节, 段落号)`，支持一键直达对照页对应段落，以及安全的 `A4 / A6` 机械标点自动修复。
- **双语对照出版级导出（`scripts/bilingual_export.py`）**：
  - 在「整体报告」页或对照页一键导出整书/单章的 **双语 HTML（可打印+左右/上下版式切换）**、**标准 EPUB 3.0 双语电子书**、**双语 Markdown** 与 **XeLaTeX 左右双栏印刷级 PDF**，输出统一写入 `deliverables/<slug>/`。
- **一键编译与预览 PDF**：在对照页直接触发 XeLaTeX 编译并在新标签页预览最新校样。

## 模型价格（可选）

从 models.dev 拉取当前文本模型价格：

```powershell
python scripts/fetch_pricing.py
```

生成 `dashboard/pricing.json`（不入库）。看板详情页的“模型价格预设”可按模型或提供商搜索，选中后自动填入首译与复核单价。

## 目录结构

```
翻译/
├─ README.md                 本文件：工作区总览与命令
├─ CLAUDE.md                 给 AI 助手的项目约定（每次会话先读）
├─ REPORT.md                 项目总体报告
├─ docs/
│  ├─ 01-工作流.md           标准流程（阶段、交付物、质量门）
│  ├─ 02-翻译规范.md         语言、术语、标点、注释、图表规范
│  ├─ 03-质检清单.md         自动检查项 + 人工审校清单
│  ├─ 04-排版规范.md         LaTeX 文件组织与宏用法
│  ├─ 05-前端需求.md         通用翻译看板的需求与数据契约
│  ├─ 06-项目结构.md         目录、文件与命名约定
│  └─ 07-体量估算.md         翻译任务切分、并发与工时预估
├─ scripts/
│  ├─ _common.py             工作区脚本共享的基础读写与计数工具
│  ├─ new_project.py         跨平台新建项目脚手架
│  ├─ new-project.ps1        PowerShell 新建项目包装脚本
│  ├─ build.py               跨平台一键构建 PDF
│  ├─ build.ps1              PowerShell 一键构建 PDF
│  ├─ extract.py             统一多格式原文抽取调度（EPUB/PDF/MOBI/DOCX/TXT 等）
│  ├─ epub_extract.py        从 EPUB 抽取章节/图片/脚注为 Markdown
│  ├─ mobi_extract.py        从 MOBI 抽取章节/图片为 Markdown（依赖 KindleUnpack）
│  ├─ chunk.py               将长章节无损切分为容量安全的翻译单元
│  ├─ term_candidates.py     从原文提取术语候选
│  ├─ prepare.py             生成 LaTeX 元信息、章序与术语对照表
│  ├─ backmatter.py          生成参考文献与索引（source/backmatter → generated/）
│  ├─ scaffold.py            按抽取结果生成逐章 LaTeX 骨架
│  ├─ init_project.py        写入新项目元数据
│  ├─ align.py               生成原文与译文的段落/句级对齐数据（内容锚点 + Gale-Church + 手动覆盖）
│  ├─ compare_service.py     双栏对照编辑器服务（注释解析、词级双向匹配、划词查询与增删改）
│  ├─ glossary_service.py    独立术语表管理、禁用变体残留扫描与全书安全全局替换服务
│  ├─ qa_service.py          全书批量质检扫描与 A4/A6 安全机械标点自动修复服务
│  ├─ llm_service.py         大模型 API 划词直译与整段/单句润色服务（支持 Gemini / DeepSeek / OpenAI 兼容接口）
│  ├─ review.py              汇总双语审校报告并按条件推进章节状态
│  ├─ check.py               术语一致性、标点、脚注/图数量等检查
│  ├─ check_structure.py     检查项目目录与命名是否符合约定
│  ├─ global_check.py        全书脚注/节/图/字数与占位残留核对（--partial 允许跳过未译章节）
│  ├─ estimate.py            按词数与段落边界预估 agent 任务数与工时
│  ├─ progress.py            按原文词数统计进度，预估首译与复核 token/成本
│  ├─ export.py              通过 Pandoc 导出 md/html/epub/docx 到 deliverables/
│  ├─ bilingual_export.py    双语对照出版级导出引擎（HTML / EPUB 3.0 / Markdown / XeLaTeX 双栏 PDF）
│  ├─ fetch_pricing.py       从 models.dev 拉取模型价格到 dashboard/pricing.json
│  ├─ dashboard_server.py    本地看板服务（进度、双栏对照编辑、导入与成书导出）
│  └─ (build 产物)           见各项目 build/、dist/
├─ dashboard/                本地翻译工作台看板（app.js / compare.js / glossary.js / qa.js）
├─ dashboard.exe             Windows 一键启动器
├─ launcher/                 启动器源码与构建脚本
├─ obsidian/                 Obsidian 侧边栏插件（侧载用）
├─ tests/                    工作区自动化回归测试（unittest）
├─ templates/
│  └─ project/               新项目模板（不要直接在此翻译）
├─ assets/
│  └─ brand/                 品牌素材
├─ projects/
│  └─ <slug>/                每本书/每篇文章一个项目
│     ├─ project.json        书目元数据
│     ├─ main.tex            总装入口
│     ├─ preamble.tex        版式与宏（通用，可项目内覆盖）
│     ├─ frontmatter/        封面、版权、译者说明
│     ├─ chapters/           译文分章（LaTeX）
│     ├─ backmatter/         术语表、参考文献、索引、译后记
│     ├─ source/             原文抽取结果（只读，不改）
│     ├─ figures/            译稿用图（可来自 source/images）
│     ├─ glossary/terms.csv  术语库（唯一权威）
│     ├─ notes/              背景卷宗、风格表、决策记录、进度
│     ├─ generated/          脚本生成，勿手改
│     ├─ build/              编译中间文件
│     └─ dist/               最终 PDF
├─ inbox/                    原始书档与下载（不入库）
├─ deliverables/             成品副本（不入库）
└─ plugins/                  独立插件仓库（不入库）
```

## 标准流程（详见 `docs/01-工作流.md`）

| 阶段 | 名称 | 产出 | 质量门 |
|---|---|---|---|
| 0 | 立项与原文抽取 | `project.json`、`source/` | 章节/图/脚注数量核对 |
| 1 | 通读与背景卷宗 | `notes/context.md`、逐章摘要 | G1 全局理解 |
| 2 | 术语提取与定名 | `glossary/terms.csv` v1 | G2 术语冻结 |
| 3 | 试译校准 | 1000–2000 字样章、风格表 | G3 风格确认 |
| 4 | 分章初译 | `chapters/*.tex` | 每章自检 |
| 5 | 双语审校 | 审校记录、修订稿 | G4 准确性 |
| 6 | 单语润色 | 定稿 | G5 可读性 |
| 7 | 排版与终检 | PDF 校样 | G6 交付 |

**贯穿全程的三条铁律：**

1. **术语表是法律。** 已定名术语不得临时发挥；新术语先入表再使用。
2. **原文是唯一依据。** 不遗漏、不增写、不“顺”掉信息；歧义保留并在译者注中说明。
3. **注释和配图是正文的一部分。** 原文脚注、图注、表格、题词、献词都必须落地，数量可自动核对。

## 环境依赖

| 工具 | 用途 | 状态 |
|---|---|---|
| TeX Live / TinyTeX + XeLaTeX | 排版与 PDF | 已就绪（TeX Live 2026，TinyTeX；长脚注项目需 `bigfoot`、`ncctools`） |
| latexmk | 自动多次编译 | 已就绪 |
| Python 3.10+ | 抽取、检查、生成脚本 | 已就绪（3.14） |
| `mobi`（KindleUnpack） | MOBI 解包（仅 MOBI 项目需要） | `python -m pip install mobi` |
| Noto Serif SC / Noto Sans SC / 楷体 | 中文字体 | 已安装 |
| Palatino Linotype | 西文字体 | 已安装 |

Python 脚本仅依赖标准库，无需 `pip install`。

## 当前项目

- `projects/acid-communism/` — Mark Fisher / Matt Colquhoun, *Acid Communism*（Radical Reprint #13, 2020；Anti-Copyright）。原稿归档于 `source/original/`；已完成导读与费舍未完成导论的初译、自校、独立双语审校与单语润色（版本 0.3），56 条术语，PDF 37 页，见 `dist/acid-communism.pdf`。
- `projects/leeds-cybernetic-fugue/` — Adam E. Leeds, “Dreams in Cybernetic Fugue: Cold War Technoscience, the Intelligentsia, and the Birth of Soviet Mathematical Economics”（*Historical Studies in the Natural Sciences* 46:5, 2016, pp. 633–668）。已抽取原文 5 章、108 条脚注（无图无表）；术语表 152 条；摘要、正文五章、致谢与译后记完成初译、自校、独立双语审校、单语润色与终检（版本 0.9 校样）；PDF 59 页，见 `dist/leeds-cybernetic-fugue.pdf`。待补译者署名与版权状态后可升 1.0 定稿。
- `projects/simple-macroeconomics-ai/` — Daron Acemoglu, *The Simple Macroeconomics of AI*（NBER WP 32487, 2024）。正文 4 节、在线附录、33 条脚注、3 图、2 表全部初译；术语 94 条；版本 0.2，PDF 80 页，见 `dist/simple-macroeconomics-ai.pdf`；已过独立双语复核（A 类零）。
- `projects/ai-mass-unemployment-ubi/` — Frank Schmid, *Artificial Intelligence, Mass Unemployment, and the Optimal Financing of Universal Basic Income*（2026-11-08 版）。10 节、附录 A—C、25 条脚注、2 图、4 表全部初译；术语 157 条；版本 0.2，PDF 101 页，见 `dist/ai-mass-unemployment-ubi.pdf`；已过独立双语复核（修订 3 项）。
- `projects/underworld/` — Don DeLillo, *Underworld*（Scribner, 1997）。MOBI 经 KindleUnpack 抽取为 35 个文件、274,106 词；术语 372 条（全部 final）；全书 34 个单元初译、审校、润色与逐章深度精修完成（413,136 字，序章至结论，含致谢与献词），版本 1.0，PDF 817 页，见 `dist/underworld.pdf`。
- `projects/white-noise/` — Don DeLillo, *White Noise*（Viking, 1985）。PDF 转档抽取为 40 章、101,270 词；40/40 章完成初译、双语审校、单语润色与终检（154,109 字），术语 158 条（136 final），版本 1.0，PDF 331 页，见 `dist/white-noise.pdf`。
- `projects/everything-was-forever/` — Alexei Yurchak, *Everything Was Forever, Until It Was No More: The Last Soviet Generation*（Princeton UP, 2005）。已抽取 15 个文件、117,312 词、376 条脚注、23 幅插图；已生成 8 章 LaTeX 骨架；术语表 212 条（211 条已定名，仅 Generation P 待定）；背景卷宗、风格表、决策记录已建立。正文第 1—7 章与结论已全部初译完成（186,665 字，原注 376 条齐全，23 幅图），致谢与献词已译；正文、结论与致谢已完成双语审校、单语润色与文本终检；PDF 377 页（含参考文献与索引），可在 `dist/` 查看。下一步为确认版权/出版社信息，并完成译者说明与译后记定稿。
