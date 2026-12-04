# 翻译工作区 · Translation Toolkit

[![CI](https://github.com/TaikongWalker/translation-toolkit/actions/workflows/ci.yml/badge.svg)](https://github.com/TaikongWalker/translation-toolkit/actions/workflows/ci.yml)

面向书籍与长文的英译中工作流：Markdown 管理原文，LaTeX（XeLaTeX）排版成书，术语表与脚本保证一致性，质量检查可自动运行。

当前形态是“工作区 + 看板”；下一阶段收敛成可安装的本地翻译工作台：导入原文 → 分章分段 → 人工/agent 翻译 → 对照审校 → 质检 → 导出。稿件与密钥默认只留在本机。

> **内容边界**：本仓库只包含工具链、文档与空白项目模板，**不包含任何书籍原文、译文或电子书文件**。使用本工具翻译作品前，请自行确认你拥有该作品的翻译与分发授权。

## 目录

- [核心特性](#核心特性)
- [下载版本](#下载版本)
- [快速开始](#快速开始)
- [平台入口](#平台入口)
- [标准流程](#标准流程)
- [可选工具](#可选工具)
- [源文件格式](#源文件格式)
- [输出格式](#输出格式)
- [面向 agent](#面向-agent)
- [思维阁：译者文风](#思维阁译者文风)
- [目录结构](#目录结构)
- [产品路线：本地翻译工作台](#产品路线本地翻译工作台)
- [Obsidian 插件](#obsidian-插件)
- [与同类项目的区别](#与同类项目的区别)
- [已知限制](#已知限制)
- [许可证](#许可证)

## 核心特性

- 从常见阅读文本格式抽取章节与清单：EPUB、PDF、TXT、Markdown、HTML、DOCX、ODT、RTF、FB2、MOBI/AZW3
- 以 `glossary/terms.csv` 为唯一权威，检查术语一致性与禁用译名
- 一个项目一本书：分章 `.tex`、自动生成目录与术语表、XeLaTeX 编译 PDF
- 通过 Pandoc 导出 EPUB / DOCX / HTML / Markdown，PDF 仍由 XeLaTeX 生成
- 自动核对脚注数、图数、节数、TODO 残留、标点与数字
- 开译前按字数与章节估算任务数、agent 数、并发轮次与工时（`scripts/estimate.py`）
- 段落级对照阅读：原文/译文双栏、句级高亮、段落保存与 tex/md/txt 导出（`scripts/align.py` + 看板）
- 项目整体报告：总耗时、句子数、译注数、抽样占比、token 与成本估算（看板“整体报告”标签）
- 看板内新建/导入项目（EPUB/PDF/TXT/MD/HTML/DOCX）与导出 Markdown/HTML/EPUB/DOCX
- Obsidian 插件（Phase 1）：侧边栏查看项目状态、术语与单元进度，跳转本地对照页（`obsidian/`）
- 把原文参考文献与索引转换为 LaTeX 并纳入成书
- 项目模板 + 脚手架，几分钟内开始一本新书
- **Agent native**：每个阶段都有 `--json` 命令、稳定退出码与机器契约（`AGENTS.md`、`agent/capabilities.json`）
- **思维阁**：可选择译者文风档位，作为可执行的约束而非模仿（`styles/`）

## 下载版本

- **完整版**：包含工作流、看板、启动器
- **轻量版**：只包含工作流、脚本、模板和文档，不含 `dashboard/`、`launcher/`、`dashboard.exe`
- **Windows 完整版**额外含 `dashboard.exe` 启动器；macOS 与 Linux 共用同一份源码包，直接运行 `python3 scripts/dashboard_server.py` 或 `./dashboard.sh`，不需要单独的平台包

两个版本的项目结构和数据格式完全相同。轻量版仍可用 `scripts/progress.py` 查看进度与成本。

发布页会同时提供 `translation-toolkit-<version>-full.zip` 与 `-lite.zip`。

## 快速开始

环境：

- Python 3.10+（核心脚本仅用标准库）
- TeX Live / MacTeX / MiKTeX，需 `xelatex` + `latexmk`
- 可选：Pandoc（EPUB/DOCX/HTML 导出）、MarkItDown（PDF/HTML 抽取）

支持 Windows、macOS、Linux。Windows 可用 PowerShell 脚本，也可直接用 Python 入口；macOS 和 Linux 都用 Python 入口或根目录的 `.sh` 包装，但系统依赖、字体和安装方式分别说明。

本工具**不内置翻译模型**：原文抽取、术语、检查与排版由工具负责，译稿由人或 agent 写入 `chapters/*.tex`。agent 可从 `AGENTS.md` 与 `.claude/skills/` 进入。

### Windows

```powershell
git clone https://github.com/TaikongWalker/translation-toolkit.git
cd translation-toolkit

# 新建项目；按扩展名自动抽取（EPUB/PDF/TXT/MD/HTML/DOCX/ODT/RTF/FB2/MOBI/AZW3）
.\scripts\new-project.ps1 -Name my-book -Title "书名" -Source "D:\books\book.epub"

cd projects\my-book
# 编辑 glossary/terms.csv、notes/context.md、notes/style.md，然后逐章翻译
..\..\scripts\build.ps1          # 生成元数据/参考文献/索引 → 编译 → 质量检查
..\..\scripts\build.ps1 -Clean -Open
```

### macOS

环境：macOS 12+、Xcode Command Line Tools、Python 3.10+、MacTeX。

```bash
xcode-select --install
brew install python pandoc
brew install --cask mactex        # 或从 tug.org/mactex 下载安装

git clone https://github.com/TaikongWalker/translation-toolkit.git
cd translation-toolkit

./new-project.sh --name my-book --title "书名" --source ~/books/book.epub

cd projects/my-book
# 编辑 glossary/terms.csv、notes/context.md、notes/style.md，然后逐章翻译
../../build.sh                   # 生成元数据/参考文献/索引 → 编译 → 质量检查
../../build.sh --clean --open
```

macOS 自带 Songti SC、Palatino，模板会自动使用，不需要额外安装中文字体。

### Linux

环境：Python 3.10+、TeX Live（含 ctex 与中文字体）、latexmk；可选 Pandoc。

Debian / Ubuntu：

```bash
sudo apt install python3 texlive-xetex texlive-lang-chinese latexmk pandoc fonts-noto-cjk
```

Fedora：

```bash
sudo dnf install python3 texlive-xetex texlive-lang-chinese latexmk pandoc google-noto-sans-cjk-fonts google-noto-serif-cjk-fonts
```

Arch：

```bash
sudo pacman -S python texlive-xetex texlive-langchinese latexmk pandoc noto-fonts-cjk
```

然后：

```bash
git clone https://github.com/TaikongWalker/translation-toolkit.git
cd translation-toolkit

./new-project.sh --name my-book --title "书名" --source ~/books/book.epub

cd projects/my-book
# 编辑 glossary/terms.csv、notes/context.md、notes/style.md，然后逐章翻译
../../build.sh                   # 生成元数据/参考文献/索引 → 编译 → 质量检查
../../build.sh --clean --open
```

Linux 优先使用 Noto Serif/Sans CJK SC；未安装时回退到 TeX Live 自带的 Fandol。

也可以直接调用 Python，参数与 PowerShell 一致：

```bash
python3 scripts/new_project.py --name my-book --title "书名"
python3 scripts/build.py --project projects/my-book --json
```

模板会自动选择本机可用的字体：Windows 用宋体/黑体，macOS 用 Songti SC，Linux 用 Noto CJK 或 Fandol。缺少中文字体时先安装 Noto Serif/Sans CJK SC。

产物在 `projects/<slug>/dist/<slug>.pdf`，同时复制一份到工作区根目录的 **`成品/<slug>/`**，便于直接查找。

## 平台入口

三个平台目录各提供四个包装，都会自动切到仓库根目录：

| 平台 | 目录 | 检查环境 | 新建项目 | 构建 | 看板 |
|---|---|---|---|---|---|
| Windows | `windows\` | `setup-windows.ps1` | `new-project.cmd` | `build.cmd` | `start-dashboard.cmd` |
| macOS | `macos/` | `setup-macos.sh` | `new-project.sh` | `build.sh` | `start-dashboard.sh` |
| Linux | `linux/` | `setup-linux.sh` | `new-project.sh` | `build.sh` | `start-dashboard.sh` |

```powershell
.\windows\setup-windows.ps1
.\windows\new-project.cmd -Name my-book -Title "书名"
.\windows\build.cmd -Project projects\my-book
.\windows\start-dashboard.cmd
```

```bash
./macos/setup-macos.sh
./macos/new-project.sh --name my-book --title "书名"
./macos/build.sh --project projects/my-book
./macos/start-dashboard.sh
```

Linux 把 `macos` 换成 `linux` 即可。各目录的 `README.md` 有详细说明。

## 标准流程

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

三条铁律：

1. **术语表是法律。** 已定名术语不得临时发挥；新术语先入表再使用。
2. **原文是唯一依据。** 不遗漏、不增写、不“顺”掉信息；歧义保留并在译者注中说明。
3. **注释和配图是正文的一部分。** 原文脚注、图注、表格、题词、献词都必须落地，数量可自动核对。

审校与润色分两步：先用 `review.py` 修阻断/重要问题并推进到“审校”，再单独做一轮单语润色。润色只处理文风、语序、搭配与对白，不夹带事实修订。

详见 [`docs/01-工作流.md`](docs/01-工作流.md)、[`docs/02-翻译规范.md`](docs/02-翻译规范.md)、[`docs/03-质检清单.md`](docs/03-质检清单.md)、[`docs/04-排版规范.md`](docs/04-排版规范.md)、[`docs/08-体量估算.md`](docs/08-体量估算.md)。

### 审校报告汇总

审校报告放在 `notes/reviews/<unit>.md`，用一张表记录问题。`review.py` 会读取“严重度”列并统计阻断/重要/次要：

```bash
python scripts/review.py status --project .
python scripts/review.py apply --project . --unit ch00
```

- `status` 只读，汇总每个单元的问题数
- `apply` 在无阻断问题时把 `progress.csv` 推进到“审校”
- 仍有阻断时默认拒绝推进，确需强制用 `--force`

报告格式与命令行输出见 `scripts/review.py` 顶部说明。

## 可选工具

以下两个组件不参与核心翻译流程，可按需启用。

### 本地看板（可选）

完整版包含看板。Windows 可双击根目录的 `dashboard.exe`；三个平台都可以直接运行：

```bash
python3 scripts/dashboard_server.py --workspace .
```

打开 `http://127.0.0.1:8787/`。静态导出：

```bash
python3 scripts/dashboard_server.py --workspace . --export dashboard/data.json
```

模型价格：

```bash
python3 scripts/fetch_pricing.py
```

从 models.dev 拉取文本模型价格，生成 `dashboard/pricing.json`（不入库）。看板可按模型/提供商搜索，选中后填入首译与复核单价。

`dashboard.exe` 仅适用于 Windows；macOS 与 Linux 用上面的 Python 命令。轻量版不包含 `dashboard/`、`launcher/`、`dashboard.exe`，但 `scripts/progress.py` 仍可用于进度与成本估算。

看板会同时显示每个项目的**翻译编排预估**：剩余任务数、agent 数、并发轮次、总 agent 工时与墙钟时间；详情页按“剩余 / 全书”口径切换，逐单元表也会列出每章的任务数与预计工时。

### 翻译体量预估

开译前先算清楚要切多少任务、开多少 agent、跑多久：

```bash
python scripts/estimate.py --project projects/my-book --detail
python scripts/estimate.py --project projects/my-book --budget 8000 --concurrency 5 --json
```

输出待译单元、原文词数、预计译文汉字、任务数、agent 数、并发轮次、agent 工时与墙钟时间。切分按段落边界进行，不拆段；单段超过预算时保留整段。

常用参数：

| 参数 | 默认 | 说明 |
|---|---:|---|
| `--budget` | `6000` | 每个 agent 的原文词数预算 |
| `--concurrency` | `10` | 同时运行的 agent 数 |
| `--compare` | `5,10,20` | 并发对照 |
| `--wpm` | `400` | 单个 agent 每分钟翻译词数 |
| `--overhead` | `5` | 每个任务的准备与自检分钟数 |
| `--passes` | `1` | 翻译轮数；含返工可填 2 |

估算只含首译生成与单任务开销，不含审校、事实核查和人工阅读。口径与 JSON 字段见 [`docs/08-体量估算.md`](docs/08-体量估算.md)。

## 源文件格式

`scripts/extract.py` 是统一抽取入口，按扩展名自动选择后端，输出格式与 EPUB 抽取一致（`source/*.md` + `manifest.csv`）。

| 格式 | 后端 | 说明 |
|---|---|---|
| `.epub` | 内置 | 保留章节、脚注、图片、表格，效果最好 |
| `.pdf` | MarkItDown → pdftotext → PyMuPDF | 三者取其一；扫描版需先 OCR；不保留脚注编号与图片 |
| `.docx` | 内置 / MarkItDown | 内置保留标题样式与脚注位置 |
| `.txt` `.text` `.md` `.markdown` | 内置 | 按 Markdown 标题、`第一章 / Chapter N` 或空行切分 |
| `.html` `.htm` `.xhtml` | MarkItDown / 内置 | 保留标题与段落 |
| `.odt` `.rtf` `.fb2` | 内置 | 基础转换；复杂排版与图片可能丢失 |
| `.mobi` `.azw3` `.azw` | Calibre | 需 `ebook-convert`，先转 EPUB 再抽取 |

可选依赖：

```powershell
pip install "markitdown>=0.1.9"     # PDF/HTML 首选后端
# PDF 备选：安装 poppler（pdftotext）或 pip install pymupdf
# MOBI/AZW3：安装 Calibre
```

> MarkItDown 装在用户 site-packages 时，请用普通模式运行 `python scripts/extract.py`，不要加 `-I`（`-I` 会禁用用户 site-packages）。可用 `--engine native` 强制使用内置后端，或用 `--list-formats` 查看当前可用性。

## 输出格式

PDF 是主格式，由 XeLaTeX 排版；其他格式通过 Pandoc 从同一份 LaTeX 稿导出：

```powershell
python scripts/export.py --project . --format md
python scripts/export.py --project . --format html
python scripts/export.py --project . --format epub
python scripts/export.py --project . --format docx
python scripts/export.py --project . --format all
python scripts/export.py --check            # 检查 Pandoc 是否可用
```

- 安装 Pandoc：`winget install JohnMacFarlane.Pandoc`（Windows）、`brew install pandoc`（macOS）、`sudo apt install pandoc`（Debian/Ubuntu）
- 输出到 **`成品/<slug>/<slug>.<ext>`**（未使用 `projects/` 结构时退回 `dist/`）；图片在 EPUB/DOCX 中嵌入，HTML 使用 `--embed-resources`
- TikZ 图会先用 XeLaTeX 编译为 PNG 再嵌入；需要 `xelatex` 与 PyMuPDF（`pip install pymupdf`）
- 章节自动编号为“第一章 …”，脚注、译者注、图注、引文保留
- 版式会简化：复杂表格、索引双栏、精确分页只在 PDF 中保留
- `--include-backmatter` 可把术语表、参考文献、索引一起导出

## 面向 agent

仓库从一开始就按“直接给 agent 用”设计：

- `AGENTS.md`：agent 入口、命令契约、推荐工作循环、硬性规则。
- `agent/capabilities.json`：机器可读的命令索引、读写文件、JSON schema、退出码。
- `agent/schemas/`：`status`、`check`、`global_check` 的 JSON Schema。
- `.claude/skills/`：十个阶段技能，可直接被 Claude Code 调用。
- 所有检查命令支持 `--json`：stdout 只有一份 JSON，日志不混入；退出码 0/1 区分阻断。

一条命令看全书状态：

```powershell
python scripts/status.py --project projects/my-book --json
```

返回项目阶段、术语统计、章节 TODO、`check.py` 与 `global_check.py` 的完整结果，以及阻断项列表。

### 容量控制

长章节或长书容易撞上下文上限。工具默认输出已尽量收紧，仍不够时：

```powershell
python scripts/status.py --project . --json --summary          # 约 1–2 KB
python scripts/check.py --project . --unit ch03 --json         # 只查一章
python scripts/check.py --project . --unit ch03 --json `
  --max-issues 20 --offset 0 --compact                         # 分页取问题
python scripts/global_check.py --project . --json --summary    # 只看结构汇总
python scripts/chunk.py --project . --unit ch03 --out chunks/ch03 --json
python scripts/chunk.py --status chunks/ch03 --json
python scripts/chunk.py --merge-dir chunks/ch03 --output chapters/ch03.md
```

- `chunk.py` 只在段落边界切分，不拆句子与脚注；`lossless=true` 表示按 `plan.json` 拼回与原文逐字一致。
- `--status` 检查缺块和空块；`--merge-dir` 按 `plan.json` 顺序合并，缺块会直接报错。
- 降载只减少输出或单次输入，不摘要、不删减原文。

### 随机抽样复核

用于全书难免漏检时，用可复现的随机抽样估计残余错误率。

```powershell
python scripts/audit.py inventory --project .                 # 建立段落配对清单
python scripts/audit.py verify --project . --json             # 校验对照文件是否过时
python scripts/audit.py recheck --project . --json            # 列出按正文刷新过的段落
python scripts/audit.py plan --project . --size 20 --seed 42 --round 1 --json
python scripts/audit.py record --project . --id ch03:p012 --result omission --note "漏了第二句"
python scripts/audit.py stats --project . --json               # 覆盖率、错误率、95% 区间
python scripts/audit.py report --project .                     # notes/audit/report.md
```

- 段落级配对，按单元分层抽样；默认不重复抽同一段，支持多轮。
- 每段附自动标记：数字缺失、占位、英文残留、术语缺失、译文缺失。
- `stats` 给出 Wilson 95% 区间与估计残余错误数；最近 N 轮无新增错误且覆盖率达标时才建议停止。
- 抽样记录与发现写在 `notes/audit/`，固定 `--seed` 可复现。
- 要独立重复实验而非扩大覆盖，可用 `--with-replacement`。
- `verify` 会检查 `notes/_<unit>_pairs.md` 是否仍与当前 `chapters/*.tex` 一致：内容相近则按正文刷新 target，无法匹配的标记为 stale 并在抽样中排除。对照文件是快照，正文润色后应先跑这一步。

### 抽多少段才够

`sample_size.py` 直接回答“跑多少轮、抽多少段”：

```powershell
python scripts/sample_size.py --project . --margin 0.01 --confidence 0.95 --json
python scripts/sample_size.py --table
```

零错误样本的常用结论（rule of three）：

| 目标残余率上界 | 90% 置信 | 95% 置信 | 99% 置信 |
|---:|---:|---:|---:|
| 5% | 45 | 59 | 90 |
| 2% | 114 | 149 | 228 |
| 1% | 230 | 299 | 459 |
| 0.5% | 460 | 598 | 919 |
| 0.1% | 2302 | 2995 | 4603 |

- 给出总段落数时自动做有限总体校正（如 4000 段、1%、95% → 288 段）。
- 已复核若干段时，用 `--reviewed N --observed K` 计算当前上界与还差多少段。
- 这给出的是**错误率上界**，不是“绝对无遗漏”的证明；前提是随机抽样、独立复核、能发现被抽段落的错误。

### 选全量还是抽样

两种模式都先做**全量自动结构检查**（术语、标点、脚注/图数量、数字、TODO），区别只在语义复核的覆盖：

```powershell
python scripts/qa.py --project . --mode full       # 全书每段都生成复核任务
python scripts/qa.py --project . --mode sample      # 按样本量抽样
python scripts/qa.py --project . --mode structural  # 只做自动检查
python scripts/qa.py --project . --mode sample --save   # 记住选择
```

- `full`：任务写入 `notes/qa/full-plan.json`，不直接刷屏
- `sample`：自动读取 `sample_size.py` 的样本量，分轮写入 `notes/audit/round-*.json`
- 输出带粗略 token 估算：本次复核 vs 全书复核，以及节省比例
- `--save` 把 `qa_mode` 写进 `project.json`，之后直接 `qa.py --project .` 即沿用

## 思维阁：译者文风

```powershell
python scripts/style.py --list
python scripts/style.py --show academic-faithful
python scripts/style.py --apply plain-modern --project projects/my-book
```

档位是“可执行的风格约束”，不是模仿某位译者：

| id | 名称 | 状态 | 适用 |
|---|---|---|---|
| `academic-faithful` | 学术忠实体 | stable | 学术专著、理论文本（默认） |
| `plain-modern` | 现代平实体 | stable | 普及读物、报告 |
| `literary-fluent` | 文学流畅体 | experimental | 随笔、小说、文学引文 |
| `classical-concise` | 古典凝练体 | experimental | 序跋、题词、史料引文 |

`--apply` 写入 `notes/style.selected.md` 与 `project.json` 的 `style_id`；项目特有的 `notes/style.md` 仍然优先。详见 `styles/README.md`。

> 思维阁目前为实验性功能，风格描述均为本项目自写，不复制任何受版权保护的译文。

## 目录结构

```
translation-toolkit/
├─ AGENTS.md                 agent 入口：命令契约与工作循环
├─ CLAUDE.md                 给 AI 助手的协作约定
├─ agent/
│  ├─ capabilities.json      机器可读的命令与输出索引
│  └─ schemas/               status / check / global_check 的 JSON Schema
├─ .claude/skills/           阶段技能：立项、初译、审校、润色、终检、选文风、抽样、样本量、质检模式、导出
├─ styles/                   思维阁：译者文风档位
├─ docs/                     工作流、翻译规范、质检、排版、看板需求、项目结构
├─ build.sh                   macOS 与 Linux 构建入口
├─ new-project.sh             macOS 与 Linux 新建项目入口
├─ windows/                   Windows 检查 / 新建 / 构建 / 看板入口
├─ macos/                     macOS 检查 / 新建 / 构建 / 看板入口
├─ linux/                     Linux 检查 / 新建 / 构建 / 看板入口
├─ scripts/
│  ├─ new-project.ps1         Windows 新建项目脚手架
│  ├─ new_project.py          跨平台新建项目
│  ├─ build.ps1               Windows 一键构建（-Json 输出单行 JSON）
│  ├─ build.py                跨平台一键构建（--json 输出单行 JSON）
│  ├─ status.py              项目总状态（agent 首选入口）
│  ├─ style.py               思维阁档位管理
│  ├─ chunk.py               长章无损分块
│  ├─ audit.py               随机抽样复核与残余错误估计
│  ├─ sample_size.py         抽样样本量与统计功效计算
│  ├─ qa.py                  统一质检入口：全量 / 抽样 / 仅自动检查
│  ├─ export.py              Pandoc 多格式导出（EPUB/DOCX/HTML/MD）
│  ├─ extract.py             统一原文抽取（多格式）
│  ├─ epub_extract.py        EPUB 抽取后端
│  ├─ scaffold.py            生成逐章 LaTeX 骨架
│  ├─ prepare.py             元信息、章序、术语表
│  ├─ backmatter.py          参考文献与索引
│  ├─ check.py               项目级质量检查
│  ├─ global_check.py        全书结构核对
│  ├─ term_candidates.py     术语候选提取
│  ├─ init_project.py        写入元数据
│  ├─ progress.py            进度与首译/复核成本
│  ├─ estimate.py            体量、任务数、agent 数与工时预估
│  ├─ dashboard_server.py    本地看板服务 / JSON 导出
│  ├─ fetch_pricing.py       从 models.dev 拉取模型价格
│  ├─ check_structure.py     项目结构与命名检查
│  └─ package_release.py     打包完整版/轻量版
├─ dashboard/                可选：本地看板前端
├─ launcher/                 可选：Windows 启动器源码
├─ dashboard.exe             可选：Windows 一键启动器
├─ _template/                项目模板（不要直接在这里翻译）
├─ 成品/                     成品副本（本地，不入库）
└─ projects/                 你的项目（.gitignore 已忽略）
```

每个项目内部：

```
project/
├─ main.tex / preamble.tex   总装与版式
├─ project.json              书目元数据（唯一来源）
├─ frontmatter/              封面、版权页、献词、译者说明、致谢
├─ chapters/                 译文分章
├─ backmatter/               术语表、参考文献、索引、译后记
├─ glossary/terms.csv        术语库（唯一权威）
├─ notes/                    背景卷宗、风格表、决策、进度、审校记录
├─ source/                   原文抽取结果（只读）
├─ generated/                脚本生成，勿手改
├─ build/                    编译中间文件
└─ dist/                     最终 PDF
```

## 产品路线：本地翻译工作台

目标：单机运行、无需账号、打开即用；原文、译文、术语和密钥都留在本地。

| 阶段 | 内容 | 状态 |
|---|---|---|
| v0.14 | 段落级对照、句级高亮、段落编辑、tex/md/txt 导出；看板分标签 | 已完成 |
| v0.15 | 看板内“新建/导入项目”向导，导入 EPUB/PDF/TXT/MD/DOCX/HTML；导出面板 | 下一步 |
| v0.16 | 句级重译、模型/API 配置、任务队列、翻译记忆 | 计划 |
| v0.17 | 审校问题清单、整体报告（耗时/成本/句数/覆盖率）、抽样统计面板 | 计划 |
| v1.0 | Windows/macOS 安装包、自动备份、崩溃恢复、自动更新 | 计划 |

详细拆解见 [`docs/09-本地翻译软件.md`](docs/09-本地翻译软件.md)。

## Obsidian 插件

`obsidian/` 是一个可侧载的 Phase 1 插件：在 Obsidian 侧边栏读取 `project.json`、`notes/progress.csv`、`glossary/terms.csv`，显示状态与逐单元进度，并跳转到本地看板的对照页。

- 只读状态，编辑仍在看板完成。
- 桌面端 only，需要本地服务。
- 设计、限制与 Phase 2 双栏计划见 [`docs/10-Obsidian插件.md`](docs/10-Obsidian插件.md)。

## 与同类项目的区别

- **多数开源项目是自动翻译器**（TranslateBooksWithLLMs、wenyi、BabelDOC、docutranslate 等）：输入一本书，调用模型，输出译文。
- **本项目是工作区与工具链**：不调用模型，负责人机协作下的原文抽取、术语治理、审校门禁与 LaTeX 成书。
- **相对 LaTeX 学术工具**（LaTeXTrans、lesia、Joon515 的 book-translator skill）：本项目面向整本书的出版流程——双面排版、脚注、图注、参考文献、索引、术语表，而不只是论文或公式。
- **Agent native**：稳定的 JSON 命令契约、`status.py` 单入口与阶段 skills。
- **思维阁**：可选择的译者文风档位。

## 已知限制

- 构建脚本以 Windows PowerShell 为主；macOS 与 Linux 用 `build.py` 或 `build.sh`，不要改写 `build.ps1`。
- 字体由模板自动检测：Windows 用 SimSun/SimHei，macOS 用 Songti SC，Linux 用 Noto CJK 或 Fandol。
- 索引保留原书页码，不重映射到译文分页。
- PDF / RTF / ODT 抽取不保留完整脚注与图片；扫描版 PDF 需先 OCR。
- MOBI/AZW3 依赖 Calibre 的 `ebook-convert`。
- 还没有图形化导入向导与安装包；当前需要命令行建项目。
- 对照页只做段落保存，没有撤销栈、句级重译和翻译记忆。
- 不内置翻译模型；模型接入与密钥管理仍在路线图中。

## 许可证

代码与文档以 MIT 许可证发布，见 [`LICENSE`](LICENSE)。通过本工具产生的译文，其版权归译者与原作者/权利人所有，不在本许可证覆盖范围内。
